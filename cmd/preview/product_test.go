package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestProductPrivateScope(t *testing.T) {
	t.Setenv("FLEET_FOLDER_PEERS", "fleet-folders-test=d")
	b := newBroker()
	pool := directoryPool{"fleet-folders-test": b}
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/dispatch/me":
			w.Write([]byte(`{"id":"me"}`))
		case "/dispatch/projects":
			w.Write([]byte(`{"projects":[{"id":"own","creator_id":"me","visibility":"private"},{"id":"other","creator_id":"other","visibility":"private"},{"id":"team","creator_id":"me","visibility":"public"}]}`))
		case "/dispatch/runtimes":
			w.Write([]byte(`[{"daemon_id":"d","status":"online"}]`))
		default:
			t.Errorf("unknown lookup %s", r.URL.Path)
		}
	})
	req := func(id string) int {
		w := httptest.NewRecorder()
		r := httptest.NewRequest("POST", "/dispatch/product", strings.NewReader(`{"project":"`+id+`","daemon":"d"}`))
		r.Header.Set("X-CSRF-Token", "unit")
		pool.product(w, r, mc)
		return w.Code
	}
	for _, id := range []string{"team", "other", "missing"} {
		if req(id) != 403 {
			t.Fatal(id)
		}
	}
	done := make(chan int, 1)
	go func() { done <- req("own") }()
	select {
	case j := <-b.jobs:
		if j.Product.Project != "own" {
			t.Fatal("wrong project")
		}
		j.result <- &listing{Product: []byte(`{}`)}
	case <-time.After(time.Second):
		t.Fatal("job not delivered")
	}
	if <-done != 200 {
		t.Fatal("request failed")
	}
}

func TestMiniQuietOwner(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/dispatch/me" {
			w.Write([]byte(`{"id":"me"}`))
			return
		}
		w.Write([]byte(`{"projects":[{"id":"p","visibility":"private","creator_id":"me"}]}`))
	})
	for _, owner := range []string{"", "another", "me"} {
		t.Setenv("FLEET_QUIET_OWNER", owner)
		r := httptest.NewRequest("POST", "/dispatch/product", strings.NewReader(`{"project":"p","daemon":"quiet-mini","action":"browse"}`))
		r.Header.Set("X-CSRF-Token", "test")
		w := httptest.NewRecorder()
		directoryPool{}.product(w, r, mc)
		if owner != "me" && w.Code != 403 || owner == "me" && w.Code != 502 {
			t.Fatal(owner, w.Code)
		}
		w = httptest.NewRecorder()
		quietStatus(w, r, mc)
		if owner != "me" && w.Code != 403 || owner == "me" && !strings.Contains(w.Body.String(), `"ok":false`) {
			t.Fatal(owner, w.Code)
		}
	}
}

func TestLibraryOwnerAndReadOnly(t *testing.T) {
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.Write([]byte(`{"id":"me"}`)) })
	for _, c := range []struct {
		owner, body string
		code        int
	}{
		{"another", "{}", 403}, {"", "{}", 403}, {"me", `{"action":"commit"}`, 400}, {"me", `{"id":"id","query":"term"}`, 400},
	} {
		t.Setenv("FLEET_QUIET_OWNER", c.owner)
		w := httptest.NewRecorder()
		quietLibrary(w, httptest.NewRequest("POST", "/dispatch/library", strings.NewReader(c.body)), mc)
		if w.Code != c.code {
			t.Fatal(w.Code)
		}
	}
}
