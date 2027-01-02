package main

import (
	"errors"
	"fmt"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"sync"
	"testing"

	"github.com/nightgopher/easyfleet/internal/agent"
	"github.com/nightgopher/easyfleet/internal/queue"
)

func testStore(t *testing.T, db string) *store {
	t.Helper()
	s, err := openStore(db, routes{"mac": {Slots: 2, Projects: map[string][]string{"p": {"pi", "codex", "antigravity"}}}, "other": {Slots: 1, Projects: map[string][]string{"demo": {"pi"}}}})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { s.db.Close() })
	return s
}
func job(id, session string) queue.Submission {
	return queue.Submission{ID: id, Project: "p", Provider: "pi", Job: agent.Job{Session: session, Prompt: "test"}}
}
func claim(i int) queue.Claim {
	return queue.Claim{Project: "p", Provider: "pi", Lease: fmt.Sprintf("%048d", i)}
}

func TestConcurrentClaimsAndSubmission(t *testing.T) {
	s := testStore(t, ":memory:")
	var wg sync.WaitGroup
	for range 20 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if _, e := s.submit(job("first", "a")); e != nil {
				t.Error(e)
			}
		}()
	}
	wg.Wait()
	if _, e := s.submit(job("first", "b")); e != conflict {
		t.Fatal(e)
	}
	for _, j := range []queue.Submission{job("second", "a"), job("third", "b"), job("last", "c")} {
		if _, e := s.submit(j); e != nil {
			t.Fatal(e)
		}
	}
	if _, e := s.claim("other", claim(100)); e != denied {
		t.Fatal("wrong device", e)
	}
	grants := make(chan string, 25)
	for i := range 25 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			a, e := s.claim("mac", claim(i))
			if e != nil {
				t.Error(e)
			} else if a.ID != "" {
				grants <- a.ID
			}
		}()
	}
	wg.Wait()
	close(grants)
	if len(grants) != 2 {
		t.Fatal(len(grants))
	}
	seen := map[string]bool{}
	for id := range grants {
		seen[id] = true
	}
	if !seen["first"] || !seen["third"] {
		t.Fatal(seen)
	}
}

func TestRecoveryAndReplay(t *testing.T) {
	path := filepath.Join(t.TempDir(), "db")
	s := testStore(t, path)
	s.now = func() int64 { return 100 }
	task := job("one", "a")
	for _, j := range []queue.Submission{task, job("two", "a")} {
		if _, e := s.submit(j); e != nil {
			t.Fatal(e)
		}
	}
	q := claim(1)
	for range 2 {
		if a, e := s.claim("mac", q); e != nil || a.ID != task.ID {
			t.Fatal(a, e)
		}
	}
	r := queue.Report{ID: task.ID, Lease: q.Lease, Number: 1, Event: &agent.Event{Provider: "pi", Session: "a", Type: "preparing", Branch: "ef-demo"}}
	if _, e := s.report("other", r); e != denied {
		t.Fatal(e)
	}
	for range 2 {
		if _, e := s.report("mac", r); e != nil {
			t.Fatal(e)
		}
	}
	r.Number = 3
	if _, e := s.report("mac", r); e != conflict {
		t.Fatal("accepted gap")
	}
	s.db.Close()
	s = testStore(t, path)
	s.now = func() int64 { return 135 }
	if e := s.expire(); e != nil {
		t.Fatal(e)
	}
	if a, e := s.claim("mac", claim(2)); e != nil || a.ID != "" {
		t.Fatal("duplicate execution", a, e)
	}
	if a, e := s.submit(task); e != nil || a.Status != "uncertain" || a.Branch != "ef-demo" {
		t.Fatal(a, e)
	}
	if _, e := s.stop(task.ID, false); e != nil {
		t.Fatal(e)
	}
	if a, e := s.report("mac", queue.Report{ID: task.ID, Lease: q.Lease}); e != nil || !a.Cancel {
		t.Fatal(a, e)
	}
	r.Number = 2
	r.Event.Type = "cancelled"
	r.Event.Checkpoint = "saved"
	for range 2 {
		if _, e := s.report("mac", r); e != nil {
			t.Fatal(e)
		}
	}
	if a, e := s.submit(task); e != nil || a.Status != "cancelled" || a.Checkpoint != "saved" {
		t.Fatal(a, e)
	}
	events, e := s.events(queue.Query{ID: task.ID})
	if e != nil || len(events) != 5 {
		t.Fatal(events, e)
	}
	after, e := s.events(queue.Query{ID: task.ID, After: events[2].Cursor})
	if e != nil || len(after) != 2 || after[1].Checkpoint != "saved" {
		t.Fatal(after, e)
	}
	if a, e := s.claim("mac", claim(3)); e != nil || a.ID != "two" {
		t.Fatal(a, e)
	}
	if _, e := s.stop("two", true); e != conflict {
		t.Fatal("released active lease")
	}
}

func TestCancelAndResolve(t *testing.T) {
	s := testStore(t, ":memory:")
	s.now = func() int64 { return 0 }
	if _, e := s.submit(job("a", "a")); e != nil {
		t.Fatal(e)
	}
	if a, e := s.stop("a", false); e != nil || a.Status != "cancelled" {
		t.Fatal(a, e)
	}
	if _, e := s.submit(job("b", "a")); e != nil {
		t.Fatal(e)
	}
	if a, e := s.claim("mac", claim(1)); e != nil || a.ID != "b" {
		t.Fatal(a, e)
	}
	if a, e := s.stop("b", false); e != nil || a.Status != "cancelling" {
		t.Fatal(a, e)
	}
	s.now = func() int64 { return 40 }
	if e := s.expire(); e != nil {
		t.Fatal(e)
	}
	if a, e := s.stop("b", true); e != nil || a.Status != "abandoned" {
		t.Fatal(a, e)
	}
	if _, e := s.report("mac", queue.Report{ID: "b", Lease: claim(1).Lease}); !errors.Is(e, denied) && !errors.Is(e, conflict) {
		t.Fatal(e)
	}
}

func TestBoundaries(t *testing.T) {
	s := testStore(t, ":memory:")
	for _, tc := range []struct {
		device, action, body string
		want                 int
	}{
		{"mac", "tasks", "{}", 403}, {"mac", "submit", "{}", 403}, {"", "claim", "{}", 403},
		{"", "submit", `{"id":"1","provider":"pi","project":"demo","session":"s","prompt":"ok","cwd":"/"}`, 400},
		{"", "submit", `{"id":"1","provider":"codex","project":"demo","session":"s","prompt":"ok"}`, 403},
	} {
		w := httptest.NewRecorder()
		req := httptest.NewRequest("POST", "/"+tc.action, strings.NewReader(tc.body))
		req.Header.Set("Content-Type", "application/json")
		s.api(tc.device).ServeHTTP(w, req)
		if w.Code != tc.want {
			t.Error(tc, w.Code)
		}
	}
	for _, action := range []string{"claim", "report", "resolve", "submit"} {
		req := httptest.NewRequest("POST", "http://local/"+action, nil)
		req.Header.Set("Origin", "http://local")
		if action != "submit" {
			req.Header.Set("Authorization", "Bearer test")
		}
		w := httptest.NewRecorder()
		consoleHandler(nil, "local", "test").ServeHTTP(w, req)
		if w.Code != 403 && w.Code != 404 {
			t.Error(action, w.Code)
		}
	}
}
