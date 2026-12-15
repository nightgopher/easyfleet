package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestDecisionResponses(t *testing.T) {
	for _, row := range []struct{ reply, platform string }{
		{`{"type":"choice","choice":"mac","confidence":0.9}`, "mac"},
		{`{"type":"choice","choice":"linux","confidence":0.3}`, ""},
		{`{"type":"choice","choice":"arbitrary","confidence":1}`, ""},
		{`{"type":"choice","choice":"mac"}`, ""},
		{"null", ""},
	} {
		s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.Write([]byte(`{"answers":{"platform":` + row.reply + `}}`))
		}))
		result := classify(context.Background(), s.Client(), s.URL, "test", "运行")
		s.Close()
		if result.Platform != row.platform {
			t.Fatal(result)
		}
	}
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { time.Sleep(50 * time.Millisecond) }))
	defer s.Close()
	client := s.Client()
	client.Timeout = 5 * time.Millisecond
	if classify(context.Background(), client, s.URL, "test", "执行").Fallback != "unavailable" {
		t.Fatal("timeout")
	}
}
func TestRoutingScope(t *testing.T) {
	t.Setenv("FLEET_HOSTS", "a=linux,b=mac,c=bad")
	t.Setenv("FLEET_ROUTER_URL", "")
	for _, tc := range []struct {
		auth   bool
		body   string
		status int
	}{
		{false, "", 401}, {false, `{"tags":[0]}`, 401}, {true, "", 200}, {true, `{"tags":[-1]}`, 400}, {true, `{"text":"private"}`, 400}, {true, `{"tags":[1]}`, 200},
	} {
		req := httptest.NewRequest("POST", "/dispatch/routing", strings.NewReader(tc.body))
		if tc.body == "" {
			req.Method = "GET"
		}
		out := httptest.NewRecorder()
		routing(out, req, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/dispatch/me" || r.Method != "GET" {
				t.Fatal("bad path")
			}
			if tc.auth {
				w.Write([]byte(`{"id":"user"}`))
			} else {
				w.WriteHeader(401)
			}
		}))
		if out.Code != tc.status {
			t.Fatal(out.Code, tc)
		}
	}
}
