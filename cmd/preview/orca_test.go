package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/nightgopher/easyfleet/internal/queue"
)

func TestOrcaSelectiveCutover(t *testing.T) {
	t.Setenv("FLEET_NATIVE_PROJECTS", "")
	file := filepath.Join(t.TempDir(), "routes.json")
	t.Setenv("FLEET_ORCA_ROUTES", file)
	route := orcaRoute{"pr", "ag", "mac", "pi", "sample", "/repo"}
	raw, _ := json.Marshal([]orcaRoute{route})
	if err := os.WriteFile(file, raw, 0600); err != nil {
		t.Fatal(err)
	}
	b := nativeBridge{owner: "u", client: queue.NewClient(filepath.Join(t.TempDir(), "missing"))}
	for _, body := range []string{`{"project_id":"pr","agent_id":"other","fleet_orca_text":true}`, `{"project_id":"pr","agent_id":"ag"}`, `{"project_id":"other","agent_id":"ag","fleet_orca_text":true}`} {
		r := httptest.NewRequest("POST", "/dispatch/chat/sessions", strings.NewReader(body))
		if b.serve(httptest.NewRecorder(), r, "/chat/sessions", true) {
			t.Fatal("intercepted legacy chat", body)
		}
		got, _ := io.ReadAll(r.Body)
		if strings.Contains(string(got), "fleet_orca_text") || !strings.Contains(string(got), "agent_id") {
			t.Fatal(string(got))
		}
	}
	path := "/repo"
	b.mc = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/dispatch/agents":
			io.WriteString(w, `[{"id":"ag","workspace_id":"w","owner_id":"u","permission_mode":"private","runtime_id":"rt","model":"sample"}]`)
		case "/dispatch/runtimes":
			io.WriteString(w, `[{"id":"rt","workspace_id":"w","owner_id":"u","daemon_id":"mac","provider":"pi"}]`)
		case "/dispatch/projects/pr/resources":
			io.WriteString(w, `{"resources":[{"resource_type":"local_directory","resource_ref":{"daemon_id":"mac","local_path":"`+path+`"}}]}`)
		default:
			t.Fatal("unexpected request", r.URL.Path)
		}
	})
	c := queue.Chat{ID: "efc-orca-test", Owner: "u", Agent: "ag", Workspace: "w", Project: "pr", Device: "mac", Model: "sample", Provider: "pi"}
	req := httptest.NewRequest("GET", "/", nil)
	if _, code := b.target(req, c); code != 200 || !writableChat(c) {
		t.Fatal("route rejected", code)
	}
	path = "/elsewhere"
	if _, code := b.target(req, c); code != 409 {
		t.Fatal("project directory changed", code)
	}
	if err := os.WriteFile(file, []byte("[]"), 0600); err != nil {
		t.Fatal(err)
	}
	if writableChat(c) || sessionView(c)["read_only"] != true {
		t.Fatal("rollback allowed old native write")
	}
}
