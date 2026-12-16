package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestKnowledgeScope(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("HOME", dir)
	t.Setenv("XDG_CONFIG_HOME", dir)
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/dispatch/me" {
			w.Write([]byte(`{"id":"u"}`))
			return
		}
		w.Write([]byte(`{"projects":[{"id":"a","creator_id":"u","visibility":"private"},{"id":"b","creator_id":"v","visibility":"private"},{"id":"c","creator_id":"u","visibility":"public"},{"id":"d","creator_id":"u","visibility":"private"}]}`))
	})
	req := func(body string, code int) string {
		w := httptest.NewRecorder()
		r := httptest.NewRequest("POST", "/dispatch/knowledge", strings.NewReader(body))
		r.Header.Set("X-CSRF-Token", "test")
		knowledge(w, r, mc)
		if w.Code != code {
			t.Fatalf("got %d expected %d", w.Code, code)
		}
		return w.Body.String()
	}
	save := `{"project":"a","save":{"version":0,"docs":[{"id":"one","title":"Guide","text":"abc","revision":"ba7816bf8f"}]}}`
	req(`{"project":"b"}`, 403)
	req(`{"project":"c"}`, 403)
	req(strings.Replace(save, "abc", "different", 1), 400)
	req(save, 200)
	req(save, 409)
	if !strings.Contains(req(`{"project":"a"}`, 200), "Guide") || strings.Contains(req(`{"project":"d"}`, 200), "Guide") {
		t.Fatal("cross-project read")
	}
	req(`{"project":"a","save":{"version":1,"docs":[]}}`, 200)
	if strings.Contains(req(`{"project":"a"}`, 200), "Guide") {
		t.Fatal("failed removal")
	}
}
