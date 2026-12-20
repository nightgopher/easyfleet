package main

import (
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestLocalModeEndpoints(t *testing.T) {
	state := newLocalState(true)
	h := localHandler(state)

	// 1. Status & history
	w := httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("GET", "http://127.0.0.1:8080/api/status", nil))
	if w.Code != 200 {
		t.Fatalf("/api/status: got %d", w.Code)
	}
	var snap Snapshot
	if err := json.Unmarshal(w.Body.Bytes(), &snap); err != nil {
		t.Fatalf("decode status: %v", err)
	}
	if len(snap.Devices) != 2 || !snap.Devices[0].Self || snap.Devices[0].Metrics == nil {
		t.Fatalf("unexpected devices in demo mode: %+v", snap.Devices)
	}

	w = httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("GET", "http://127.0.0.1:8080/api/history/local-host", nil))
	if w.Code != 200 {
		t.Fatalf("/api/history/local-host: got %d", w.Code)
	}

	// 2. Workbench bootstrap endpoints
	for _, p := range []string{"/dispatch/me", "/dispatch/workspaces", "/dispatch/runtimes", "/dispatch/agents", "/dispatch/projects", "/dispatch/chat/sessions"} {
		w = httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest("GET", "http://127.0.0.1:8080"+p, nil))
		if w.Code != 200 {
			t.Fatalf("GET %s: got %d", p, w.Code)
		}
	}

	// 3. Send a message in the welcome session
	w = httptest.NewRecorder()
	req := httptest.NewRequest("POST", "http://127.0.0.1:8080/dispatch/chat/sessions/session-local-welcome/messages", strings.NewReader(`{"content":"你好 EasyFleet"}`))
	req.Header.Set("Content-Type", "application/json")
	h.ServeHTTP(w, req)
	if w.Code != 201 {
		t.Fatalf("POST message: got %d (%s)", w.Code, w.Body.String())
	}

	w = httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("GET", "http://127.0.0.1:8080/dispatch/chat/sessions/session-local-welcome/messages", nil))
	if w.Code != 200 || !strings.Contains(w.Body.String(), "你好 EasyFleet") || !strings.Contains(w.Body.String(), "本地体验模式模拟回复") {
		t.Fatalf("GET messages after send: code=%d body=%s", w.Code, w.Body.String())
	}

	// 4. Index HTML includes local mode banner
	w = httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("GET", "http://127.0.0.1:8080/", nil))
	if w.Code != 200 || !strings.Contains(w.Body.String(), "EasyFleet 本地体验模式") {
		t.Fatalf("GET /: code=%d", w.Code)
	}
}

func TestLocalProjectLifecycle(t *testing.T) {
	h := localHandler(newLocalState(true))
	request := func(method, path, body string) string {
		t.Helper()
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest(method, "http://127.0.0.1:8080/dispatch/"+path, strings.NewReader(body)))
		if w.Code != 200 {
			t.Fatalf("%s %d", path, w.Code)
		}
		return w.Body.String()
	}
	const rename = `{"project":"proj-local-1","action":"rename","expected":"本地工作区","title":"Demo"}`
	request("POST", "project-action", rename)
	request("POST", "project-action", `{"project":"proj-local-1","action":"archive","expected":"Demo"}`)
	if strings.Contains(request("GET", "projects", ""), "Demo") || !strings.Contains(request("GET", "projects?include_archived=true", ""), "archived_at") {
		t.Fatal("archive not reflected")
	}
	if !strings.Contains(request("GET", "chat/sessions", ""), "session-local-welcome") {
		t.Fatal("lost history")
	}
	request("POST", "project-action", `{"project":"proj-local-1","action":"restore","expected":"Demo"}`)
	if !strings.Contains(request("GET", "projects", ""), `"title":"Demo"`) {
		t.Fatal("missing restored title")
	}
}
