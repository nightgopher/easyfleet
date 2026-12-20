package main

import (
	"bytes"
	"encoding/base64"
	"io"
	"mime/multipart"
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

func TestMultipartAttachments(t *testing.T) {
	video := append([]byte{0x00, 0x00, 0x00, 0x18, 'f', 't', 'y', 'p', 'm', 'p', '4', '2'}, bytes.Repeat([]byte("v"), 9<<20)...)
	var gotName, gotSession, gotIssue string
	var gotSize int
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/upload-file" {
			t.Errorf("unexpected path %s", r.URL.Path)
			w.WriteHeader(404)
			return
		}
		f, h, err := r.FormFile("file")
		if err != nil {
			t.Error(err)
			w.WriteHeader(400)
			return
		}
		defer f.Close()
		b, _ := io.ReadAll(f)
		gotName = h.Filename
		gotSession = r.FormValue("chat_session_id")
		gotIssue = r.FormValue("issue_id")
		gotSize = len(b)
		w.WriteHeader(201)
		_, _ = w.Write([]byte(`{"id":"vid1"}`))
	}))
	defer backend.Close()
	h := handler(proxy(backend.URL, false), nil, nil)

	send := func(name string, payload []byte) *httptest.ResponseRecorder {
		var buf bytes.Buffer
		mw := multipart.NewWriter(&buf)
		_ = mw.WriteField("issue_id", "evil")
		fw, _ := mw.CreateFormFile("file", name)
		_, _ = fw.Write(payload)
		_ = mw.Close()
		req := httptest.NewRequest("POST", "http://"+addr+"/dispatch/chat/sessions/abc/upload", &buf)
		req.Header.Set("Origin", "http://"+addr)
		req.Header.Set("X-Fleet", "1")
		req.Header.Set("Content-Type", mw.FormDataContentType())
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		return w
	}

	if w := send("演示.mp4", video); w.Code != 201 || gotName != "演示.mp4" || gotSession != "abc" || gotIssue != "" || gotSize != len(video) {
		t.Fatalf("video upload failed: code=%d name=%q session=%q issue=%q size=%d", w.Code, gotName, gotSession, gotIssue, gotSize)
	}
	bigPNG := append([]byte("\x89PNG\r\n\x1a\n"), bytes.Repeat([]byte("a"), maxImageAttachment+1)...)
	if w := send("big.png", bigPNG); w.Code != 413 {
		t.Fatalf("expected 413 for oversize image, got %d", w.Code)
	}
	if w := send("fake.png", []byte("not-a-png")); w.Code != 415 {
		t.Fatalf("expected 415 for invalid image, got %d", w.Code)
	}
	if w := send("page.html", []byte("<html></html>")); w.Code != 415 {
		t.Fatalf("expected 415 for html, got %d", w.Code)
	}
	if w := send("../evil.mp4", []byte("1234")); w.Code != 400 {
		t.Fatalf("expected 400 for traversal filename, got %d", w.Code)
	}
}

func TestChunkedMultipartAttachments(t *testing.T) {
	video := append([]byte{0x00, 0x00, 0x00, 0x18, 'f', 't', 'y', 'p', 'q', 't', ' ', ' '}, bytes.Repeat([]byte("m"), 2<<20+12345)...)
	var gotBytes []byte
	var gotName, gotSession string
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		f, h, err := r.FormFile("file")
		if err != nil {
			t.Error(err)
			w.WriteHeader(400)
			return
		}
		defer f.Close()
		gotBytes, _ = io.ReadAll(f)
		gotName = h.Filename
		gotSession = r.FormValue("chat_session_id")
		w.WriteHeader(201)
		_, _ = w.Write([]byte(`{"id":"mov-chunked-1"}`))
	}))
	defer backend.Close()
	h := handler(proxy(backend.URL, false), nil, nil)

	sendChunk := func(uploadID, name string, idx, total int, fileSize int, chunk []byte) *httptest.ResponseRecorder {
		var buf bytes.Buffer
		mw := multipart.NewWriter(&buf)
		_ = mw.WriteField("upload_id", uploadID)
		_ = mw.WriteField("chunk_index", string(rune('0'+idx)))
		if idx >= 10 {
			t.Fatalf("helper only handles idx < 10")
		}
		_ = mw.WriteField("chunk_total", string(rune('0'+total)))
		_ = mw.WriteField("file_size", fmtInt(fileSize))
		fw, _ := mw.CreateFormFile("file", name)
		_, _ = fw.Write(chunk)
		_ = mw.Close()
		req := httptest.NewRequest("POST", "http://"+addr+"/dispatch/chat/sessions/abc/upload", &buf)
		req.Header.Set("Origin", "http://"+addr)
		req.Header.Set("X-Fleet", "1")
		req.Header.Set("Content-Type", mw.FormDataContentType())
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		return w
	}

	chunkSize := 512 << 10
	totalChunks := (len(video) + chunkSize - 1) / chunkSize
	uploadID := "12345678-1234-1234-1234-123456789abc"
	for i := 0; i < totalChunks; i++ {
		start := i * chunkSize
		end := start + chunkSize
		if end > len(video) {
			end = len(video)
		}
		w := sendChunk(uploadID, "1.mov", i, totalChunks, len(video), video[start:end])
		if i < totalChunks-1 {
			if w.Code != 202 {
				t.Fatalf("chunk %d expected 202, got %d (%s)", i, w.Code, w.Body.String())
			}
			// Simulate retrying chunk 1 (idempotent retry of previous chunk).
			if i == 1 {
				retry := sendChunk(uploadID, "1.mov", i, totalChunks, len(video), video[start:end])
				if retry.Code != 202 {
					t.Fatalf("retry chunk %d expected 202, got %d (%s)", i, retry.Code, retry.Body.String())
				}
			}
		} else {
			if w.Code != 201 {
				t.Fatalf("final chunk expected 201, got %d (%s)", w.Code, w.Body.String())
			}
		}
	}
	if !bytes.Equal(gotBytes, video) || gotName != "1.mov" || gotSession != "abc" {
		t.Fatalf("reassembled mismatch: got %d bytes (want %d), name=%q session=%q", len(gotBytes), len(video), gotName, gotSession)
	}
}

func fmtInt(n int) string {
	if n == 0 {
		return "0"
	}
	var b [20]byte
	i := len(b)
	for n > 0 {
		i--
		b[i] = byte('0' + n%10)
		n /= 10
	}
	return string(b[i:])
}
