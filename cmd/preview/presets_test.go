package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
)

func TestConcurrentPresetReuse(t *testing.T) {
	const body = `{"runtime_id":"runtime","model":"model","permission_mode":"private"}`
	row := `{"id":"agent","workspace_id":"w","owner_id":"me",` + body[1:]
	var guard sync.Mutex
	creates := 0
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		guard.Lock()
		defer guard.Unlock()
		switch {
		case r.URL.Path == "/dispatch/me":
			io.WriteString(w, `{"id":"me"}`)
		case r.Method == "POST":
			creates++
			io.WriteString(w, row)
		case creates > 0:
			io.WriteString(w, "["+row+"]")
		default:
			io.WriteString(w, "[]")
		}
	})
	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			rec := httptest.NewRecorder()
			preset(rec, httptest.NewRequest("POST", "/dispatch/agents?workspace_id=w", strings.NewReader(body)), mc)
			if rec.Code != 200 || !strings.Contains(rec.Body.String(), `"id":"agent"`) {
				t.Errorf("unexpected response: %v", rec)
			}
		}()
	}
	wg.Wait()
	if creates != 1 {
		t.Fatalf("created %d agents", creates)
	}
}
