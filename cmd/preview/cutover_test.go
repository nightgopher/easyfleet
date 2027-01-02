package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestCutoverBlocksOnlyNativeWrites(t *testing.T) {
	t.Setenv("FLEET_NATIVE_PROJECTS", "native, p2")
	mc := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" {
			t.Fatal("unexpected write")
		}
		if strings.HasSuffix(r.URL.Path, "/old") {
			io.WriteString(w, `{"id":"old","project_id":"native"}`)
			return
		}
		if strings.HasSuffix(r.URL.Path, "/other") {
			io.WriteString(w, `{"id":"other","project_id":"legacy"}`)
			return
		}
		w.WriteHeader(404)
	})
	for _, tc := range []struct {
		sub, body string
		stop      bool
	}{
		{"/chat/sessions", `{"project_id":"native"}`, true},
		{"/chat/sessions", `{"project_id":"legacy"}`, false},
		{"/chat/sessions/old/messages", `{"project_id":"legacy","content":"retry"}`, true},
		{"/chat/sessions/other/messages", `{"content":"hello"}`, false},
		{"/chat/sessions/unknown/messages", "{}", true},
		{"/tasks/old/cancel", "{}", false},
	} {
		r := httptest.NewRequest("POST", "/dispatch"+tc.sub, strings.NewReader(tc.body))
		w := httptest.NewRecorder()
		if stopLegacyDispatch(w, r, mc, tc.sub) != tc.stop {
			t.Fatal(tc)
		}
		if !tc.stop {
			if b, _ := io.ReadAll(r.Body); string(b) != tc.body {
				t.Fatal("legacy body changed")
			}
		} else if w.Code != 409 {
			t.Error(w.Code)
		}
	}
}
