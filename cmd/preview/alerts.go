package main

import (
	"context"
	"crypto/ecdh"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"

	push "github.com/SherClockHolmes/webpush-go"
)

// Session names and reply bodies never enter the notification store or push payload.
type activity struct {
	Task    string `json:"task"`
	Session string `json:"session"`
	At      int64  `json:"at"`
	State   string `json:"state"`
	Read    bool   `json:"read"`
}
type alertStore struct {
	Items           []activity
	Private, Public string
	Devices         map[string]push.Subscription
}
type alertChange struct {
	Action, Device string
	Scan           bool
	Tasks          []string
	Subscription   push.Subscription
}

var alertLock sync.Mutex
var observers = map[string]bool{}
var lastTest = map[string]time.Time{}
var pushClient = &http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func alertFile(uid string) string {
	dir, err := os.UserConfigDir()
	if err != nil || !ruleID.MatchString(uid) {
		return ""
	}
	return filepath.Join(dir, "easyfleet", "alerts", fmt.Sprintf("%x.json", sha256.Sum256([]byte(uid))))
}
func loadAlerts(file string) (alertStore, error) {
	var store alertStore
	raw, err := os.ReadFile(file)
	if err == nil {
		err = json.Unmarshal(raw, &store)
	} else if os.IsNotExist(err) {
		err = nil
	}
	if store.Devices == nil {
		store.Devices = map[string]push.Subscription{}
	}
	return store, err
}
func (s *alertStore) save(file string) error {
	dir := filepath.Dir(file)
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	f, err := os.CreateTemp(dir, "activity-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	err = json.NewEncoder(f).Encode(s)
	if e := f.Close(); e != nil {
		return e
	}
	if err != nil {
		return err
	}
	return os.Rename(f.Name(), file)
}
func (s *alertStore) track(session, task string) bool {
	if !ruleID.MatchString(task) || !ruleID.MatchString(session) {
		return false
	}
	for _, a := range s.Items {
		if a.Task == task {
			return false
		}
	}
	s.Items = append([]activity{{Task: task, Session: session, At: time.Now().Unix(), State: "running"}}, s.Items...)
	if len(s.Items) > 150 {
		s.Items = s.Items[:150]
	}
	return true
}
func validPush(sub push.Subscription) bool {
	u, err := url.Parse(sub.Endpoint)
	if err != nil || len(sub.Endpoint) > 3000 || u.Scheme != "https" || u.User != nil || u.Fragment != "" || len(u.Path) < 2 {
		return false
	}
	switch u.Host {
	case "web.push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com", "updates-autopush.services.mozilla.com":
	default:
		if !strings.HasSuffix(u.Host, ".notify.windows.com") {
			return false
		}
	}
	auth, e := base64.RawURLEncoding.DecodeString(sub.Keys.Auth)
	if e != nil || len(auth) != 16 {
		return false
	}
	dh, e := base64.RawURLEncoding.DecodeString(sub.Keys.P256dh)
	if e != nil {
		return false
	}
	_, e = ecdh.P256().NewPublicKey(dh)
	return e == nil
}
func sendAlert(store alertStore, sub push.Subscription, a activity) int {
	if !validPush(sub) {
		return 400
	}
	body, _ := json.Marshal(map[string]string{"session": a.Session, "task": a.Task, "state": a.State})
	res, e := push.SendNotification(body, &sub, &push.Options{HTTPClient: pushClient, Subscriber: *uiOrigin, VAPIDPublicKey: store.Public, VAPIDPrivateKey: store.Private, TTL: 3600, Urgency: push.UrgencyHigh})
	if e != nil {
		return 502
	}
	res.Body.Close()
	return res.StatusCode
}

// Observe accepted submissions even if the sender closes the browser immediately.
func trackedChat(w http.ResponseWriter, r *http.Request, mc http.Handler, owner, id string) {
	file := alertFile(owner)
	if file == "" || r.Host != "fleet-integration" {
		mc.ServeHTTP(w, r)
		return
	}
	rec := httptest.NewRecorder()
	mc.ServeHTTP(rec, r)
	var ack struct {
		Task    string `json:"task_id"`
		Steered bool
	}
	if rec.Code >= 200 && rec.Code < 300 && json.Unmarshal(rec.Body.Bytes(), &ack) == nil && !ack.Steered {
		alertLock.Lock()
		s, e := loadAlerts(file)
		if e == nil && s.track(id, ack.Task) && s.save(file) == nil && len(s.Devices) > 0 {
			observe(file, r, mc)
		}
		alertLock.Unlock()
	}
	for k, v := range rec.Header() {
		w.Header()[k] = v
	}
	w.WriteHeader(rec.Code)
	w.Write(rec.Body.Bytes())
}

// Catch ongoing sessions that predate the first visit. Never trust caller-provided task IDs.
func pendingAlerts(mc http.Handler, r *http.Request, uid string) []activity {
	var active struct {
		Tasks []struct {
			Session string `json:"chat_session_id"`
			Task    string `json:"task_id"`
		}
	}
	if lookup(mc, r, "chat/pending-tasks", "", &active) != 200 || len(active.Tasks) == 0 {
		return nil
	}
	var sessions []chatRef
	if lookup(mc, r, "chat/sessions", "status=active", &sessions) != 200 {
		return nil
	}
	var list []activity
	for _, t := range active.Tasks {
		for _, c := range sessions {
			if t.Session == c.ID && c.Creator == uid {
				list = append(list, activity{Session: c.ID, Task: t.Task})
				break
			}
		}
	}
	return list
}

// Test delivery uses only the caller's previously registered browser.
func testAlert(w http.ResponseWriter, file, device string) {
	alertLock.Lock()
	store, e := loadAlerts(file)
	sub, ok := store.Devices[device]
	if e != nil || !ok {
		alertLock.Unlock()
		w.WriteHeader(404)
		return
	}
	if time.Since(lastTest[file]) < 15*time.Second {
		alertLock.Unlock()
		w.WriteHeader(429)
		return
	}
	lastTest[file] = time.Now()
	alertLock.Unlock()
	code := sendAlert(store, sub, activity{State: "test"})
	if code == 410 || code == 404 {
		removeDevice(file, device, sub)
		w.WriteHeader(410)
		return
	}
	if code < 200 || code >= 300 {
		w.WriteHeader(502)
		return
	}
	jsonReply(w, map[string]bool{"accepted": true})
}
func removeDevice(file, key string, sub push.Subscription) {
	alertLock.Lock()
	defer alertLock.Unlock()
	if current, e := loadAlerts(file); e == nil && current.Devices[key] == sub {
		delete(current.Devices, key)
		current.save(file)
	}
}

func alerts(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	w.Header().Set("Cache-Control", "no-store")
	var req alertChange
	if r.Method != "POST" || !validProjectCSRF(r) {
		w.WriteHeader(403)
		return
	}
	if json.NewDecoder(http.MaxBytesReader(w, r.Body, 16384)).Decode(&req) != nil || len(req.Tasks) > 150 {
		w.WriteHeader(400)
		return
	}
	var me struct{ ID string }
	if code := lookup(mc, r, "me", "", &me); code != 200 {
		w.WriteHeader(code)
		return
	}
	file := alertFile(me.ID)
	if file == "" {
		w.WriteHeader(403)
		return
	}
	if req.Action == "test" {
		testAlert(w, file, req.Device)
		return
	}
	var pending []activity
	if req.Action == "sync" && req.Scan {
		pending = pendingAlerts(mc, r, me.ID)
	}
	alertLock.Lock()
	defer alertLock.Unlock()
	store, err := loadAlerts(file)
	if err != nil {
		w.WriteHeader(500)
		return
	}
	changed := false
	switch req.Action {
	case "sync":
		for _, a := range pending {
			if store.track(a.Session, a.Task) {
				changed = true
			}
		}
	case "read":
		for i, a := range store.Items {
			if a.State != "running" && !a.Read && slices.Contains(req.Tasks, a.Task) {
				store.Items[i].Read = true
				changed = true
			}
		}
	case "key":
		if store.Public == "" {
			store.Private, store.Public, err = push.GenerateVAPIDKeys()
			if err != nil {
				w.WriteHeader(500)
				return
			}
			changed = true
		}
	case "enable", "disable":
		if !ruleID.MatchString(req.Device) {
			w.WriteHeader(400)
			return
		}
		if req.Action == "enable" {
			if store.Public == "" || !validPush(req.Subscription) {
				w.WriteHeader(400)
				return
			}
			for k, v := range store.Devices {
				if v.Endpoint == req.Subscription.Endpoint {
					delete(store.Devices, k)
				}
			}
			if _, ok := store.Devices[req.Device]; !ok && len(store.Devices) >= 12 {
				w.WriteHeader(409)
				return
			}
			store.Devices[req.Device] = req.Subscription
		} else {
			delete(store.Devices, req.Device)
		}
		changed = true
	default:
		w.WriteHeader(400)
		return
	}
	if changed && store.save(file) != nil {
		w.WriteHeader(500)
		return
	}
	events := []activity{}
	watch := false
	for _, a := range store.Items {
		if a.State == "running" {
			watch = true
		} else {
			events = append(events, a)
		}
	}
	if _, running := observers[file]; watch && (!running || changed) {
		observe(file, r, mc)
	}
	slices.SortStableFunc(events, func(a, b activity) int { return int(b.At - a.At) })
	_, enabled := store.Devices[req.Device]
	jsonReply(w, map[string]any{"items": events, "enabled": enabled, "publicKey": store.Public, "owner": me.ID})
}

// Caller holds alertLock. One observer per account. For ordinary in-app sync
// it runs once. Only explicit push subscribers need polling after page close.
// Keep just the scoped session in memory while work is pending, never on disk.
func observe(file string, r *http.Request, mc http.Handler) {
	if _, running := observers[file]; running {
		observers[file] = true
		return
	}
	c, e := r.Cookie("multica_auth")
	if e != nil {
		return
	}
	req, _ := http.NewRequest("GET", "http://fleet-integration/dispatch/", nil)
	req.AddCookie(c)
	observers[file] = false
	go func() {
		defer func() {
			alertLock.Lock()
			again := observers[file]
			delete(observers, file)
			if again {
				observe(file, req, mc)
			}
			alertLock.Unlock()
		}()
		end := time.Now().Add(24 * time.Hour)
		for time.Now().Before(end) {
			alertLock.Lock()
			observers[file] = false
			s, e := loadAlerts(file)
			alertLock.Unlock()
			if e != nil {
				return
			}
			ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
			alive := checkAlerts(file, s, mc, req.WithContext(ctx))
			cancel()
			if !alive || len(s.Devices) == 0 {
				return
			}
			time.Sleep(8 * time.Second)
		}
	}()
}
func checkAlerts(file string, s alertStore, mc http.Handler, r *http.Request) (retry bool) {
	// ReverseProxy may abort on a truncated response. This worker runs
	// outside net/http's usual recovery boundary. Keep the task pending.
	defer func() {
		if v := recover(); v != nil {
			if v != http.ErrAbortHandler {
				panic(v)
			}
			retry = true
		}
	}()
	active := false
	for _, a := range s.Items {
		if a.State != "running" {
			continue
		}
		if time.Since(time.Unix(a.At, 0)) > 24*time.Hour {
			finishAlert(file, a, "expired")
			continue
		}
		path := "chat/sessions/" + a.Session
		var p struct {
			Task   string `json:"task_id"`
			Queued []struct {
				Task string `json:"task_id"`
			} `json:"queued_tasks"`
		}
		code := lookup(mc, r, path+"/pending-task", "", &p)
		if code == 401 {
			return false
		}
		if code == 403 || code == 404 {
			finishAlert(file, a, "expired")
			continue
		}
		queued := false
		for _, q := range p.Queued {
			if q.Task == a.Task {
				queued = true
			}
		}
		if (code != 200 && code != 204) || p.Task == a.Task || queued {
			active = true
			continue
		}
		var rows []struct {
			Role    string
			Task    string `json:"task_id"`
			Failure string `json:"failure_reason"`
		}
		if lookup(mc, r, path+"/messages", "", &rows) != 200 {
			active = true
			continue
		}
		state := ""
		for _, m := range rows {
			if m.Task != a.Task {
				continue
			}
			if m.Failure != "" {
				state = "failed"
				break
			}
			if m.Role == "assistant" {
				state = "done"
			}
		}
		if state == "" {
			active = true
			continue
		}
		finishAlert(file, a, state)
	}
	return active
}
func finishAlert(file string, a activity, state string) {
	alertLock.Lock()
	s, err := loadAlerts(file)
	if err != nil {
		alertLock.Unlock()
		return
	}
	i := slices.IndexFunc(s.Items, func(row activity) bool { return row.Task == a.Task && row.State == "running" })
	if i < 0 {
		alertLock.Unlock()
		return
	}
	if state == "expired" {
		s.Items = slices.Delete(s.Items, i, i+1)
	} else {
		a.State = state
		a.At = time.Now().Unix()
		s.Items[i] = a
	}
	err = s.save(file)
	alertLock.Unlock()
	if state == "expired" || err != nil {
		return
	}
	for k, sub := range s.Devices {
		status := sendAlert(s, sub, a)
		if status == 410 || status == 404 {
			removeDevice(file, k, sub)
		}
	}
}
