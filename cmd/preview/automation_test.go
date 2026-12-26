package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestAutomationBridge(t *testing.T) {
	const id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
	const timer = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
	const path = "/dispatch/autopilots/" + id
	const base = `"id":"` + id + `","expected":"v1"`
	old := *apiOrigin
	*apiOrigin = "https://api.example.test"
	defer func() { *apiOrigin = old }()
	allowed := true
	var written string
	upstream := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "GET" {
			switch r.URL.Path {
			case path:
				fmt.Fprintf(w, `{"autopilot":{"id":"%s","updated_at":"v1","status":"active","can_write":%t},"triggers":[{"id":"%s","kind":"schedule","updated_at":"v2"},{"kind":"webhook","webhook_token":"sensitive","webhook_url":"sensitive"}]}`, id, allowed, timer)
			case "/dispatch/autopilots/cron-preview":
				if r.URL.Query().Get("expr") != "0 9 * * *" || r.URL.Query().Get("tz") != "Asia/Shanghai" {
					t.Error("incorrect preview")
				}
				fmt.Fprint(w, `{"next_runs":[]}`)
			case path + "/runs":
				if r.URL.RawQuery != "limit=20&offset=20" {
					t.Error("unexpected pagination")
				}
				fmt.Fprint(w, `{"runs":[]}`)
			default:
				t.Fatalf("unexpected upstream %s", r.URL)
			}
			return
		}
		var b map[string]string
		if err := json.NewDecoder(r.Body).Decode(&b); err != nil {
			t.Fatal(err)
		}
		raw, _ := json.Marshal(b)
		written = r.Method + " " + r.URL.RequestURI() + " " + string(raw)
		fmt.Fprint(w, `{}`)
	})
	h := production(upstream)
	send := func(method, sub, data string, cookie bool, code int, expect string) {
		t.Helper()
		written = ""
		req := httptest.NewRequest(method, "https://fleet-integration/_fleet/dispatch/"+sub, strings.NewReader(data))
		req.Header.Set("X-Fleet", "1")
		req.Header.Set("Origin", *apiOrigin)
		req.Header.Set("X-CSRF-Token", "demo")
		if cookie {
			req.AddCookie(&http.Cookie{Name: "multica_csrf", Value: "demo"})
		}
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, req)
		if rec.Code != code || written != expect || strings.Contains(rec.Body.String(), "sensitive") {
			t.Fatalf("%s %s: status %d, write %q, response %s", sub, data, rec.Code, written, rec.Body)
		}
	}
	send("GET", "autopilots/"+id, "", false, 200, "")
	send("GET", "autopilots/"+id+"/runs?offset=20", "", false, 200, "")
	send("GET", "autopilots/"+id+"/triggers/"+timer+"/signing-secret", "", true, 404, "")
	send("POST", "automation", `{"action":"preview","cron":"0 9 * * *","zone":"Asia/Shanghai"}`, true, 200, "")
	send("POST", "automation", `{"action":"create","title":"Task","description":"Check","agent":"`+id+`","mode":"run_only"}`, true, 200, `POST /dispatch/autopilots {"assignee_id":"`+id+`","description":"Check","execution_mode":"run_only","title":"Task"}`)
	change := func(action string, cookie bool, code int, expect string) {
		t.Helper()
		send("POST", "automation", `{`+base+`,"action":"`+action+`"}`, cookie, code, expect)
	}
	change("pause", false, 403, "")
	change("pause", true, 200, "PATCH "+path+` {"status":"paused"}`)
	change("resume", true, 200, "PATCH "+path+` {"status":"active"}`)
	change("run", true, 200, "POST "+path+"/trigger {}")
	change("delete", true, 200, "DELETE "+path+" {}")
	send("POST", "automation", `{`+base+`,"action":"schedule","cron":"0 9 * * *","zone":"UTC","trigger":"`+timer+`","trigger_version":"v2"}`, true, 200, "PATCH "+path+"/triggers/"+timer+` {"cron_expression":"0 9 * * *","timezone":"UTC"}`)
	send("POST", "automation", `{`+base+`,"action":"schedule","cron":"0 9 * * *","zone":"UTC"}`, true, 409, "")
	send("POST", "automation", `{"id":"`+id+`","expected":"stale","action":"delete"}`, true, 409, "")
	send("POST", "automation", `{`+base+`,"action":"run","path":"/me"}`, true, 400, "")
	allowed = false
	change("run", true, 403, "")
	change("delete", true, 403, "")
}
