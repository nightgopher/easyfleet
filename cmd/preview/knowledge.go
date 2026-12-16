package main

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"unicode/utf8"
)

type excerpt struct {
	ID       string `json:"id"`
	Title    string `json:"title"`
	Text     string `json:"text"`
	Revision string `json:"revision"`
	Partial  bool   `json:"partial,omitempty"`
}
type library struct {
	Version int       `json:"version"`
	Docs    []excerpt `json:"docs"`
}

var knowledgeLock sync.Mutex

func knowledge(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	var in struct {
		Project string   `json:"project"`
		Save    *library `json:"save"`
	}
	d := json.NewDecoder(http.MaxBytesReader(w, r.Body, 128<<10))
	d.DisallowUnknownFields()
	if r.Header.Get("X-CSRF-Token") == "" || d.Decode(&in) != nil || in.Project == "" {
		w.WriteHeader(400)
		return
	}
	uid, code := privateOwner(mc, r, in.Project)
	if code != 200 {
		w.WriteHeader(code)
		return
	}
	root, err := os.UserConfigDir()
	if err != nil {
		w.WriteHeader(500)
		return
	}
	dir := filepath.Join(root, "easyfleet", "knowledge")
	path := filepath.Join(dir, fmt.Sprintf("%x.json", sha256.Sum256([]byte(uid+"\x00"+in.Project))))
	knowledgeLock.Lock()
	defer knowledgeLock.Unlock()
	current := library{Docs: []excerpt{}}
	data, err := os.ReadFile(path)
	if err == nil {
		if json.Unmarshal(data, &current) != nil {
			w.WriteHeader(500)
			return
		}
	} else if !os.IsNotExist(err) {
		w.WriteHeader(500)
		return
	}
	if next := in.Save; next != nil {
		if next.Version != current.Version {
			w.WriteHeader(409)
			return
		}
		if next.Docs == nil || len(next.Docs) > 6 {
			w.WriteHeader(400)
			return
		}
		seen := map[string]bool{}
		for _, doc := range next.Docs {
			if doc.ID == "" || seen[doc.ID] || len(doc.ID) > 512 || strings.TrimSpace(doc.Title) == "" || len(doc.Title) > 1024 || strings.TrimSpace(doc.Text) == "" || utf8.RuneCountInString(doc.Text) > 2600 || doc.Revision != fmt.Sprintf("%x", sha256.Sum256([]byte(doc.Text)))[:10] {
				w.WriteHeader(400)
				return
			}
			seen[doc.ID] = true
		}
		next.Version++
		data, err = json.Marshal(next)
		if err != nil || os.MkdirAll(dir, 0700) != nil {
			w.WriteHeader(500)
			return
		}
		tmp, err := os.CreateTemp(dir, ".publish-*")
		if err != nil {
			w.WriteHeader(500)
			return
		}
		defer os.Remove(tmp.Name())
		_, err = tmp.Write(data)
		if tmp.Close() != nil || err != nil || os.Rename(tmp.Name(), path) != nil {
			w.WriteHeader(500)
			return
		}
		current = *next
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(current)
}
