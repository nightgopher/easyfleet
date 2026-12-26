package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"
)

// Project membership is independent of visibility, workspace admin rights and runtime ownership.
type stewardProject struct {
	ID       string          `json:"id"`
	Title    string          `json:"title"`
	Creator  string          `json:"creator_id,omitempty"`
	Space    string          `json:"workspace_id,omitempty"`
	Archived *string         `json:"archived_at,omitempty"`
	Joined   bool            `json:"joined"`
	Context  string          `json:"context"`
	Version  string          `json:"version"`
	Options  []stewardOption `json:"options"`
}
type stewardOption struct {
	Agent    string `json:"agent"`
	Name     string `json:"name"`
	Provider string `json:"provider"`
	Daemon   string `json:"-"`
	Pin      string `json:"pin"`
}
type stewardLine struct {
	Project string `json:"project"`
	Pin     string `json:"pin"`
	Version string `json:"version"`
	Agent   string `json:"agent"`
	Session string `json:"session,omitempty"`
	Task    string `json:"task,omitempty"`
	State   string `json:"state,omitempty"`
	Result  string `json:"result,omitempty"`
}
type stewardBatch struct {
	ID     string        `json:"id"`
	Text   string        `json:"text"`
	Mode   string        `json:"mode"`
	Parent string        `json:"parent,omitempty"`
	At     int64         `json:"at"`
	Lines  []stewardLine `json:"lines"`
}
type stewardAPI struct {
	mc               http.Handler
	r                *http.Request
	user, space, dir string
}

func (s stewardAPI) get(path, q string, out any) bool { return lookup(s.mc, s.r, path, q, out) == 200 }
func (s stewardAPI) member(p stewardProject) (bool, bool) {
	if !ruleID.MatchString(p.ID) || p.Space != s.space || p.Archived != nil {
		return false, true
	}
	if p.Creator == s.user {
		return true, true
	}
	var m struct {
		Members []struct {
			User    string `json:"user_id"`
			Project string `json:"project_id"`
		}
	}
	if !s.get("projects/"+p.ID+"/members", "", &m) {
		return false, false
	}
	for _, v := range m.Members {
		if v.User == s.user && v.Project == p.ID {
			return true, true
		}
	}
	return false, true
}
func (s stewardAPI) project(id string) (p stewardProject, ok bool) {
	if !ruleID.MatchString(id) || !s.get("projects/"+id, "", &p) || p.ID != id {
		return p, false
	}
	ok, _ = s.member(p)
	return
}
func (s stewardAPI) agents() ([]stewardOption, bool) {
	var rs []struct {
		executionTarget
		Status  string
		Profile string `json:"profile_id"`
	}
	var as []struct {
		presetFields
		ID, Instructions string
		Owner            string          `json:"owner_id"`
		Space            string          `json:"workspace_id"`
		Archived         *string         `json:"archived_at"`
		Env              bool            `json:"has_custom_env"`
		Args             json.RawMessage `json:"custom_args"`
	}
	q := "workspace_id=" + s.space
	if !s.get("runtimes", q+"&owner=me", &rs) || !s.get("agents", q, &as) {
		return nil, false
	}
	var out []stewardOption
	for _, r := range rs {
		if r.Owner != s.user || r.Workspace != s.space || r.Status != "online" || r.Profile != "" || !slices.Contains([]string{"codex", "claude", "zcode", "antigravity", "pi"}, r.Provider) {
			continue
		}
		for _, a := range as {
			if a.Runtime != r.ID || a.Owner != s.user || a.Space != s.space || a.Archived != nil || a.Permission != "private" || !ruleID.MatchString(a.ID) || a.Env || a.Instructions != "" || !slices.Contains([]string{"", "null", "[]", `""`}, string(a.Args)) {
				continue
			}
			label := r.Name
			if a.Model != "" {
				label += " · " + a.Model
			}
			if a.Level != "" {
				label += " · " + a.Level
			}
			pin := entryHash(strings.Join([]string{a.ID, r.ID, r.Provider, r.Daemon, label}, "\x00"))
			out = append(out, stewardOption{a.ID, label, r.Provider, r.Daemon, pin})
		}
	}
	slices.SortStableFunc(out, func(a, b stewardOption) int {
		if a.Provider == "codex" && b.Provider != "codex" {
			return -1
		}
		if a.Provider != "codex" && b.Provider == "codex" {
			return 1
		}
		return 0
	})
	return out, true
}
func (s stewardAPI) bind(p *stewardProject, agents []stewardOption) {
	p.Options = []stewardOption{}
	p.Joined = p.Creator != s.user
	p.Context = "项目资料 · 仅调研"
	var data struct{ Resources []json.RawMessage }
	if !s.get("projects/"+p.ID+"/resources", "", &data) || data.Resources == nil {
		p.Context = "目录读取失败，请刷新"
		return
	}
	dirs := map[string]bool{}
	repo := false
	for _, raw := range data.Resources {
		var x struct {
			Kind string `json:"resource_type"`
			Ref  struct {
				Daemon string `json:"daemon_id"`
				Path   string `json:"local_path"`
			} `json:"resource_ref"`
		}
		if json.Unmarshal(raw, &x) != nil {
			return
		}
		if x.Kind == "local_directory" {
			if x.Ref.Daemon == "" || x.Ref.Path == "" || dirs[x.Ref.Daemon] {
				p.Context = "请核对项目目录"
				return
			}
			dirs[x.Ref.Daemon] = true
		}
		if x.Kind == "github_repo" {
			repo = true
		}
	}
	if len(dirs) > 0 {
		p.Context = "项目目录"
	} else if repo {
		p.Context = "项目仓库"
	}
	for _, a := range agents {
		if len(dirs) == 0 || dirs[a.Daemon] {
			p.Options = append(p.Options, a)
		}
	}
	slices.SortFunc(data.Resources, func(a, b json.RawMessage) int { return bytes.Compare(a, b) })
	raw, _ := json.Marshal(data.Resources)
	p.Version = entryHash(p.ID + "\n" + p.Title + "\n" + string(raw))
}
func (s stewardAPI) catalog() ([]stewardProject, int, bool) {
	agents, ok := s.agents()
	if !ok {
		return nil, 0, false
	}
	out := []stewardProject{}
	misses := 0
	seen := map[string]bool{}
	for offset := 0; ; {
		var page struct {
			Projects []stewardProject
			More     bool `json:"has_more"`
		}
		if !s.get("projects", fmt.Sprintf("offset=%d", offset), &page) || page.More && len(page.Projects) == 0 {
			return nil, 0, false
		}
		for _, p := range page.Projects {
			if seen[p.ID] {
				return nil, 0, false
			}
			seen[p.ID] = true
			yes, known := s.member(p)
			if !known {
				misses++
			}
			if !yes {
				continue
			}
			s.bind(&p, agents)
			out = append(out, p)
		}
		if !page.More {
			break
		}
		offset += len(page.Projects)
	}
	return out, misses, true
}

// One immutable dispatch identity per confirmation. A lost response never retries a chat POST.
var stewardLock sync.Mutex

func (s stewardAPI) load(id string) (b stewardBatch, ok bool) {
	if !ruleID.MatchString(id) {
		return
	}
	raw, e := os.ReadFile(filepath.Join(s.dir, id+".json"))
	ok = e == nil && json.Unmarshal(raw, &b) == nil && b.ID == id
	return
}
func (s stewardAPI) save(b stewardBatch) error {
	if e := os.MkdirAll(s.dir, 0700); e != nil {
		return e
	}
	f, e := os.CreateTemp(s.dir, ".batch-")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	e = json.NewEncoder(f).Encode(b)
	if e == nil {
		e = f.Sync()
	}
	if err := f.Close(); err != nil {
		return err
	}
	if e != nil {
		return e
	}
	return os.Rename(f.Name(), filepath.Join(s.dir, b.ID+".json"))
}
func (s stewardAPI) history() []stewardBatch {
	rows, _ := os.ReadDir(s.dir)
	out := []stewardBatch{}
	for _, row := range rows {
		if !strings.HasSuffix(row.Name(), ".json") {
			continue
		}
		if b, ok := s.load(strings.TrimSuffix(row.Name(), ".json")); ok {
			b.Lines = nil
			out = append(out, b)
		}
	}
	slices.SortFunc(out, func(a, b stewardBatch) int { return int(b.At - a.At) })
	return out[:min(len(out), 30)]
}
func (s stewardAPI) ownedSession(line stewardLine) bool {
	var c struct {
		chatRef
		Status string
	}
	return ruleID.MatchString(line.Session) && s.get("chat/sessions/"+line.Session, "", &c) && c.ID == line.Session && c.Project == line.Project && c.Workspace == s.space && c.Creator == s.user && c.Agent == line.Agent && c.Status == "active"
}
func (s stewardAPI) result(l stewardLine) stewardLine {
	if _, ok := s.project(l.Project); !ok {
		l.State = "unavailable"
		l.Session = ""
		return l
	}
	if l.Session == "" {
		return l
	}
	if !s.ownedSession(l) {
		l.State = "unavailable"
		l.Session = ""
		return l
	}
	if l.State != "running" {
		return l
	}
	path := "chat/sessions/" + l.Session
	var pending struct {
		Task   string `json:"task_id"`
		Queued []struct {
			Task string `json:"task_id"`
		} `json:"queued_tasks"`
	}
	code := lookup(s.mc, s.r, path+"/pending-task", "", &pending)
	if code != 200 && code != 204 {
		l.State = "checking"
		return l
	}
	if pending.Task == l.Task {
		return l
	}
	for _, v := range pending.Queued {
		if v.Task == l.Task {
			return l
		}
	}
	var rows []struct {
		Task          string `json:"task_id"`
		Role, Content string
		Failure       string `json:"failure_reason"`
	}
	l.State = "checking"
	if !s.get(path+"/messages", "", &rows) {
		return l
	}
	for i := len(rows) - 1; i >= 0; i-- {
		m := rows[i]
		if m.Task != l.Task {
			continue
		}
		if m.Failure != "" {
			l.State = "failed"
			break
		}
		if m.Role == "assistant" && strings.TrimSpace(m.Content) != "" {
			l.State = "done"
			text := []rune(strings.TrimSpace(m.Content))
			l.Result = string(text[:min(500, len(text))])
			if len(text) > 500 {
				l.Result += "…"
			}
			break
		}
	}
	return l
}

func (s stewardAPI) post(path string, payload any, out any, send func(http.ResponseWriter, *http.Request)) bool {
	raw, _ := json.Marshal(payload)
	r := s.r.Clone(s.r.Context())
	r.URL.Path = "/dispatch/" + path
	r.URL.RawPath = ""
	r.URL.RawQuery = ""
	r.Header.Del("Content-Length")
	r.Body = io.NopCloser(bytes.NewReader(raw))
	r.GetBody = nil
	r.ContentLength = int64(len(raw))
	w := httptest.NewRecorder()
	send(w, r)
	return w.Code >= 200 && w.Code < 300 && json.Unmarshal(w.Body.Bytes(), out) == nil
}
func (s stewardAPI) submit(b stewardBatch, l stewardLine) (out stewardLine) {
	out = l
	out.State = "blocked"
	defer func() {
		if v := recover(); v != nil {
			if v != http.ErrAbortHandler {
				panic(v)
			}
			out.State = "unknown"
		}
	}()
	p, ok := s.project(l.Project)
	if !ok {
		return
	}
	agents, ok := s.agents()
	if !ok {
		return
	}
	s.bind(&p, agents)
	if p.Version != l.Version || !slices.ContainsFunc(p.Options, func(o stewardOption) bool { return o.Agent == l.Agent && o.Pin == l.Pin }) || b.Mode != "research" && p.Context != "项目目录" && p.Context != "项目仓库" {
		return
	}
	if b.Parent != "" {
		parent, found := s.load(b.Parent)
		if !found {
			return
		}
		for _, prev := range parent.Lines {
			if prev.Project == l.Project && prev.Agent == l.Agent && prev.Pin == l.Pin && prev.Version == l.Version && s.result(prev).State == "done" {
				out.Session = prev.Session
			}
		}
		if out.Session == "" {
			return
		}
	} else {
		var created struct{ ID string }
		text := []rune(b.Text)
		if !s.post("chat/sessions", map[string]string{"agent_id": l.Agent, "project_id": p.ID, "title": "〔管家〕" + string(text[:min(len(text), 36)])}, &created, s.mc.ServeHTTP) || !ruleID.MatchString(created.ID) {
			return
		}
		out.Session = created.ID
	}
	if !s.ownedSession(out) {
		out.Session = ""
		return
	}
	path := "chat/sessions/" + out.Session
	var pending struct {
		Task   string            `json:"task_id"`
		Queued []json.RawMessage `json:"queued_tasks"`
	}
	code := lookup(s.mc, s.r, path+"/pending-task", "", &pending)
	if (code != 200 && code != 204) || pending.Task != "" || len(pending.Queued) > 0 {
		return
	}
	scope := map[string]string{
		"research": "只做只读调研，给出依据、优先级和建议。不要改文件、提交或发布。",
		"develop":  "在当前项目实施并验证，保留本地改动，不推送或发布。",
		"pr":       "在独立分支实现并验证，提交 PR 或 MR 供审核，禁止合并或部署。",
	}[b.Mode]
	content := fmt.Sprintf("【管家分派 · %s】\n用户目标\n%s\n\n执行范围\n%s\n只处理当前项目，结合本项目现状、已有规划和获准使用的资料独立判断。不要访问其他项目、向外部披露内部资料或再次分派。范围与目标冲突时以范围为准。先给出简短结论，列出证据、验证结果、交付链接和待确认项。", p.Title, b.Text, scope)
	var ack struct {
		Task        string `json:"task_id"`
		MessageTask string `json:"message_task_id"`
	}
	out.State = "unknown"
	if !s.post(path+"/messages", map[string]any{"content": content, "steer": false}, &ack, func(w http.ResponseWriter, r *http.Request) {
		forwardChat(w, r, s.mc, out.Session, "infrastructure.json")
	}) {
		return
	}
	if ack.Task == "" {
		ack.Task = ack.MessageTask
	}
	if ruleID.MatchString(ack.Task) {
		out.Task = ack.Task
		out.State = "running"
	}
	return
}

// Once confirmed, finish dispatch even if a mobile browser suspends. Never persist a login cookie.
var stewardSlots = make(chan struct{}, 3)

func (s stewardAPI) dispatch(b stewardBatch) {
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	s.r = s.r.WithContext(ctx)
	for i, line := range b.Lines {
		select {
		case stewardSlots <- struct{}{}:
		case <-ctx.Done():
			return
		}
		b.Lines[i] = s.submit(b, line)
		<-stewardSlots
		if s.save(b) != nil {
			return
		}
	}
}
func (s stewardAPI) start(b stewardBatch) int {
	b.Text = strings.TrimSpace(b.Text)
	if !ruleID.MatchString(b.ID) || b.Text == "" || len([]rune(b.Text)) > 3000 || !slices.Contains([]string{"research", "develop", "pr"}, b.Mode) || len(b.Lines) < 1 || len(b.Lines) > 100 || b.Parent != "" && !ruleID.MatchString(b.Parent) {
		return 400
	}
	seen := map[string]bool{}
	for i, l := range b.Lines {
		if seen[l.Project] || !ruleID.MatchString(l.Project) || !ruleID.MatchString(l.Agent) || len(l.Version) != 64 || len(l.Pin) != 64 {
			return 400
		}
		seen[l.Project] = true
		b.Lines[i] = stewardLine{Project: l.Project, Pin: l.Pin, Version: l.Version, Agent: l.Agent, State: "waiting"}
	}
	stewardLock.Lock()
	defer stewardLock.Unlock()
	if prev, ok := s.load(b.ID); ok {
		if prev.Mode != b.Mode || prev.Text != b.Text || prev.Parent != b.Parent || len(prev.Lines) != len(b.Lines) {
			return 409
		}
		for i, l := range b.Lines {
			old := prev.Lines[i]
			if old.Project != l.Project || old.Agent != l.Agent || old.Pin != l.Pin || old.Version != l.Version {
				return 409
			}
		}
		return 200
	}
	if _, err := os.Stat(filepath.Join(s.dir, b.ID+".json")); !os.IsNotExist(err) {
		return 500
	}
	b.At = time.Now().Unix()
	if s.save(b) != nil {
		return 500
	}
	req := s.r.Clone(context.Background())
	req.Body = http.NoBody
	req.GetBody = nil
	req.ContentLength = 0
	s.r = req
	go s.dispatch(b)
	return 202
}

func serveSteward(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	w.Header().Set("Cache-Control", "no-store")
	if r.Method != "POST" || !validProjectCSRF(r) {
		w.WriteHeader(403)
		return
	}
	var in struct {
		Action, Owner, Space, Ticket string
		Batch                        stewardBatch
	}
	if json.NewDecoder(http.MaxBytesReader(w, r.Body, 100<<10)).Decode(&in) != nil || !ruleID.MatchString(in.Space) || !ruleID.MatchString(in.Owner) {
		w.WriteHeader(400)
		return
	}
	var me struct{ ID string }
	type workspace struct{ ID, Slug string }
	var spaces []workspace
	if lookup(mc, r, "me", "", &me) != 200 || me.ID != in.Owner || lookup(mc, r, "workspaces", "", &spaces) != 200 || !slices.ContainsFunc(spaces, func(v workspace) bool { return v.ID == in.Space && v.Slug == "easyfleet" }) {
		w.WriteHeader(403)
		return
	}
	cfg, e := os.UserConfigDir()
	if e != nil {
		w.WriteHeader(500)
		return
	}
	s := stewardAPI{mc, r, me.ID, in.Space, filepath.Join(cfg, "easyfleet", "steward", entryHash(me.ID+"."+in.Space))}
	switch in.Action {
	case "catalog":
		rows, misses, ok := s.catalog()
		if !ok {
			w.WriteHeader(502)
			return
		}
		draft := ""
		if in.Ticket != "" {
			// Private DM handoff. The fragment contains a random locator, never the request text.
			if !ruleID.MatchString(in.Ticket) {
				w.WriteHeader(400)
				return
			}
			file := filepath.Join(cfg, "easyfleet", "steward", "drafts", entryHash(me.ID+"."+in.Ticket))
			if info, err := os.Stat(file); err == nil && info.Size() < 16000 && time.Since(info.ModTime()) < 30*time.Minute {
				if data, err := os.ReadFile(file); err == nil {
					draft = string(data)
				}
			}
		}
		jsonReply(w, map[string]any{"projects": rows, "misses": misses, "history": s.history(), "draft": draft})
	case "start":
		code := s.start(in.Batch)
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(code)
		if code == 202 || code == 200 {
			jsonReply(w, map[string]string{"id": in.Batch.ID})
		}
	case "status":
		b, ok := s.load(in.Batch.ID)
		if !ok {
			w.WriteHeader(404)
			return
		}
		for i, l := range b.Lines {
			if l.State == "waiting" && time.Since(time.Unix(b.At, 0)) > 3*time.Minute {
				l.State = "unknown"
			}
			b.Lines[i] = s.result(l)
		}
		jsonReply(w, b)
	default:
		w.WriteHeader(400)
	}
}
