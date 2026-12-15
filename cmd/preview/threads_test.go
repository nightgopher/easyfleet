package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestLinkThread(t *testing.T) {
	chats := []chatRef{{"a", "w", "u", "p", "one"}, {"b", "w", "u", "p", "two"}, {"c", "w", "u", "p", "three"}, {"foreign", "w", "v", "p", "four"}, {"another", "v", "u", "p", "five"}, {"wrong", "w", "u", "x", "six"}, {"duplicate", "w", "u", "p", "one"}}
	all := map[string]thread{}
	for _, id := range []string{"foreign", "another", "wrong", "duplicate", "missing"} {
		if linkThread(all, chats, "u", thread{"a", []string{id}, id}) {
			t.Fatal(id)
		}
	}
	if !linkThread(all, chats, "u", thread{"a", []string{"b"}, "b"}) || !linkThread(all, chats, "u", thread{"a", []string{"b", "c"}, ""}) || all["a"].Default != "b" || len(all["a"].Members) != 3 {
		t.Fatal(all)
	}
	if linkThread(all, chats, "u", thread{"c", []string{"b"}, "b"}) || linkThread(all, chats, "u", thread{"a", nil, "wrong"}) {
		t.Fatal("overlapping or unbound session")
	}
	if !linkThread(all, chats, "u", thread{"a", nil, "a"}) || all["a"].Default != "a" {
		t.Fatal("resume")
	}
}
func TestThreadStorage(t *testing.T) {
	t.Setenv("HOME", t.TempDir())
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	user := "u"
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" {
			t.Fatal("unexpected write")
		}
		if r.URL.Path == "/dispatch/me" {
			w.Write([]byte(`{"id":"` + user + `"}`))
			return
		}
		w.Write([]byte(`[{"id":"a","agent_id":"1","workspace_id":"w","creator_id":"u"},{"id":"b","agent_id":"2","workspace_id":"w","creator_id":"u"}]`))
	})
	invoke := func(method string, csrf bool) string {
		r := httptest.NewRequest(method, "http://localhost/dispatch/threads", strings.NewReader(`{"root":"a","members":["b"],"default":"b"}`))
		if csrf {
			r.Header.Set("X-CSRF-Token", "x")
		}
		w := httptest.NewRecorder()
		threads(w, r, mc)
		if !csrf && method == "POST" {
			if w.Code < 400 {
				t.Fatal("missing csrf accepted")
			}
		} else if w.Code != 200 {
			t.Fatal(w.Code)
		}
		return strings.TrimSpace(w.Body.String())
	}
	invoke("POST", false)
	saved := invoke("POST", true)
	if invoke("GET", false) != saved || !strings.Contains(saved, `"default":"b"`) {
		t.Fatal(saved)
	}
	user = "v"
	if invoke("GET", false) != "{}" {
		t.Fatal("another user saw links")
	}
}
