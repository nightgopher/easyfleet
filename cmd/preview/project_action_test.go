package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestProjectActions(t *testing.T) {
	t.Setenv("FLEET_MODEL_OWNERS", "u")
	p := map[string]any{"id": "p", "title": "Alpha", "creator_id": "u", "visibility": "private"}
	var busy, enabled bool
	var got []string
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" {
			target := r.Method + " " + r.URL.Path
			if r.URL.RawQuery != "" {
				t.Fatal("forwarded query")
			}
			if r.Method == "PUT" {
				var params map[string]string
				if json.NewDecoder(r.Body).Decode(&params) != nil || len(params) != 1 || params["title"] != "Beta" {
					t.Fatal(params)
				}
			}
			got = append(got, target)
			w.WriteHeader(204)
			return
		}
		switch r.URL.Path {
		case "/dispatch/me":
			jsonReply(w, map[string]string{"id": "u"})
		case "/dispatch/projects/p":
			jsonReply(w, p)
		case "/dispatch/projects/p/resources":
			w.Write([]byte(`{"resources":[{"id":"link","project_id":"p","resource_type":"local_directory","resource_ref":{"daemon_id":"mac","local_path":"/test"}},{"id":"repo","project_id":"p","resource_type":"github_repo","resource_ref":{}}]}`))
		case "/dispatch/chat/pending-tasks":
			w.Write([]byte(`{"tasks":[{"chat_session_id":"s"}]}`))
		case "/dispatch/chat/sessions/s":
			if busy {
				w.Write([]byte(`{"id":"s","project_id":"p"}`))
			} else {
				w.Write([]byte(`{"id":"s","project_id":"other"}`))
			}
		default:
			t.Fatal(r.URL.Path)
		}
	})
	run := func(owner string, in modelRequest) (grantResult, error) {
		if owner != "u" || in.Project != "p" || in.Action != "status" {
			t.Fatal(owner, in)
		}
		return grantResult{grantView: grantView{Enabled: enabled}}, nil
	}
	send := func(data, csrf string, want int, expected string) {
		t.Helper()
		r := httptest.NewRequest("POST", "/dispatch/project-action?bad=true", strings.NewReader(data))
		r.AddCookie(&http.Cookie{Name: "multica_csrf_session", Value: "ok"})
		r.Header.Set("X-CSRF-Token", csrf)
		w := httptest.NewRecorder()
		got = nil
		projectAction(w, r, mc, run)
		if w.Code != want || strings.Join(got, ",") != expected {
			t.Fatalf("%s got %d %v, want %d %s", data, w.Code, got, want, expected)
		}
	}
	const archive = `{"project":"p","expected":"Alpha","action":"archive"}`
	const restore = `{"project":"p","expected":"Alpha","action":"restore"}`
	const detach = `{"project":"p","expected":"Alpha","action":"detach","resource":"link","daemon":"mac","path":"/test"}`
	send(archive, "", 403, "")
	send(strings.Replace(archive, "archive", "delete", 1), "ok", 400, "")
	send(strings.Replace(archive, "Alpha", "changed", 1), "ok", 409, "")
	send(restore, "ok", 409, "")
	p["creator_id"] = "other"
	send(archive, "ok", 403, "")
	p["creator_id"] = "u"
	p["visibility"] = "workspace"
	send(archive, "ok", 403, "")
	p["visibility"] = "private"
	busy = true
	send(archive, "ok", 412, "")
	send(detach, "ok", 412, "")
	busy = false
	enabled = true
	send(archive, "ok", 423, "")
	send(detach, "ok", 423, "")
	enabled = false
	send(strings.Replace(detach, "link", "repo", 1), "ok", 409, "")
	send(strings.Replace(detach, "/test", "/another", 1), "ok", 409, "")
	send(detach, "ok", 204, "DELETE /dispatch/projects/p/resources/link")
	send(`{"project":"p","expected":"Alpha","action":"rename","title":"  Beta  "}`, "ok", 204, "PUT /dispatch/projects/p")
	send(`{"project":"p","expected":"Alpha","action":"rename","title":"Beta","visibility":"workspace"}`, "ok", 400, "")
	send(archive, "ok", 204, "POST /dispatch/projects/p/archive")
	p["archived_at"] = "past"
	send(archive, "ok", 409, "")
	send(restore, "ok", 204, "POST /dispatch/projects/p/restore")
}
