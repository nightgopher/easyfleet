package main

import (
	"encoding/base64"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestChatAttachments(t *testing.T) {
	png := "\x89PNG\r\n\x1a\n" + strings.Repeat("a", 150000)
	encoded := base64.StdEncoding.EncodeToString([]byte(png))
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/upload-file":
			f, h, err := r.FormFile("file")
			if err != nil {
				t.Error(err)
				return
			}
			defer f.Close()
			b, _ := io.ReadAll(f)
			if string(b) != png || h.Filename != "测试.png" || r.FormValue("chat_session_id") != "abc" || r.FormValue("issue_id") != "" {
				t.Error("incorrect form")
			}
			w.WriteHeader(201)
		case "/api/attachments/abc/download":
			io.WriteString(w, png)
		case "/api/attachments/bad/download":
			io.WriteString(w, "<html>")
		default:
			t.Error(r.URL.Path)
		}
	}))
	defer backend.Close()
	h := handler(proxy(backend.URL, false), nil, nil)
	upload := "/chat/sessions/abc/upload"
	for _, c := range []struct {
		path, body string
		code       int
	}{
		{upload, `{"name":"测试.png","data":"` + encoded + `","issue_id":"other"}`, 201},
		{upload, `{"name":"bad.png","data":"YWJj"}`, 415},
		{upload, `{"name":"../a.txt","data":"YQ=="}`, 400},
		{"/attachments/abc/image", "", 200}, {"/attachments/bad/image", "", 415}, {"/upload-file", "{}", 404},
	} {
		method := "GET"
		if c.body != "" {
			method = "POST"
		}
		req := httptest.NewRequest(method, "http://"+addr+"/dispatch"+c.path, strings.NewReader(c.body))
		req.Header.Set("Origin", "http://"+addr)
		req.Header.Set("X-Fleet", "1")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		if w.Code != c.code || c.code == 200 && !strings.Contains(w.Body.String(), "data:image/png;base64,"+encoded) {
			t.Errorf("%s: %d", c.path, w.Code)
		}
	}
}
