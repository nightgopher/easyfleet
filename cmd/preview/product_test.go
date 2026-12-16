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
