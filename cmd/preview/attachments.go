package main

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"mime/multipart"
	"net/http"
	"os"
	"path"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

const (
	maxImageAttachment = 8 << 20
	maxFileAttachment  = 50 << 20
	maxJSONAttachment  = 12 << 20
	maxChunkSize       = 4 << 20
	maxChunkCount      = 128
	maxActiveChunked   = 16
	chunkUploadTTL     = 10 * time.Minute
)

var (
	attachmentPath = regexp.MustCompile("^/dispatch/(chat/sessions/([a-zA-Z0-9-]+)/upload|attachments/([a-zA-Z0-9-]+)/(image|text))$")
	uploadIDRe     = regexp.MustCompile("^[a-zA-Z0-9-]{8,64}$")
)

type chunkUpload struct {
	sessionID  string
	name       string
	maxSize    int64
	isImage    bool
	total      int
	nextIndex  int
	fileSize   int64
	written    int64
	lastOffset int64
	tmpPath    string
	updatedAt  time.Time
	inUse      bool
}

var chunkStore = struct {
	mu      sync.Mutex
	uploads map[string]*chunkUpload
}{
	uploads: map[string]*chunkUpload{},
}

func cleanupStaleChunksLocked(now time.Time) {
	for k, u := range chunkStore.uploads {
		if !u.inUse && now.Sub(u.updatedAt) > chunkUploadTTL {
			_ = os.Remove(u.tmpPath)
			delete(chunkStore.uploads, k)
		}
	}
}

func validAttachmentName(name string) bool {
	return name != "" && len(name) <= 255 && !strings.ContainsAny(name, "/\\\r\n\x00")
}

func attachmentRule(name string) (int64, bool, bool) {
	switch strings.ToLower(path.Ext(name)) {
	case ".png", ".jpg", ".jpeg", ".gif", ".webp":
		return maxImageAttachment, true, true
	case ".mp4", ".mov", ".webm", ".m4v",
		".mp3", ".wav", ".m4a", ".ogg",
		".pdf", ".md", ".txt", ".csv", ".json", ".log",
		".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".zip":
		return maxFileAttachment, false, true
	default:
		return 0, false, false
	}
}

// Build the Multica form here so a chat upload cannot bind to issues or tasks.
func attachmentRequest(w http.ResponseWriter, r *http.Request, mc http.Handler, post bool) bool {
	match := attachmentPath.FindStringSubmatch(r.URL.Path)
	if match == nil || r.URL.RawQuery != "" {
		return false
	}
	if post && match[2] != "" {
		rc := http.NewResponseController(w)
		_ = rc.SetReadDeadline(time.Now().Add(3 * time.Minute))
		_ = rc.SetWriteDeadline(time.Now().Add(3 * time.Minute))
		if strings.HasPrefix(strings.ToLower(r.Header.Get("Content-Type")), "multipart/form-data") {
			handleMultipartUpload(w, r, mc, match[2])
			return true
		}
		var in struct {
			Name string
			Data []byte
		}
		if json.NewDecoder(http.MaxBytesReader(w, r.Body, maxJSONAttachment)).Decode(&in) != nil || len(in.Data) == 0 || !validAttachmentName(in.Name) {
			http.Error(w, "invalid attachment", 400)
			return true
		}
		maxSize, isImage, ok := attachmentRule(in.Name)
		if !ok {
			http.Error(w, "unsupported attachment", 415)
			return true
		}
		if int64(len(in.Data)) > maxImageAttachment || int64(len(in.Data)) > maxSize {
			http.Error(w, "attachment too large", 413)
			return true
		}
		if isImage && !imageType(http.DetectContentType(in.Data)) {
			http.Error(w, "invalid image", 415)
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
	if match[4] == "text" {
		if rec.overflow || len(b) > 256<<10 || !utf8.Valid(b) || bytes.IndexByte(b, 0) >= 0 {
			w.WriteHeader(415)
			return true
		}
		w.Header().Set("Cache-Control", "no-store")
		jsonReply(w, map[string]string{"text": string(b)})
		return true
	}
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
	if r.overflow || len(p) > maxImageAttachment-r.body.Len() {
		r.overflow = true
		return len(p), nil
	}
	return r.body.Write(p)
}

func forwardUploadedFile(w http.ResponseWriter, r *http.Request, mc http.Handler, sessionID, name string, tmp *os.File, total int64) {
	if _, err := tmp.Seek(0, io.SeekStart); err != nil {
		http.Error(w, "upload failed", 500)
		return
	}
	var prefix bytes.Buffer
	form := multipart.NewWriter(&prefix)
	_ = form.WriteField("chat_session_id", sessionID)
	_, _ = form.CreateFormFile("file", name)
	suffix := []byte("\r\n--" + form.Boundary() + "--\r\n")

	r.Body = io.NopCloser(io.MultiReader(bytes.NewReader(prefix.Bytes()), tmp, bytes.NewReader(suffix)))
	r.ContentLength = int64(prefix.Len()) + total + int64(len(suffix))
	r.URL.Path = "/dispatch/upload-file"
	r.Header.Set("Content-Type", form.FormDataContentType())
	mc.ServeHTTP(w, r)
}

func handleMultipartUpload(w http.ResponseWriter, r *http.Request, mc http.Handler, sessionID string) {
	r.Body = http.MaxBytesReader(w, r.Body, maxFileAttachment+(1<<20))
	mr, err := r.MultipartReader()
	if err != nil {
		http.Error(w, "invalid attachment", 400)
		return
	}
	meta := map[string]string{}
	var part *multipart.Part
	for {
		p, err := mr.NextPart()
		if err == io.EOF {
			break
		}
		if err != nil {
			var maxErr *http.MaxBytesError
			if errors.As(err, &maxErr) {
				http.Error(w, "attachment too large", 413)
				return
			}
			http.Error(w, "invalid attachment", 400)
			return
		}
		switch p.FormName() {
		case "upload_id", "chunk_index", "chunk_total", "file_size":
			b, rerr := io.ReadAll(io.LimitReader(p, 128))
			_ = p.Close()
			if rerr != nil {
				http.Error(w, "invalid attachment", 400)
				return
			}
			meta[p.FormName()] = strings.TrimSpace(string(b))
		case "file":
			part = p
		default:
			_ = p.Close()
		}
		if part != nil {
			break
		}
	}
	if part == nil {
		http.Error(w, "invalid attachment", 400)
		return
	}
	defer part.Close()

	_, params, perr := mime.ParseMediaType(part.Header.Get("Content-Disposition"))
	name := params["filename"]
	if perr != nil || !validAttachmentName(name) {
		http.Error(w, "invalid attachment", 400)
		return
	}
	maxSize, isImage, ok := attachmentRule(name)
	if !ok {
		http.Error(w, "unsupported attachment", 415)
		return
	}

	if meta["upload_id"] != "" {
		handleChunkedUpload(w, r, mc, sessionID, name, maxSize, isImage, meta, part)
		return
	}

	tmp, err := os.CreateTemp("", "fleet-upload-*")
	if err != nil {
		http.Error(w, "upload failed", 500)
		return
	}
	defer os.Remove(tmp.Name())
	defer tmp.Close()

	head := make([]byte, 512)
	hn, herr := io.ReadFull(part, head)
	if herr != nil && herr != io.EOF && herr != io.ErrUnexpectedEOF {
		var maxErr *http.MaxBytesError
		if errors.As(herr, &maxErr) {
			http.Error(w, "attachment too large", 413)
			return
		}
		http.Error(w, "invalid attachment", 400)
		return
	}
	head = head[:hn]
	if hn == 0 {
		http.Error(w, "invalid attachment", 400)
		return
	}
	if isImage && !imageType(http.DetectContentType(head)) {
		http.Error(w, "invalid image", 415)
		return
	}
	if _, err := tmp.Write(head); err != nil {
		http.Error(w, "upload failed", 500)
		return
	}
	copied, cerr := io.CopyN(tmp, part, maxSize-int64(hn)+1)
	if cerr != nil && cerr != io.EOF {
		var maxErr *http.MaxBytesError
		if errors.As(cerr, &maxErr) {
			http.Error(w, "attachment too large", 413)
			return
		}
		http.Error(w, "invalid attachment", 400)
		return
	}
	total := int64(hn) + copied
	if total > maxSize {
		http.Error(w, "attachment too large", 413)
		return
	}
	forwardUploadedFile(w, r, mc, sessionID, name, tmp, total)
}

func handleChunkedUpload(w http.ResponseWriter, r *http.Request, mc http.Handler, sessionID, name string, maxSize int64, isImage bool, meta map[string]string, part *multipart.Part) {
	uploadID := meta["upload_id"]
	if !uploadIDRe.MatchString(uploadID) {
		http.Error(w, "invalid attachment", 400)
		return
	}
	chunkIndex, err1 := strconv.Atoi(meta["chunk_index"])
	chunkTotal, err2 := strconv.Atoi(meta["chunk_total"])
	fileSize, err3 := strconv.ParseInt(meta["file_size"], 10, 64)
	if err1 != nil || err2 != nil || err3 != nil || chunkTotal < 1 || chunkTotal > maxChunkCount || chunkIndex < 0 || chunkIndex >= chunkTotal || fileSize <= 0 {
		http.Error(w, "invalid attachment", 400)
		return
	}
	if fileSize > maxSize {
		http.Error(w, "attachment too large", 413)
		return
	}

	chunkData, err := io.ReadAll(io.LimitReader(part, maxChunkSize+1))
	if err != nil {
		var maxErr *http.MaxBytesError
		if errors.As(err, &maxErr) {
			http.Error(w, "attachment too large", 413)
			return
		}
		http.Error(w, "invalid attachment", 400)
		return
	}
	if len(chunkData) == 0 || int64(len(chunkData)) > maxChunkSize {
		http.Error(w, "invalid attachment", 400)
		return
	}
	if chunkIndex == 0 && isImage && !imageType(http.DetectContentType(chunkData)) {
		http.Error(w, "invalid image", 415)
		return
	}

	key := sessionID + ":" + uploadID
	now := time.Now()

	chunkStore.mu.Lock()
	cleanupStaleChunksLocked(now)
	u := chunkStore.uploads[key]
	if chunkIndex == 0 {
		if u != nil {
			if u.inUse {
				chunkStore.mu.Unlock()
				http.Error(w, "upload busy", 409)
				return
			}
			_ = os.Remove(u.tmpPath)
			delete(chunkStore.uploads, key)
			u = nil
		}
		if len(chunkStore.uploads) >= maxActiveChunked {
			chunkStore.mu.Unlock()
			http.Error(w, "too many uploads", 429)
			return
		}
		tmp, cerr := os.CreateTemp("", "fleet-chunk-*")
		if cerr != nil {
			chunkStore.mu.Unlock()
			http.Error(w, "upload failed", 500)
			return
		}
		tmpPath := tmp.Name()
		_ = tmp.Close()
		u = &chunkUpload{
			sessionID: sessionID,
			name:      name,
			maxSize:   maxSize,
			isImage:   isImage,
			total:     chunkTotal,
			nextIndex: 0,
			fileSize:  fileSize,
			tmpPath:   tmpPath,
			updatedAt: now,
			inUse:     true,
		}
		chunkStore.uploads[key] = u
	} else {
		if u == nil || u.sessionID != sessionID || u.name != name || u.total != chunkTotal || u.fileSize != fileSize {
			chunkStore.mu.Unlock()
			http.Error(w, "invalid upload session", 409)
			return
		}
		if u.inUse {
			chunkStore.mu.Unlock()
			http.Error(w, "upload busy", 409)
			return
		}
		if chunkIndex != u.nextIndex && chunkIndex != u.nextIndex-1 {
			chunkStore.mu.Unlock()
			http.Error(w, "chunk out of order", 409)
			return
		}
		u.inUse = true
	}
	tmpPath := u.tmpPath
	writeOffset := u.written
	if chunkIndex == u.nextIndex-1 {
		writeOffset = u.lastOffset
	}
	chunkStore.mu.Unlock()

	release := func(remove bool) {
		chunkStore.mu.Lock()
		if cur, ok := chunkStore.uploads[key]; ok && cur == u {
			if remove {
				delete(chunkStore.uploads, key)
			} else {
				u.inUse = false
				u.updatedAt = time.Now()
			}
		}
		chunkStore.mu.Unlock()
		if remove {
			_ = os.Remove(tmpPath)
		}
	}

	if writeOffset+int64(len(chunkData)) > fileSize || writeOffset+int64(len(chunkData)) > maxSize {
		release(true)
		http.Error(w, "attachment too large", 413)
		return
	}

	f, err := os.OpenFile(tmpPath, os.O_RDWR, 0600)
	if err != nil {
		release(true)
		http.Error(w, "upload failed", 500)
		return
	}
	if _, err := f.Seek(writeOffset, io.SeekStart); err != nil {
		_ = f.Close()
		release(true)
		http.Error(w, "upload failed", 500)
		return
	}
	if _, err := f.Write(chunkData); err != nil {
		_ = f.Close()
		release(true)
		http.Error(w, "upload failed", 500)
		return
	}
	newWritten := writeOffset + int64(len(chunkData))
	if err := f.Truncate(newWritten); err != nil {
		_ = f.Close()
		release(true)
		http.Error(w, "upload failed", 500)
		return
	}

	chunkStore.mu.Lock()
	u.lastOffset = writeOffset
	u.written = newWritten
	if chunkIndex == u.nextIndex {
		u.nextIndex++
	}
	u.updatedAt = time.Now()
	isFinal := chunkIndex == chunkTotal-1
	if isFinal {
		delete(chunkStore.uploads, key)
	} else {
		u.inUse = false
	}
	chunkStore.mu.Unlock()

	if !isFinal {
		_ = f.Close()
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusAccepted)
		_ = json.NewEncoder(w).Encode(map[string]any{
			"upload_id":   uploadID,
			"chunk_index": chunkIndex,
			"received":    newWritten,
		})
		return
	}

	defer os.Remove(tmpPath)
	defer f.Close()
	if newWritten != fileSize {
		http.Error(w, "incomplete upload", 400)
		return
	}
	forwardUploadedFile(w, r, mc, sessionID, name, f, newWritten)
}
