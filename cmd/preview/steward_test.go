package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestProjectSteward(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("HOME", dir)
	t.Setenv("XDG_CONFIG_HOME", dir)
	id := func(n int) string { return fmt.Sprintf("00000000-0000-0000-0000-%012d", n) }
	user, space, aid, own, joined, other, archived, session, task := id(1), id(2), id(3), id(4), id(5), id(6), id(7), id(8), id(9)
	stamp := "2026"
	projects := []stewardProject{{ID: own, Space: space, Title: "Alpha", Creator: user}, {ID: joined, Space: space, Title: "Beta", Creator: other}, {ID: other, Space: space, Title: "Unrelated", Creator: other}, {ID: archived, Space: space, Title: "Archived", Creator: user, Archived: &stamp}}
	var revoked, changed, offline, busy atomic.Bool
	var created, sent atomic.Int32
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path := strings.TrimPrefix(r.URL.Path, "/dispatch/")
		switch path {
		case "me":
			jsonReply(w, map[string]string{"id": user})
		case "workspaces":
			jsonReply(w, []map[string]string{{"slug": "easyfleet", "id": space}})
		case "projects":
			if r.URL.Query().Get("offset") == "2" {
				jsonReply(w, map[string]any{"projects": projects[2:]})
			} else {
				jsonReply(w, map[string]any{"projects": projects[:2], "has_more": true})
			}
		case "projects/" + joined:
			jsonReply(w, projects[1])
		case "projects/" + other:
			jsonReply(w, projects[2])
		case "projects/" + joined + "/members", "projects/" + other + "/members":
			if revoked.Load() {
				jsonReply(w, map[string]any{"members": []string{}})
				return
			}
			jsonReply(w, map[string]any{"members": []map[string]string{{"user_id": user, "project_id": joined}}})
		case "projects/" + joined + "/resources", "projects/" + own + "/resources":
			jsonReply(w, map[string]any{"resources": []any{map[string]any{"resource_type": "local_directory", "resource_ref": map[string]string{"daemon_id": "mac", "local_path": fmt.Sprint("/project/", changed.Load())}}}})
		case "agents":
			jsonReply(w, []map[string]any{{"id": aid, "runtime_id": "rt", "permission_mode": "private", "owner_id": user, "workspace_id": space, "model": "model", "custom_args": []any{}}, {"id": id(20), "runtime_id": "rt", "permission_mode": "private", "owner_id": other, "workspace_id": space}})
		case "runtimes":
			status := "online"
			if offline.Load() {
				status = "offline"
			}
			jsonReply(w, []map[string]any{{"id": "rt", "provider": "codex", "daemon_id": "mac", "name": "Codex (Mac)", "owner_id": user, "workspace_id": space, "status": status}})
		case "chat/sessions":
			var data map[string]string
			if r.Method != "POST" || json.NewDecoder(r.Body).Decode(&data) != nil || data["project_id"] != joined || data["agent_id"] != aid {
				t.Error("incorrect target")
			}
			created.Add(1)
			jsonReply(w, map[string]string{"id": session})
		case "chat/sessions/" + session:
			jsonReply(w, map[string]string{"id": session, "workspace_id": space, "project_id": joined, "agent_id": aid, "creator_id": user, "status": "active"})
		case "chat/sessions/" + session + "/pending-task":
			if busy.Load() {
				jsonReply(w, map[string]string{"task_id": id(30)})
			} else {
				w.WriteHeader(204)
			}
		case "chat/sessions/" + session + "/messages":
			if r.Method == "POST" {
				var body struct{ Content string }
				if json.NewDecoder(r.Body).Decode(&body) != nil || !strings.Contains(body.Content, "Beta") || !strings.Contains(body.Content, "只读调研") || strings.Contains(body.Content, "Alpha") {
					t.Error("mixed context")
				}
				sent.Add(1)
				jsonReply(w, map[string]string{"task_id": task})
			} else {
				jsonReply(w, []map[string]string{{"task_id": task, "role": "assistant", "content": "right result"}, {"task_id": other, "role": "assistant", "content": "wrong result"}})
			}
		default:
			t.Error("unexpected route", path)
			w.WriteHeader(404)
		}
	})
	post := func(action string, b stewardBatch, csrf string) *httptest.ResponseRecorder {
		raw, _ := json.Marshal(map[string]any{"action": action, "space": space, "owner": user, "batch": b})
		req := httptest.NewRequest("POST", "http://fleet-integration/dispatch/steward", bytes.NewReader(raw))
		req.Header.Set("X-CSRF-Token", csrf)
		req.AddCookie(&http.Cookie{Name: "multica_csrf", Value: "ok"})
		rec := httptest.NewRecorder()
		serveSteward(rec, req, mc)
		return rec
	}
	var catalog struct{ Projects []stewardProject }
	rec := post("catalog", stewardBatch{}, "ok")
	if json.Unmarshal(rec.Body.Bytes(), &catalog) != nil || len(catalog.Projects) != 2 || !catalog.Projects[1].Joined || catalog.Projects[0].Joined || len(catalog.Projects[1].Options) != 1 {
		t.Fatal(rec.Body.String())
	}
	line := stewardLine{Pin: catalog.Projects[1].Options[0].Pin, Project: joined, Agent: aid, Version: catalog.Projects[1].Version, Session: other, State: "done"}
	b := stewardBatch{ID: id(21), Text: "调研竞品", Mode: "research", Lines: []stewardLine{line}}
	if post("start", b, "bad").Code != 403 {
		t.Fatal("csrf")
	}
	dup := b
	dup.Lines = []stewardLine{line, line}
	if post("start", dup, "ok").Code != 400 {
		t.Fatal("duplicate project")
	}
	launch := func(want string) {
		t.Helper()
		if post("start", b, "ok").Code != 202 || post("start", b, "ok").Code != 200 {
			t.Fatal("idempotency")
		}
		for start := time.Now(); time.Since(start) < time.Second*3; {
			var state stewardBatch
			rec := post("status", b, "ok")
			if json.Unmarshal(rec.Body.Bytes(), &state) != nil || len(state.Lines) != 1 {
				t.Fatal(rec.Body.String())
			}
			l := state.Lines[0]
			if l.State != "waiting" {
				if l.State != want || want == "done" && (l.Result != "right result" || l.Session != session) {
					t.Fatal(l)
				}
				return
			}
			time.Sleep(time.Millisecond * 5)
		}
		t.Fatal("no status")
	}
	launch("done")
	b.Parent = b.ID
	b.ID = id(22)
	launch("done")
	if created.Load() != 1 || sent.Load() != 2 {
		t.Fatal("did not reuse original session")
	}
	busy.Store(true)
	b.ID = id(23)
	launch("blocked")
	busy.Store(false)
	b.Parent = ""
	changed.Store(true)
	b.ID = id(24)
	launch("blocked")
	changed.Store(false)
	offline.Store(true)
	b.ID = id(25)
	launch("blocked")
	offline.Store(false)
	revoked.Store(true)
	rec = post("status", stewardBatch{ID: id(21)}, "ok")
	if strings.Contains(rec.Body.String(), "right result") || strings.Contains(rec.Body.String(), session) {
		t.Fatal("revoked project leaked")
	}
	s := stewardAPI{mc, httptest.NewRequest("POST", "/", nil), user, space, filepath.Join(dir, "test")}
	if s.submit(b, line).State != "blocked" || created.Load() != 1 || sent.Load() != 2 {
		t.Fatal("membership")
	}
	cfg, _ := os.UserConfigDir()
	raw, err := os.ReadFile(filepath.Join(cfg, "easyfleet", "steward", entryHash(user+"."+space), id(21)+".json"))
	if err != nil || bytes.Contains(raw, []byte("right result")) {
		t.Fatal("reply persisted")
	}
}
