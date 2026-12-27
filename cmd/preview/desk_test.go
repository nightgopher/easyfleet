package main

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestDeskRelationships(t *testing.T) {
	p := "00000000-0000-0000-0000-000000000001"
	a := "00000000-0000-0000-0000-000000000002"
	b := "00000000-0000-0000-0000-000000000003"
	c := "00000000-0000-0000-0000-000000000004"
	d := deskData{map[string]deskBinding{}, map[string]deskLink{}}
	chats := []chatRef{{ID: a, Workspace: "w", Creator: "u", Project: p}, {ID: b, Workspace: "w", Creator: "u", Project: p}, {ID: c, Workspace: "w", Creator: "u", Project: p}}
	check := func(in deskRequest, n int) {
		t.Helper()
		if code := d.change(in, "u", chats); code != n {
			t.Fatalf("got %d want %d", code, n)
		}
	}
	repo := "https://github.com/org/sample"
	bind := deskRequest{Action: "bind", Project: p, Repo: repo, Folder: "库/项目"}
	check(bind, 200)
	check(bind, 409)
	fork := deskRequest{Action: "link", Project: p, Session: b, Parent: a, Point: 3}
	chats[1].Creator = "other"
	check(fork, 403)
	chats[1].Creator = "u"
	chats[1].Workspace = "w2"
	check(fork, 403)
	chats[1].Workspace = "w"
	check(fork, 200)
	fork.Session = a
	fork.Parent = b
	check(fork, 409)
	fork.Parent = ""
	fork.Issue = 15
	fork.Repo = repo
	check(fork, 200)
	review := deskRequest{Action: "review", Project: p, Session: a, Repo: repo, Change: 8}
	check(review, 200)
	check(review, 409)
	review.PreviousChange = 8
	review.Accepted = true
	check(review, 200)
	if !d.Links[a].Accepted {
		t.Fatal("acceptance lost")
	}
	review.Change = 9
	check(review, 409)
	fork.Session = c
	check(fork, 409)
	check(deskRequest{Project: p, Session: a, Action: "detach"}, 200)
	check(fork, 200)
}
func TestDeskIsolation(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", home)
	u := "00000000-0000-0000-0000-000000000010"
	p := "00000000-0000-0000-0000-000000000011"
	owner := u
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/dispatch/me" {
			jsonReply(w, map[string]string{"id": u})
			return
		}
		if r.URL.Path != "/dispatch/projects" {
			t.Fatal(r.URL.Path)
		}
		jsonReply(w, map[string]any{"projects": []map[string]string{{"id": p, "creator_id": owner, "visibility": "private"}}})
	})
	write := func(token string, want int) {
		t.Helper()
		r := httptest.NewRequest("POST", "/dispatch/desk", strings.NewReader(`{"action":"bind","project":"`+p+`","repo":"https://gitlab.com/test/team/repo"}`))
		r.AddCookie(&http.Cookie{Name: "multica_csrf_session", Value: "x"})
		r.Header.Set("X-CSRF-Token", token)
		w := httptest.NewRecorder()
		desk(w, r, mc)
		if w.Code != want {
			t.Fatal(w.Code)
		}
	}
	write("bad", 403)
	owner = "someone"
	write("x", 403)
	owner = u
	write("x", 200)
	for _, uid := range []string{u, "other"} {
		d, code := deskFile(uid, "example.com", deskRequest{Action: "read"}, nil)
		if code != 200 || (uid == u) != (d.Bindings[p].Repo != "") {
			t.Fatal("cross-account or missing binding")
		}
	}
}

type forgeTestTransport func(*http.Request) (*http.Response, error)

func (f forgeTestTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func TestDeskForge(t *testing.T) {
	t.Setenv("FLEET_GITLAB_HOST", "git.example.test, git.second.test")
	if host, repoPath, ok := splitRepo("https://git.second.test/group/sub/repo"); !ok || host != "git.second.test" || repoPath != "group/sub/repo" {
		t.Fatalf("multi-host gitlab failed: %q %q %v", host, repoPath, ok)
	}
	if _, _, ok := splitRepo("https://git.unlisted.test/org/repo"); ok {
		t.Fatal("unlisted gitlab host allowed")
	}
	for _, bad := range []string{"https://github.com/a/..", "https://github.com/a/b?a", "https://github.com@localhost/a/b", "https://127.0.0.1/a/b", "http://github.com/a/b", "https://github.com/a/b%2Fc", "https://gitlab.com/org/../repo"} {
		if _, _, ok := splitRepo(bad); ok {
			t.Fatal(bad)
		}
	}
	repo := "https://github.com/org/demo"
	t.Setenv("FLEET_FORGE_OWNER", "u")
	t.Setenv("FLEET_FORGE_REPO", repo)
	t.Setenv("FLEET_FORGE_TOKEN", "test-only")
	prev := forgeClient.Transport
	defer func() { forgeClient.Transport = prev }()
	var auth, endpoint string
	forgeClient.Transport = forgeTestTransport(func(r *http.Request) (*http.Response, error) {
		auth = r.Header.Get("Authorization")
		endpoint = r.URL.EscapedPath()
		body := `[{"number":1,"pull_request":{}},{"number":2,"iid":6,"title":"sample","body":"hidden"}]`
		if strings.Contains(endpoint, "/check-runs") {
			body = `{"check_runs":[{"status":"completed","conclusion":"failure"}]}`
		} else if strings.Contains(endpoint, "/pulls/") {
			body = `{"head":{"sha":"` + strings.Repeat("a", 40) + `"}}`
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body))}, nil
	})
	fetch := func(id, repo, act string) string {
		v, code := repoRead(context.Background(), id, deskRequest{Action: act, Repo: repo, Issue: 1})
		if code != 200 {
			t.Fatal(code)
		}
		b, _ := json.Marshal(v)
		return string(b)
	}
	if got := fetch("u", repo, "issues"); auth != "Bearer test-only" || strings.Contains(got, "hidden") || strings.Contains(got, `"number":1`) {
		t.Fatal(got)
	}
	if got := fetch("other", repo, "ci"); auth != "" || !strings.Contains(got, "failure") {
		t.Fatal(got)
	}
	if got := fetch("u", "https://git.example.test/a/b/c", "changes"); auth != "" || endpoint != "/api/v4/projects/a%2Fb%2Fc/merge_requests" || !strings.Contains(got, `"number":6`) {
		t.Fatal(endpoint, got)
	}
}
