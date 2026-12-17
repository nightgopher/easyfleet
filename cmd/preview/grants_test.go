package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestProjectGrants(t *testing.T) {
	t.Setenv("FLEET_MODEL_OWNERS", "owner")
	t.Setenv("FLEET_FOLDER_PEERS", "fleet-folders-device=d")
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/dispatch/me":
			jsonReply(w, map[string]string{"id": "owner"})
		case "/dispatch/projects":
			w.Write([]byte(`{"projects":[{"id":"one","visibility":"private","creator_id":"owner"},{"id":"two","visibility":"private","creator_id":"other"}]}`))
		case "/dispatch/projects/one/resources":
			w.Write([]byte(`{"resources":[{"resource_type":"local_directory","resource_ref":{"daemon_id":"d"}},{"resource_type":"local_directory","resource_ref":{"daemon_id":"offline"}}]}`))
		case "/dispatch/runtimes":
			w.Write([]byte(`[{"daemon_id":"d","status":"online"}]`))
		default:
			w.WriteHeader(403)
		}
	})
	b := newBroker()
	pool := directoryPool{"fleet-folders-device": b}
	calls := 0
	post := func(body, csrf string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("POST", "/dispatch/project-model", strings.NewReader(body))
		r.AddCookie(&http.Cookie{Name: "multica_csrf_session", Value: "test"})
		r.Header.Set("X-CSRF-Token", csrf)
		w := httptest.NewRecorder()
		pool.grants(w, r, mc, func(owner string, in modelRequest) (grantResult, error) {
			calls++
			if owner != "owner" {
				t.Fatal("wrong owner")
			}
			return grantResult{grantView: grantView{Revision: 1, Enabled: true, Daily: 20000000, Used: 236}, Secret: "private-fixture"}, nil
		})
		return w
	}
	for _, tc := range []struct {
		body, csrf string
		code       int
	}{
		{`{"project":"one","action":"status"}`, "bad", 403},
		{`{"project":"two","action":"revoke"}`, "test", 403},
		{`{"project":"one","action":"sync","daemon":"bad"}`, "test", 403},
		{`{"project":"one","action":"sync","daemon":"offline"}`, "test", 409},
		{`{"project":"one","action":"enable","daily":20000001,"model":"x"}`, "test", 400},
		{`{"project":"one","action":"enable","secret":"invalid"}`, "test", 400},
	} {
		if got := post(tc.body, tc.csrf); got.Code != tc.code {
			t.Fatalf("%s returned %d", tc.body, got.Code)
		}
	}
	if calls != 0 {
		t.Fatal("unauthorized adapter call")
	}
	for _, action := range []string{"status", "sync"} {
		next := make(chan grantJob, 1)
		go func() {
			w := httptest.NewRecorder()
			b.worker(w, httptest.NewRequest("POST", "/_directories/next", nil))
			var job directoryJob
			json.Unmarshal(w.Body.Bytes(), &job)
			if job.Grant == nil {
				close(next)
				return
			}
			next <- *job.Grant
			b.worker(httptest.NewRecorder(), httptest.NewRequest("POST", "/_directories/result", strings.NewReader(`{"id":"`+job.ID+`","grantStatus":"configured","path":"/private-fixture"}`)))
		}()
		body := `{"project":"one","action":"status"}`
		if action == "sync" {
			body = `{"project":"one","action":"sync","daemon":"d","revision":1}`
		}
		w := post(body, "test")
		if w.Code != 200 || strings.Contains(w.Body.String(), "private-fixture") || !strings.Contains(w.Body.String(), "configured") || !strings.Contains(w.Body.String(), "offline") {
			t.Fatal(w.Code, w.Body.String())
		}
		job := <-next
		if job.Project != "one" || job.Check != (action == "status") || (job.Secret != "") != (action == "sync") {
			t.Fatal("bad grant delivery")
		}
	}
}
