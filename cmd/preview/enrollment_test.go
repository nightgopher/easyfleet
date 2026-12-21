package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

func TestDeviceEntry(t *testing.T) {
	old, primary, ui, api := currentPeer, *directoryDaemon, *uiOrigin, *apiOrigin
	defer func() { currentPeer = old; *directoryDaemon = primary; *uiOrigin = ui; *apiOrigin = api }()
	node := "node4"
	currentPeer = func(ip string) string { return node }
	*directoryDaemon = "paired"
	*uiOrigin = "https://work.test"
	*apiOrigin = "https://mc.test"
	file := t.TempDir() + "/enroll.json"
	t.Setenv("FLEET_ENROLLMENTS", file)
	role := "admin"
	h := production(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if role == "" {
			w.WriteHeader(401)
			return
		}
		switch r.URL.Path {
		case "/dispatch/me":
			jsonReply(w, map[string]string{"id": role})
		case "/dispatch/runtimes":
			w.Write([]byte(`[{"daemon_id":"paired","owner_id":"admin"}]`))
		default:
			w.WriteHeader(404)
		}
	}))
	send := func(route, body string, code int) map[string]any {
		verb := "GET"
		if body != "" {
			verb = "POST"
		}
		host, origin := "fleet-enroll", *uiOrigin
		if strings.HasPrefix(route, "/_fleet/") {
			host = "fleet-integration"
			origin = *apiOrigin
		}
		req := httptest.NewRequest(verb, "https://"+host+route, strings.NewReader(body))
		req.Header.Set("Origin", origin)
		req.Header.Set("X-Fleet", "1")
		req.Header.Set("X-Fleet-Peer", "100.64.0.4")
		if route == "/_entry/metrics" {
			req.Header.Del("Origin")
			req.Header.Set("Content-Type", "application/json")
		}
		req.Header.Set("X-CSRF-Token", "fixture")
		req.AddCookie(&http.Cookie{Name: "multica_csrf", Value: "fixture"})
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, req)
		if rec.Code != code {
			t.Fatalf("route %s got %d want %d", route, rec.Code, code)
		}
		var out map[string]any
		json.Unmarshal(rec.Body.Bytes(), &out)
		return out
	}
	admin, join, check := "/_fleet/dispatch/enroll", "/_entry/join", "/_entry/check"
	list := `{"action":"list"}`
	role = ""
	send(admin, list, 401)
	send("/_fleet/dispatch/monitor/status", "", 401)
	role = "other"
	send(admin, list, 403)
	send("/_fleet/dispatch/monitor/jobs", "", 403)
	role = "admin"
	send(check, "", 403)
	send(join, `{"action":"approve"}`, 403)
	send(join, `{"action":"request","kind":"mac","name":"new","ip":"100.64.0.5"}`, 400)
	id := func(data map[string]any) string { return data["entries"].([]any)[0].(map[string]any)["id"].(string) }
	v := send(admin, `{"action":"invite","kind":"team","name":"test"}`, 200)
	tok := v["token"].(string)
	if b, _ := os.ReadFile(file); strings.Contains(string(b), tok) {
		t.Fatal("stored plaintext invite")
	}
	redeem := `{"action":"redeem","token":"` + tok + `"}`
	t.Setenv("FLEET_PEER_SAMPLES", t.TempDir())
	sample := `{"CPU":20,"Memory":{"Used":1,"Total":2},"Disk":{"Used":1,"Total":3},"Load":[0,0,0],"Uptime":1}`
	send("/_entry/metrics", sample, 403)
	send(join, redeem, 200)
	send("/_entry/metrics", sample, 204)
	send("/_entry/metrics", sample, 429)
	send(check, "", 204)
	node = "replacement"
	send("/_entry/metrics", sample, 403)
	send(check, "", 403)
	send(join, redeem, 410)
	node = "node4"
	send(admin, `{"action":"revoke","id":"`+id(v)+`"}`, 200)
	send(check, "", 403)
	send(join, `{"action":"request","kind":"mac","name":"new"}`, 200)
	send(check, "", 403)
	v = send(admin, list, 200)
	send(admin, `{"action":"approve","id":"`+id(v)+`"}`, 200)
	send(check, "", 204)
	send(admin, `{"action":"revoke","id":"`+id(v)+`"}`, 200)
	send(join, `{"action":"request","kind":"windows","name":"Windows PC"}`, 200)
	send(check, "", 403)
	v = send(admin, list, 200)
	send(admin, `{"action":"approve","id":"`+id(v)+`"}`, 200)
	send(check, "", 204)
	if send("/_entry/status", "", 200)["kind"] != "windows" {
		t.Fatal("missing Windows device type")
	}
	send("/_entry/metrics", sample, 403)
	saveEntries(file, []enrollment{{State: "invite", Digest: entryHash(tok), Until: time.Now().Unix() - 1}})
	send(join, redeem, 410)
}
