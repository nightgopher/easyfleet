package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestPreviewRoutes(t *testing.T) {
	stub := func(status int) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(status) })
	}
	gateway := handler(stub(201), stub(202), stub(200))
	for _, tc := range []struct {
		method, path string
		valid        bool
		want         int
	}{
		{"GET", "/dispatch/projects", true, 201}, {"GET", "/dispatch/projects/a-1/resources", true, 201}, {"POST", "/dispatch/projects", true, 201},
		{"POST", "/dispatch/project-action", true, 403}, // missing CSRF token
		{"PUT", "/dispatch/projects/a-1", true, 403},
		{"DELETE", "/dispatch/projects/a-1", true, 403},
		{"DELETE", "/dispatch/projects/a-1/resources/r", true, 403},
		{"POST", "/dispatch/projects/a-1/archive", true, 404},
		{"POST", "/dispatch/projects/a-1/restore", true, 404},
		{"GET", "/api/jobs", true, 202}, {"POST", "/api/jobs", true, 404}, {"POST", "/api/approve", true, 404}, {"GET", "/", true, 200}, {"GET", "/api/status", true, 202}, {"GET", "/dispatch/runtimes", true, 201},
		{"GET", "/dispatch/chat/sessions/a-1/pending-task", true, 201},
		{"POST", "/dispatch/chat/sessions/a-1/messages", true, 201},
		{"POST", "/dispatch/runtimes/a-1/models", true, 201},
		{"POST", "/dispatch/tasks/a-1/cancel", true, 201},
		{"GET", "/dispatch/chat/pending-tasks", true, 201},
		{"POST", "/dispatch/chat/pending-tasks", true, 404},
		{"POST", "/dispatch/agents", false, 403},
		{"DELETE", "/dispatch/chat/sessions/a-1", true, 403},
		{"POST", "/dispatch/workspaces", true, 404},
		{"GET", "/dispatch/admin", true, 404}, {"GET", "/main.go", true, 404},
	} {
		r := httptest.NewRequest(tc.method, "http://"+addr+tc.path, nil)
		if tc.valid {
			r.Header.Set("Origin", "http://"+addr)
			r.Header.Set("X-Fleet", "1")
		}
		w := httptest.NewRecorder()
		gateway.ServeHTTP(w, r)
		if w.Code != tc.want {
			t.Errorf("%s %s returned %d", tc.method, tc.path, w.Code)
		}
	}
}

func TestFolderBoundaries(t *testing.T) {
	for _, s := range [][]string{nil, {""}, {"."}, {".."}, {"one/two"}, {".hidden"}, {"one", ".."}, {"a\x00b"}} {
		if (folderRequest{Parts: s}).valid() {
			t.Errorf("accepted %q", s)
		}
	}
	for _, s := range [][]string{{}, {"示例 项目"}, {"a", "b"}} {
		if !(folderRequest{Parts: s}).valid() {
			t.Errorf("rejected %q", s)
		}
	}
}

func TestLocations(t *testing.T) {
	roots := []string{"Workspace", "Projects"}
	start := folderRequest{Initial: true, Parts: []string{}}
	if !start.resolve(roots) || start.Parts[0] != "Workspace" {
		t.Fatal("starting location")
	}
	for _, tc := range []struct {
		parts []string
		want  bool
	}{
		{[]string{}, true}, {[]string{"Projects", "sample"}, true}, {[]string{"Documents"}, false}, {[]string{"Workspace", "..", "Documents"}, false},
	} {
		req := folderRequest{Parts: tc.parts}
		if req.resolve(roots) != tc.want {
			t.Errorf("unexpected access %v", tc.parts)
		}
	}
}

func TestQueueGateway(t *testing.T) {
	const query = "expected_status=queued&chat_session_id=a&queue_action=edit"
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/tasks/b/cancel" && r.URL.RawQuery == query || r.URL.Path == "/api/chat/sessions/a/queued-tasks/b/prioritize" {
			w.WriteHeader(204)
			return
		}
		t.Errorf("unexpected %s", r.URL)
	}))
	defer backend.Close()
	h := handler(proxy(backend.URL, false), nil, nil)
	for _, path := range []string{"/dispatch/tasks/b/cancel?" + query, "/dispatch/chat/sessions/a/queued-tasks/b/prioritize"} {
		req := httptest.NewRequest("POST", "http://"+addr+path, nil)
		req.Header.Set("Origin", "http://"+addr)
		req.Header.Set("X-Fleet", "1")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		if w.Code != 204 {
			t.Errorf("%s: %d", path, w.Code)
		}
	}
}
