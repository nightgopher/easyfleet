package main

import (
	"crypto/ecdh"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	push "github.com/SherClockHolmes/webpush-go"
)

const (
	testUID     = "00000000-0000-0000-0000-000000000001"
	testSession = "00000000-0000-0000-0000-000000000002"
	testTask    = "00000000-0000-0000-0000-000000000003"
)

func alertTestFile(t *testing.T) string {
	dir := t.TempDir()
	t.Setenv("HOME", dir)
	t.Setenv("XDG_CONFIG_HOME", dir)
	return alertFile(testUID)
}
func TestWatchTerminalOnly(t *testing.T) {
	file := alertTestFile(t)
	s := alertStore{}
	if !s.track(testSession, testTask) || s.track(testSession, testTask) {
		t.Fatal("dedup")
	}
	if err := s.save(file); err != nil {
		t.Fatal(err)
	}
	r := httptest.NewRequest("GET", "/", nil)
	code := 502
	pending := "{}"
	rows := "[]"
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "pending-task") {
			w.WriteHeader(code)
			io.WriteString(w, pending)
			return
		}
		io.WriteString(w, rows)
	})
	check := func(want string) {
		t.Helper()
		checkAlerts(file, s, mc, r)
		current, e := loadAlerts(file)
		if e != nil || len(current.Items) != 1 || current.Items[0].State != want {
			t.Fatalf("expected %s", want)
		}
	}
	check("running")
	code = 200
	pending = `{"queued_tasks":[{"task_id":"` + testTask + `"}]}`
	rows = `[{"role":"assistant","task_id":"` + testTask + `"}]`
	check("running")
	pending = "{}"
	rows = `[{"role":"assistant","task_id":"different"}]`
	check("running")
	code = 204
	rows = `[{"role":"assistant","task_id":"` + testTask + `","content":"synthetic private text"}]`
	check("done")
	check("done")
	raw, _ := os.ReadFile(file)
	if strings.Contains(string(raw), "private text") {
		t.Fatal("message persisted")
	}
}
func TestAlertsIdentity(t *testing.T) {
	file := alertTestFile(t)
	uid := testUID
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/dispatch/me":
			jsonReply(w, map[string]string{"id": uid})
		case "/dispatch/chat/sessions/" + testSession + "/messages":
			if r.Method == "POST" {
				io.WriteString(w, `{"task_id":"`+testTask+`"}`)
			} else {
				io.WriteString(w, `[{"role":"assistant","task_id":"`+testTask+`","failure_reason":"synthetic"}]`)
			}
		default:
			io.WriteString(w, "{}")
		}
	})
	r := httptest.NewRequest("POST", "http://fleet-integration/dispatch/chat/sessions/"+testSession+"/messages", nil)
	trackedChat(httptest.NewRecorder(), r, mc, uid, testSession)
	s, _ := loadAlerts(file)
	checkAlerts(file, s, mc, r)
	request := func(csrf, action string, want int) []activity {
		t.Helper()
		req := httptest.NewRequest("POST", "/dispatch/alerts", strings.NewReader(`{"action":"`+action+`","tasks":["`+testTask+`"]}`))
		req.AddCookie(&http.Cookie{Name: "multica_csrf", Value: "ok"})
		req.Header.Set("X-CSRF-Token", csrf)
		w := httptest.NewRecorder()
		alerts(w, req, mc)
		if w.Code != want {
			t.Fatal(w.Code)
		}
		var data struct{ Items []activity }
		json.Unmarshal(w.Body.Bytes(), &data)
		return data.Items
	}
	request("bad", "read", 403)
	items := request("ok", "sync", 200)
	if len(items) != 1 || items[0].Read || items[0].State != "failed" {
		t.Fatal(items)
	}
	uid = testSession
	if len(request("ok", "read", 200)) != 0 {
		t.Fatal("cross-user")
	}
	uid = testUID
	if !request("ok", "read", 200)[0].Read {
		t.Fatal("ack")
	}
}

type fakePush func(*http.Request) (*http.Response, error)

func (f fakePush) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func TestPushDelivery(t *testing.T) {
	file := alertTestFile(t)
	old, origin := pushClient, *uiOrigin
	defer func() { pushClient = old; *uiOrigin = origin }()
	*uiOrigin = "https://example.test"
	count := 0
	pushClient = &http.Client{Transport: fakePush(func(r *http.Request) (*http.Response, error) {
		count++
		body, _ := io.ReadAll(r.Body)
		if r.Header.Get("Content-Encoding") != "aes128gcm" || strings.Contains(string(body), testSession) || len(body) == 0 {
			t.Error("unencrypted")
		}
		return &http.Response{StatusCode: 410, Body: http.NoBody}, nil
	})}
	key, _ := ecdh.P256().GenerateKey(rand.Reader)
	sub := push.Subscription{Keys: push.Keys{Auth: base64.RawURLEncoding.EncodeToString(make([]byte, 16)), P256dh: base64.RawURLEncoding.EncodeToString(key.PublicKey().Bytes())}}
	for _, u := range []string{"http://fcm.googleapis.com/x", "https://127.0.0.1/x", "https://web.push.apple.com:3000/x", "https://fcm.googleapis.com@evil.example/x"} {
		sub.Endpoint = u
		if validPush(sub) {
			t.Fatal("unsafe endpoint")
		}
	}
	sub.Endpoint = "https://web.push.apple.com/test"
	s := alertStore{Devices: map[string]push.Subscription{"a": sub}}
	s.Private, s.Public, _ = push.GenerateVAPIDKeys()
	s.track(testSession, testTask)
	if err := s.save(file); err != nil {
		t.Fatal(err)
	}
	// A real accepted chat must keep being observed after its request ends.
	s.Items = nil
	if err := s.save(file); err != nil {
		t.Fatal(err)
	}
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "POST" {
			jsonReply(w, map[string]string{"task_id": testTask})
			return
		}
		if c, e := r.Cookie("multica_auth"); e != nil || c.Value != "synthetic-session" || len(r.Cookies()) != 1 {
			w.WriteHeader(401)
			return
		}
		if strings.HasSuffix(r.URL.Path, "/pending-task") {
			w.WriteHeader(204)
			return
		}
		io.WriteString(w, `[{"role":"assistant","task_id":"`+testTask+`"}]`)
	})
	r := httptest.NewRequest("POST", "http://fleet-integration/dispatch/chat/sessions/"+testSession+"/messages", nil)
	r.AddCookie(&http.Cookie{Name: "multica_auth", Value: "synthetic-session"})
	r.AddCookie(&http.Cookie{Name: "extra", Value: "other"})
	trackedChat(httptest.NewRecorder(), r, mc, testUID, testSession)
	deadline := time.Now().Add(3 * time.Second)
	for {
		alertLock.Lock()
		_, active := observers[file]
		alertLock.Unlock()
		if !active {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("observer did not stop")
		}
		time.Sleep(time.Millisecond * 5)
	}
	raw, _ := os.ReadFile(file)
	if strings.Contains(string(raw), "synthetic-session") {
		t.Fatal("auth persisted")
	}
	s, _ = loadAlerts(file)
	if len(s.Items) != 1 || s.Items[0].State != "done" {
		t.Fatal("missing completion")
	}
	finishAlert(file, s.Items[0], "done")
	latest, _ := loadAlerts(file)
	if count != 1 || len(latest.Devices) != 0 {
		t.Fatal("dedup or invalidated subscription", count)
	}
}
