package main

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/nightgopher/easyfleet/internal/queue"
)

// The workbench is an authenticated projection of one owner's private queue.
// Never forward a native ID (including after rollback) to the legacy writer.
type nativeBridge struct {
	owner  string
	client *queue.Client
	mc     http.Handler
}

func newNativeBridge(mc http.Handler) nativeBridge {
	b := nativeBridge{owner: os.Getenv("FLEET_NATIVE_OWNER"), mc: mc}
	if path := os.Getenv("FLEET_NATIVE_SOCKET"); filepath.IsAbs(path) && b.owner != "" {
		b.client = queue.NewClient(path)
	}
	return b
}

// Link and fork validation must see the same set of sessions as the picker.
// Only overlay the catalog. Internal legacy senders retain their own handler.
func (b nativeBridge) catalog() http.Handler {
	if b.client == nil {
		return b.mc
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" && r.URL.Path == "/dispatch/chat/sessions" && b.serve(w, r, "/chat/sessions", false) {
			return
		}
		b.mc.ServeHTTP(w, r)
	})
}

func nativeProject(id string) bool {
	if id == "" {
		return false
	}
	for _, p := range strings.Split(os.Getenv("FLEET_NATIVE_PROJECTS"), ",") {
		if id == strings.TrimSpace(p) {
			return true
		}
	}
	return false
}

// Staged Orca routing applies only to new text chats. A native chat stays
// pinned to its original binding even after a route is withdrawn.
type orcaRoute struct {
	Project, Agent, Device, Provider, Model, Path string
}

func orcaBinding(project, agent string) (orcaRoute, bool) {
	file := os.Getenv("FLEET_ORCA_ROUTES")
	if file == "" {
		return orcaRoute{}, false
	}
	data, err := os.ReadFile(file)
	var routes []orcaRoute
	if err != nil || json.Unmarshal(data, &routes) != nil {
		return orcaRoute{}, false
	}
	for _, v := range routes {
		if project != "" && agent != "" && v.Project == project && v.Agent == agent && v.Device != "" && v.Provider != "" && filepath.IsAbs(v.Path) {
			return v, true
		}
	}
	return orcaRoute{}, false
}
func orcaChat(c queue.Chat) bool { return strings.HasPrefix(c.ID, "efc-orca-") }
func writableChat(c queue.Chat) bool {
	if !orcaChat(c) {
		return nativeProject(c.Project)
	}
	v, ok := orcaBinding(c.Project, c.Agent)
	return ok && v.Device == c.Device && v.Model == c.Model && v.Provider == c.Provider
}

func nativeID(prefix string) string {
	var data [16]byte
	rand.Read(data[:])
	return prefix + hex.EncodeToString(data[:])
}

func nativeTime(at int64) string { return time.Unix(at, 0).UTC().Format(time.RFC3339) }
func sessionView(c queue.Chat) map[string]any {
	return map[string]any{"id": c.ID, "creator_id": c.Owner, "workspace_id": c.Workspace, "project_id": c.Project, "agent_id": c.Agent, "title": c.Title, "status": "active", "created_at": nativeTime(c.Created), "updated_at": nativeTime(c.Updated), "native": true, "read_only": !writableChat(c), "orca": orcaChat(c)}
}

func (b nativeBridge) call(w http.ResponseWriter, r *http.Request, action string, in, out any) bool {
	if err := b.client.Call(r.Context(), action, in, out); err != nil {
		status := 503
		if errors.Is(err, queue.ErrRejected) {
			status = 409
		}
		w.WriteHeader(status)
		return false
	}
	return true
}

func (b nativeBridge) projects(r *http.Request) (map[string]string, int) {
	var me struct{ ID string }
	if code := lookup(b.mc, r, "me", "", &me); code != 200 {
		return nil, code
	}
	if me.ID == "" || me.ID != b.owner {
		return nil, 403
	}
	var data struct {
		Projects []struct {
			ID, Visibility string
			Workspace      string  `json:"workspace_id"`
			Creator        string  `json:"creator_id"`
			Archived       *string `json:"archived_at"`
		}
	}
	if code := lookup(b.mc, r, "projects", "", &data); code != 200 {
		return nil, code
	}
	ids := map[string]string{}
	for _, p := range data.Projects {
		if p.Creator == b.owner && p.Visibility == "private" && p.Archived == nil && p.ID != "" && p.Workspace != "" {
			ids[p.ID] = p.Workspace
		}
	}
	return ids, 200
}

// Resolve a private preset and device on every write. A changed model, device
// or custom profile must not silently rebind an existing LayerFS session.
func (b nativeBridge) target(r *http.Request, c queue.Chat) (executionTarget, int) {
	var empty executionTarget
	q := "workspace_id=" + url.QueryEscape(c.Workspace)
	var agents []struct {
		presetFields
		ID        string
		Workspace string  `json:"workspace_id"`
		Owner     string  `json:"owner_id"`
		Archived  *string `json:"archived_at"`
	}
	if code := lookup(b.mc, r, "agents", q, &agents); code != 200 {
		return empty, code
	}
	var preset presetFields
	for _, a := range agents {
		if a.ID == c.Agent && a.Owner == b.owner && a.Workspace == c.Workspace && a.Permission == "private" && a.Archived == nil {
			preset = a.presetFields
			break
		}
	}
	if preset.Runtime == "" {
		return empty, 403
	}
	if preset.Level != "" {
		return empty, 422
	}
	var runtimes []struct {
		executionTarget
		Profile string `json:"profile_id"`
	}
	if code := lookup(b.mc, r, "runtimes", q+"&owner=me", &runtimes); code != 200 {
		return empty, code
	}
	for _, t := range runtimes {
		if t.ID != preset.Runtime || t.Profile != "" || t.Owner != b.owner || t.Workspace != c.Workspace || t.Daemon == "" {
			continue
		}
		if c.Device != "" && (t.Daemon != c.Device || t.Provider != c.Provider || preset.Model != c.Model) {
			return empty, 409
		}
		// Recheck the live project resource on send, including after a detach.
		var data struct {
			Resources []struct {
				Kind    string `json:"resource_type"`
				Project string `json:"project_id"`
				Ref     struct {
					Daemon string `json:"daemon_id"`
					Path   string `json:"local_path"`
				} `json:"resource_ref"`
			}
		}
		if code := lookup(b.mc, r, "projects/"+url.PathEscape(c.Project)+"/resources", "", &data); code != 200 {
			return empty, code
		}
		expected := ""
		if orcaChat(c) {
			v, ok := orcaBinding(c.Project, c.Agent)
			if !ok || v.Device != t.Daemon || v.Provider != t.Provider || v.Model != preset.Model {
				return empty, 409
			}
			expected = v.Path
		}
		matches := 0
		for _, resource := range data.Resources {
			if resource.Kind == "local_directory" && resource.Ref.Daemon == t.Daemon && (resource.Project == "" || resource.Project == c.Project) && resource.Ref.Path != "" {
				if expected != "" && resource.Ref.Path != expected {
					return empty, 409
				}
				matches++
			}
		}
		if matches != 1 {
			return empty, 409
		}
		t.Model = preset.Model
		return t.executionTarget, 200
	}
	return empty, 403
}

func (b nativeBridge) serve(w http.ResponseWriter, r *http.Request, sub string, post bool) bool {
	list := r.Method == "GET" && (sub == "/chat/sessions" || sub == "/chat/pending-tasks")
	create := post && sub == "/chat/sessions"
	session := strings.HasPrefix(sub, "/chat/sessions/efc-")
	task := strings.HasPrefix(sub, "/tasks/eft-")
	if !session && !task && !(b.client != nil && list || create) {
		return false
	}

	var draft struct {
		chatRef
		Title    string
		OrcaText bool `json:"fleet_orca_text"`
	}
	if create {
		raw, e := io.ReadAll(http.MaxBytesReader(w, r.Body, 128<<10))
		if e != nil || json.Unmarshal(raw, &draft) != nil {
			w.WriteHeader(400)
			return true
		}
		_, eligible := orcaBinding(draft.Project, draft.Agent)
		draft.OrcaText = draft.OrcaText && eligible
		if !draft.OrcaText && (b.client == nil || !nativeProject(draft.Project)) {
			var original map[string]json.RawMessage
			if json.Unmarshal(raw, &original) == nil && original["fleet_orca_text"] != nil {
				delete(original, "fleet_orca_text")
				raw, _ = json.Marshal(original)
				r.ContentLength = int64(len(raw))
			}
			r.Body = io.NopCloser(bytes.NewReader(raw))
			return false
		}
	}
	if b.client == nil {
		w.WriteHeader(503)
		return true
	}
	if r.Method != "GET" && (!post || !validProjectCSRF(r)) {
		w.WriteHeader(403)
		return true
	}
	projects, code := b.projects(r)
	if code != 200 {
		if list && code == 403 {
			return false
		}
		w.WriteHeader(code)
		return true
	}
	if create {
		c := queue.Chat{ID: nativeID("efc-"), Owner: b.owner, Workspace: projects[draft.Project], Project: draft.Project, Agent: draft.Agent, Title: draft.Title}
		if draft.OrcaText {
			c.ID = nativeID("efc-orca-")
		}
		if c.Workspace == "" || c.Agent == "" {
			w.WriteHeader(403)
			return true
		}
		t, code := b.target(r, c)
		if code != 200 {
			w.WriteHeader(code)
			return true
		}
		c.Device, c.Provider, c.Model = t.Daemon, t.Provider, t.Model
		if b.call(w, r, "open-chat", c, &c) {
			jsonReply(w, sessionView(c))
		}
		return true
	}
	if list {
		b.merge(w, r, sub, projects)
		return true
	}
	id, action, _ := strings.Cut(strings.TrimPrefix(strings.TrimPrefix(sub, "/chat/sessions/"), "/tasks/"), "/")
	q := queue.ChatQuery{Owner: b.owner, Session: id}
	if task {
		var rows []queue.Task
		if !b.call(w, r, "tasks", queue.Query{ID: id}, &rows) {
			return true
		}
		if len(rows) != 1 || rows[0].ID != id || !strings.HasPrefix(rows[0].Session, "efc-") {
			w.WriteHeader(404)
			return true
		}
		q.Session = rows[0].Session
	}
	var chats []queue.Chat
	if !b.call(w, r, "chats", q, &chats) {
		return true
	}
	if len(chats) != 1 || chats[0].ID != q.Session || chats[0].Owner != b.owner || chats[0].Workspace == "" || projects[chats[0].Project] != chats[0].Workspace {
		w.WriteHeader(403)
		return true
	}
	c := chats[0]
	switch {
	case task && post && action == "cancel":
		op := "cancel"
		v := r.URL.Query()
		if v.Has("expected_status") || v.Has("queue_action") || v.Has("chat_session_id") {
			if v.Get("expected_status") != "queued" || v.Get("chat_session_id") != c.ID {
				w.WriteHeader(409)
				return true
			}
			op = "cancel-queued"
		}
		var result queue.Task
		if b.call(w, r, op, queue.Query{ID: id}, &result) {
			jsonReply(w, map[string]string{"status": result.Status})
		}
	case task && r.Method == "GET" && action == "messages":
		b.progress(w, r, id)
	case session && post && action == "messages":
		b.send(w, r, c)
	case session && r.Method == "GET" && (action == "pending-task" || action == "messages"):
		q.Pending = action == "pending-task"
		var turns []queue.Turn
		if b.call(w, r, "turns", q, &turns) {
			if q.Pending {
				jsonReply(w, pendingView(turns))
			} else {
				jsonReply(w, historyView(turns))
			}
		}
	case session && post && (action == "upload" || strings.HasPrefix(action, "queued-tasks/")):
		w.WriteHeader(422)
	default:
		w.WriteHeader(404)
	}
	return true
}

func (b nativeBridge) send(w http.ResponseWriter, r *http.Request, c queue.Chat) {
	if !writableChat(c) {
		w.WriteHeader(409)
		return
	}
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 128<<10))
	dec.DisallowUnknownFields()
	var msg struct {
		Content    string `json:"content"`
		Submission string `json:"submission_id"`
		Steer      bool   `json:"steer"`
	}
	if dec.Decode(&msg) != nil || dec.Decode(new(any)) != io.EOF || msg.Steer {
		w.WriteHeader(422)
		return
	}
	text := strings.TrimSpace(msg.Content)
	mode := text
	if i := strings.IndexAny(text, " \t\r\n"); i >= 0 {
		mode = text[:i]
	}
	if mode == "/ask" || mode == "/isolated" || orcaChat(c) && mode == "/layerfs" {
		w.WriteHeader(422)
		return
	}
	if mode == "/layerfs" {
		msg.Content = strings.TrimSpace(text[len(mode):])
	}
	if strings.TrimSpace(msg.Content) == "" || utf8.RuneCountInString(msg.Content) > 16000 {
		w.WriteHeader(400)
		return
	}
	t, code := b.target(r, c)
	if code != 200 {
		w.WriteHeader(code)
		return
	}
	j := queue.Submission{ID: nativeID("eft-"), Device: c.Device, Project: c.Project, Provider: c.Provider}
	if msg.Submission != "" {
		if !thinkingToken.MatchString(msg.Submission) || strings.ContainsAny(msg.Submission, "_.") {
			w.WriteHeader(400)
			return
		}
		j.ID = "eft-" + msg.Submission
	}
	hosts := routeHosts()
	j.Session = c.ID
	j.Prompt = msg.Content + locationMark + locationText(t, "已绑定项目", readInfrastructure("infrastructure.json", hosts), hosts)
	var out queue.Task
	if b.call(w, r, "submit", j, &out) {
		jsonReply(w, map[string]any{"task_id": out.ID, "queued": out.Status == "queued"})
	}
}

func (b nativeBridge) merge(w http.ResponseWriter, r *http.Request, sub string, projects map[string]string) {
	var chats []queue.Chat
	q := queue.ChatQuery{Owner: b.owner}
	if err := b.client.Call(r.Context(), "chats", q, &chats); err != nil {
		// Keep legacy history accessible during a queue outage. Never report an
		// empty pending list when task state is unknown.
		if sub != "/chat/sessions" {
			w.WriteHeader(503)
			return
		}
		chats = nil
	}
	allowed := map[string]bool{}
	var native []any
	for _, c := range chats {
		if c.Owner == b.owner && c.Workspace != "" && projects[c.Project] == c.Workspace {
			allowed[c.ID] = true
			native = append(native, sessionView(c))
		}
	}
	if sub == "/chat/sessions" {
		var legacy []map[string]any
		if code := lookup(b.mc, r, "chat/sessions", r.URL.RawQuery, &legacy); code != 200 {
			w.WriteHeader(code)
			return
		}
		for _, c := range legacy {
			if p, _ := c["project_id"].(string); c != nil && nativeProject(p) {
				c["read_only"] = true
			}
			native = append(native, c)
		}
		if native == nil {
			native = []any{}
		}
		jsonReply(w, native)
		return
	}
	var legacy map[string]json.RawMessage
	if code := lookup(b.mc, r, "chat/pending-tasks", r.URL.RawQuery, &legacy); code != 200 {
		w.WriteHeader(code)
		return
	}
	var tasks []any
	if legacy == nil || (legacy["tasks"] != nil && json.Unmarshal(legacy["tasks"], &tasks) != nil) {
		w.WriteHeader(502)
		return
	}
	var turns []queue.Turn
	q.Pending = true
	if !b.call(w, r, "turns", q, &turns) {
		return
	}
	byChat := map[string][]queue.Turn{}
	for _, t := range turns {
		if allowed[t.Session] {
			byChat[t.Session] = append(byChat[t.Session], t)
		}
	}
	for _, c := range chats {
		if rows := byChat[c.ID]; len(rows) > 0 {
			tasks = append(tasks, pendingView(rows))
		}
	}
	if tasks == nil {
		tasks = []any{}
	}
	legacy["tasks"], _ = json.Marshal(tasks)
	jsonReply(w, legacy)
}

func pendingView(rows []queue.Turn) map[string]any {
	if len(rows) == 0 {
		return map[string]any{}
	}
	t := rows[0]
	tail := []any{}
	for _, q := range rows[1:] {
		tail = append(tail, map[string]string{"task_id": q.ID, "content": q.Prompt, "status": q.Status})
	}
	return map[string]any{"chat_session_id": t.Session, "task_id": t.ID, "status": t.Status, "supports_queue": t.Status != "uncertain", "can_supplement": false, "native": true, "queued_tasks": tail}
}

func historyView(rows []queue.Turn) []any {
	out := []any{}
	active := false
	for _, t := range rows {
		if t.Status == "queued" && active {
			continue
		}
		if t.Status == "queued" || t.Status == "running" || t.Status == "cancelling" || t.Status == "uncertain" {
			active = true
		}
		out = append(out, map[string]string{"task_id": t.ID, "content": t.Prompt, "role": "user", "created_at": nativeTime(t.Created)})
		reason := ""
		switch t.Status {
		case "completed":
		case "failed":
			reason = "执行失败，请检查设备和执行器"
		case "abandoned":
			reason = "已停止追踪，请核对工作区"
		case "cancelled":
			reason = "已取消"
		default:
			continue
		}
		out = append(out, map[string]string{"task_id": t.ID, "content": t.Reply, "role": "assistant", "created_at": nativeTime(t.Updated), "failure_reason": reason})
	}
	return out
}

func (b nativeBridge) progress(w http.ResponseWriter, r *http.Request, id string) {
	var after int64
	if v := r.URL.Query().Get("since"); v != "" {
		n, e := strconv.ParseInt(v, 10, 64)
		if e != nil || n < 0 {
			w.WriteHeader(400)
			return
		}
		after = n
	}
	var entries []queue.Entry
	if !b.call(w, r, "events", queue.Query{ID: id, After: after}, &entries) {
		return
	}
	events := []any{}
	for _, e := range entries {
		after = e.Cursor
		switch e.Type {
		case "delta":
			events = append(events, map[string]any{"seq": e.Cursor, "type": "text", "content": e.Text})
		case "item/started":
			events = append(events, map[string]any{"seq": e.Cursor, "type": "tool_use", "tool": "工具"})
		case "item/completed":
			events = append(events, map[string]any{"seq": e.Cursor, "type": "tool_result"})
		}
	}
	jsonReply(w, map[string]any{"events": events, "last": after})
}
