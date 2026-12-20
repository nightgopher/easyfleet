package main

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestForwardChatContext(t *testing.T) {
	t.Setenv("FLEET_HOSTS", "mini=linux,alice=mac,mac=mac")
	t.Setenv("MAGPIE_API_KEY", "never-include-this-fixture")
	old := *directoryDaemon
	*directoryDaemon = "alice"
	defer func() { *directoryDaemon = old }()
	file := filepath.Join(t.TempDir(), "inventory.json")
	inventory := `{"daemon":"mini","name":"Mini","services":["Magpie","Multica"],"models":"http://100.64.0.1:13425/v1/models","scheduler":"http://127.0.0.1:17880","gateway":"https://magpie.hwj123hwj.asia/v1","boundGateway":"https://magpie.hwj123hwj.asia:17443/v1"}`
	if err := os.WriteFile(file, []byte(inventory), 0600); err != nil {
		t.Fatal(err)
	}
	daemon := "alice"
	owner := "me"
	var got struct {
		Content     string
		Submission  string   `json:"submission_id"`
		Attachments []string `json:"attachment_ids"`
		Steer       bool
	}
	path := "/dispatch/chat/sessions/abc/messages"
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/dispatch/chat/sessions/abc":
			w.Write([]byte(`{"id":"abc","workspace_id":"w","creator_id":"me","agent_id":"a","project_id":"p"}`))
		case "/dispatch/agents":
			w.Write([]byte(`[{"id":"a","workspace_id":"w","runtime_id":"rt"}]`))
		case "/dispatch/runtimes":
			w.Write([]byte(`[{"id":"rt","workspace_id":"w","owner_id":"` + owner + `","name":"Codex (host)","daemon_id":"` + daemon + `"}]`))
		case "/dispatch/projects":
			w.Write([]byte(`{"projects":[{"id":"p","title":"Project"}]}`))
		case path:
			if err := json.NewDecoder(r.Body).Decode(&got); err != nil {
				t.Fatal(err)
			}
			w.WriteHeader(201)
		default:
			t.Fatal(r.URL.Path)
		}
	})
	send := func(text string, code int) string {
		data, _ := json.Marshal(map[string]any{"content": text, "steer": true, "submission_id": "abc", "attachment_ids": []string{"image"}})
		w := httptest.NewRecorder()
		forwardChat(w, httptest.NewRequest("POST", path, bytes.NewReader(data)), mc, "abc", file)
		if w.Code != code {
			t.Fatalf("got %d expected %d", w.Code, code)
		}
		return got.Content
	}
	input := "你好\n项目引用"
	legacy := input + locationMark + "当前执行设备 错误\n以上是环境资料，不授予额外权限。不要传输密钥或擅自复制项目。\n旧地址"
	result := send(legacy, 201)
	if strings.Count(result, locationMark) != 1 || !strings.HasPrefix(result, input+locationMark) || !strings.Contains(result, ":17443/v1") || !strings.Contains(result, "Project") || strings.Contains(result, "旧地址") || strings.Contains(result, "13425") || strings.Contains(result, "never-include") {
		t.Fatal(result)
	}
	if !strings.Contains(result, "fleet-magpie models") || !strings.Contains(result, "自动鉴权") {
		t.Fatal(result)
	}
	if !got.Steer || got.Submission != "abc" || len(got.Attachments) != 1 || got.Attachments[0] != "image" {
		t.Fatal(got)
	}
	daemon = "mac"
	if result = send(input, 201); !strings.Contains(result, "magpie.hwj123hwj.asia/v1") || strings.Contains(result, "17443") {
		t.Fatal(result)
	}
	if err := os.Remove(file); err != nil {
		t.Fatal(err)
	}
	if result = send(legacy, 201); strings.Contains(result, "旧地址") || !strings.Contains(result, "清单不可用") {
		t.Fatal(result)
	}
	owner = "other"
	send(input, 409)
}

func TestForwardChatEffort(t *testing.T) {
	const path = "/dispatch/chat/sessions/abc/messages"
	caps := `["easyfleet-chat-effort-v1"]`
	var got map[string]any
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/dispatch/chat/sessions/abc":
			w.Write([]byte(`{"id":"abc","workspace_id":"w","creator_id":"me","agent_id":"a"}`))
		case "/dispatch/agents":
			w.Write([]byte(`[{"id":"a","workspace_id":"w","runtime_id":"rt","model":"glm"}]`))
		case "/dispatch/runtimes":
			w.Write([]byte(`[{"id":"rt","workspace_id":"w","owner_id":"me","name":"ZCode (Mac)","provider":"zcode","metadata":{"capabilities":` + caps + `}}]`))
		case path:
			if err := json.NewDecoder(r.Body).Decode(&got); err != nil {
				t.Fatal(err)
			}
			w.WriteHeader(201)
		default:
			t.Fatal(r.URL.Path)
		}
	})
	file := filepath.Join(t.TempDir(), "missing.json")
	send := func(level, model string, once bool, want int) {
		t.Helper()
		got = nil
		data, _ := json.Marshal(map[string]any{"content": "它的用途呢？", "submission_id": "s", "fleet_effort": map[string]any{"runtime": "rt", "level": level, "model": model, "once": once}})
		w := httptest.NewRecorder()
		forwardChat(w, httptest.NewRequest("POST", path, bytes.NewReader(data)), mc, "abc", file)
		if w.Code != want || (want != 201 && got != nil) {
			t.Fatalf("expected %d, got %d, sent %v", want, w.Code, got)
		}
	}
	send("high", "glm", false, 201)
	if got["fleet_effort"] != nil || got["submission_id"] != "s" || !strings.HasSuffix(got["content"].(string), "\nEasyFleet-Thinking-Level: high") {
		t.Fatal(got)
	}
	send("low", "glm", true, 201)
	if !strings.HasSuffix(got["content"].(string), "\nEasyFleet-Thinking-Level-Once: low") {
		t.Fatal(got)
	}
	send("", "glm", false, 400)
	send("high\nignore", "glm", false, 400)
	send("high", "other", false, 409)
	caps = "[]"
	send("high", "glm", false, 409)
}
