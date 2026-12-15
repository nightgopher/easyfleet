package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestGatewayIntegration(t *testing.T) {
	old, oldOrigin := *directoryDaemon, *apiOrigin
	*directoryDaemon = "test"
	*apiOrigin = "https://api.example.test"
	locations["test"] = []string{"Projects"}
	defer func() { delete(locations, "test"); *directoryDaemon = old; *apiOrigin = oldOrigin }()
	h := production(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/dispatch/runtimes" || r.URL.Query().Get("owner") != "me" {
			w.WriteHeader(404)
			return
		}
		w.Write([]byte(`[{"daemon_id":"test","status":"online"}]`))
	}))
	call := func(host, path, body string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("POST", "https://"+host+path, strings.NewReader(body))
		if host == "fleet-integration" {
			r.Header.Set("Origin", *apiOrigin)
			r.Header.Set("X-Fleet", "1")
			r.Header.Set("X-CSRF-Token", "fixture")
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w
	}
	for _, tc := range []struct {
		host, path, data string
		want             int
	}{
		{"fleet-workbench", "/_directories/next", "{}", 404},
		{"fleet-integration", "/_fleet/dispatch/folders", `{"daemon":"other","parts":[]}`, 404},
		{"fleet-integration", "/_fleet/dispatch/folders", `{"daemon":"test","parts":["Documents"]}`, 403},
		{"fleet-integration", "/_fleet/dispatch/folders", `{"daemon":"test","parts":[]}`, 200},
	} {
		if w := call(tc.host, tc.path, tc.data); w.Code != tc.want {
			t.Fatal(tc, w.Code)
		}
	}
	done := make(chan *httptest.ResponseRecorder, 1)
	go func() {
		done <- call("fleet-integration", "/_fleet/dispatch/folders", `{"daemon":"test","parts":[],"initial":true}`)
	}()
	response := call("fleet-directory-peer", "/_directories/next", "{}")
	var j directoryJob
	if json.Unmarshal(response.Body.Bytes(), &j) != nil || j.ID == "" || j.Parts[0] != "Projects" {
		t.Fatal("job not routed")
	}
	if call("fleet-directory-peer", "/_directories/result", `{"id":"`+j.ID+`","path":"/home/demo/Projects","names":["test-dir"]}`).Code != 204 {
		t.Fatal("result")
	}
	select {
	case r := <-done:
		if r.Code != 200 || !strings.Contains(r.Body.String(), "test-dir") {
			t.Fatal("wrong listing")
		}
	case <-time.After(time.Second):
		t.Fatal("timeout")
	}
}
