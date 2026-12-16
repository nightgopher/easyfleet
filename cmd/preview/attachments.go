package main

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"io"
	"mime/multipart"
	"net/http"

	"path"
	"regexp"
	"strings"
)

const maxAttachment = 8 << 20

var attachmentPath = regexp.MustCompile("^/dispatch/(chat/sessions/([a-zA-Z0-9-]+)/upload|attachments/([a-zA-Z0-9-]+)/image)$")

// Build the Multica form here so a chat upload cannot bind to issues or tasks.
func attachmentRequest(w http.ResponseWriter, r *http.Request, mc http.Handler, post bool) bool {
	match := attachmentPath.FindStringSubmatch(r.URL.Path)
	if match == nil || r.URL.RawQuery != "" {
		return false
	}
	if post && match[2] != "" {
		var in struct {
			Name string
			Data []byte
		}
		if json.NewDecoder(http.MaxBytesReader(w, r.Body, 12<<20)).Decode(&in) != nil || len(in.Data) == 0 || len(in.Data) > maxAttachment || len(in.Name) > 255 || in.Name == "" || strings.ContainsAny(in.Name, "/\\\r\n\x00") {
			http.Error(w, "invalid attachment", 400)
			return true
		}
		mime := http.DetectContentType(in.Data)
		switch strings.ToLower(path.Ext(in.Name)) {
		case ".png", ".jpg", ".jpeg", ".gif", ".webp":
			if !imageType(mime) {
				http.Error(w, "invalid image", 415)
				return true
			}
		case ".pdf", ".md", ".txt", ".csv", ".json", ".log":
		default:
			http.Error(w, "unsupported attachment", 415)
			return true
		}
		var buf bytes.Buffer
		form := multipart.NewWriter(&buf)
		form.WriteField("chat_session_id", match[2])
		file, _ := form.CreateFormFile("file", in.Name)
		file.Write(in.Data)
		form.Close()
		r.Body = io.NopCloser(&buf)
		r.ContentLength = int64(buf.Len())
		r.URL.Path = "/dispatch/upload-file"
		r.Header.Set("Content-Type", form.FormDataContentType())
		mc.ServeHTTP(w, r)
		return true
	}
	if r.Method != "GET" || match[3] == "" {
		return false
	}
	r.URL.Path = "/dispatch/attachments/" + match[3] + "/download"
	rec := &imageResponse{header: make(http.Header), code: 200}
	mc.ServeHTTP(rec, r)
	if rec.code != 200 {
		w.WriteHeader(rec.code)
		return true
	}
	b := rec.body.Bytes()
	mime := http.DetectContentType(b)
	if rec.overflow || !imageType(mime) {
		http.Error(w, "invalid image", 415)
		return true
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]string{"src": "data:" + mime + ";base64," + base64.StdEncoding.EncodeToString(b)})
	return true
}
func imageType(mime string) bool {
	return mime == "image/png" || mime == "image/jpeg" || mime == "image/gif" || mime == "image/webp"
}

// Keep upstream headers and arbitrary data out of the browser response.
type imageResponse struct {
	header   http.Header
	code     int
	body     bytes.Buffer
	overflow bool
}

func (r *imageResponse) Header() http.Header  { return r.header }
func (r *imageResponse) WriteHeader(code int) { r.code = code }
func (r *imageResponse) Write(p []byte) (int, error) {
	if r.overflow || len(p) > maxAttachment-r.body.Len() {
		r.overflow = true
		return len(p), nil
	}
	return r.body.Write(p)
}
