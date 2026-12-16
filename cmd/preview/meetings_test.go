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
