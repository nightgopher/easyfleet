package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestMeetingGate(t *testing.T) {
	old := *directoryDaemon
	*directoryDaemon = "mini"
	defer func() { *directoryDaemon = old }()
	t.Setenv("HOME", t.TempDir())
	other := true
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/dispatch/me":
			w.Write([]byte(`{"id":"u"}`))
		case "/dispatch/runtimes":
			if r.URL.Query().Get("owner") != "me" {
				t.Fatal("unscoped")
			}
			if other {
				w.Write([]byte(`[{"owner_id":"another","daemon_id":"mini"}]`))
			} else {
				w.Write([]byte(`[{"owner_id":"u","daemon_id":"mini"}]`))
			}
		default:
			t.Fatal(r.URL.Path)
		}
	})
	h := production(mc)
	for _, tc := range []struct {
		token    string
		other    bool
		expected int
	}{{"", true, 404}, {"test", true, 403}, {"test", false, 503}} {
		other = tc.other
		r := httptest.NewRequest("POST", "http://fleet-integration/_fleet/dispatch/meetings", strings.NewReader(`{"action":"list"}`))
		r.Header.Set("X-Fleet", "1")
		r.Header.Set("Origin", *apiOrigin)
		r.Header.Set("X-CSRF-Token", tc.token)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != tc.expected {
			t.Fatalf("got %d want %d", w.Code, tc.expected)
		}
	}
}

func TestInboxProjectBindingRequiresPrivateOwner(t *testing.T) {
	old := *directoryDaemon
	*directoryDaemon = "mini"
	defer func() { *directoryDaemon = old }()
	t.Setenv("HOME", t.TempDir())
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/dispatch/me":
			w.Write([]byte(`{"id":"u"}`))
		case "/dispatch/runtimes":
			w.Write([]byte(`[{"owner_id":"u","daemon_id":"mini"}]`))
		case "/dispatch/projects":
			w.Write([]byte(`{"projects":[{"id":"mine","visibility":"private","creator_id":"u"},{"id":"other","visibility":"private","creator_id":"v"}]}`))
		default:
			t.Fatal(r.URL.Path)
		}
	})
	for _, tc := range []struct {
		body string
		code int
	}{
		{`{"action":"inbox-memory","project":"other"}`, 403},
		{`{"action":"expert-factory","project":"other"}`, 403},
		{`{"action":"inbox-memory","project":"mine"}`, 503},
		{`{"action":"inbox-memory","project":"other","clear":true}`, 503},
	} {
		w := httptest.NewRecorder()
		meetings(w, httptest.NewRequest("POST", "/", strings.NewReader(tc.body)), mc)
		if w.Code != tc.code {
			t.Errorf("%s got %d", tc.body, w.Code)
		}
	}
}
