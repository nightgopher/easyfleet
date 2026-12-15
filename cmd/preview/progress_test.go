package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestProgressProjection(t *testing.T) {
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.RequestURI() != "/api/tasks/task-1/messages?since=1" {
			t.Error(r.URL)
		}
		io.WriteString(w, `[{"seq":2,"type":"text","content":"ok"},{"seq":3,"type":"tool_use","tool":"read","input":{"file":"private"}},{"seq":4,"type":"tool_result","content":"private","output":"private"},{"seq":5,"type":"reasoning","content":"private"},{"seq":6,"type":"text","content":"private","details_hidden":true}]`)
	}))
	defer up.Close()
	r := httptest.NewRequest("GET", "/dispatch/tasks/task-1/messages?since=1", nil)
	r.Host = addr
	r.Header.Set("X-Fleet", "1")
	w := httptest.NewRecorder()
	handler(proxy(up.URL, false), nil, nil).ServeHTTP(w, r)
	if w.Body.String() != `{"events":[{"seq":2,"type":"text","content":"ok"},{"seq":3,"type":"tool_use","tool":"read"},{"seq":4,"type":"tool_result"}],"last":6}` {
		t.Fatal(w.Code, w.Body.String())
	}
}
