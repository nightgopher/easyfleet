package main

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sync"
)

// Store linkage only. The authenticated catalog checks project access for both schedulers.
type thread struct {
	Root    string   `json:"root"`
	Members []string `json:"members"`
	Default string   `json:"default"`
}
type chatRef struct {
	ID        string `json:"id"`
	Workspace string `json:"workspace_id"`
	Creator   string `json:"creator_id"`
	Project   string `json:"project_id"`
	Agent     string `json:"agent_id"`
}

var threadLock sync.Mutex

func lookup(mc http.Handler, r *http.Request, path, query string, out any) int {
	req := r.Clone(r.Context())
	req.Method = "GET"
	req.URL.Path = "/dispatch/" + path
	req.URL.RawPath = ""
	req.URL.RawQuery = query
	req.Body = http.NoBody
	req.ContentLength = 0
	req.Header.Del("Content-Length")
	rec := httptest.NewRecorder()
	mc.ServeHTTP(rec, req)
	if rec.Code != 200 {
		return rec.Code
	}
	if json.Unmarshal(rec.Body.Bytes(), out) != nil {
		return 502
	}
	return 200
}
func linkThread(all map[string]thread, chats []chatRef, uid string, add thread) bool {
	byID := map[string]chatRef{}
	for _, c := range chats {
		if c.Creator == uid && c.ID != "" {
			byID[c.ID] = c
		}
	}
	root, ok := byID[add.Root]
	if !ok || root.Workspace == "" || len(add.Members) > 12 {
		return false
	}
	t, exists := all[add.Root]
	if !exists {
		t = thread{add.Root, []string{add.Root}, add.Root}
	}
	unique := map[string]bool{}
	agents := map[string]bool{}
	var ids []string
	for _, id := range append(t.Members, add.Members...) {
		if unique[id] {
			continue
		}
		c, ok := byID[id]
		if !ok || c.Workspace != root.Workspace || c.Project != root.Project || agents[c.Agent] || c.Agent == "" {
			return false
		}
		unique[id] = true
		agents[c.Agent] = true
		ids = append(ids, id)
	}
	for k, v := range all {
		if k != add.Root {
			for _, id := range v.Members {
				if unique[id] {
					return false
				}
			}
		}
	}
	if len(ids) > 12 {
		return false
	}
	if add.Default != "" {
		if !unique[add.Default] {
			return false
		}
		t.Default = add.Default
	}
	t.Members = ids
	all[t.Root] = t
	return true
}
func threads(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	var me struct{ ID string }
	if code := lookup(mc, r, "me", "", &me); code != 200 {
		w.WriteHeader(code)
		return
	}
	if me.ID == "" {
		w.WriteHeader(401)
		return
	}
	var add thread
	var chats []chatRef
	if r.Method == "POST" {
		if r.Header.Get("X-CSRF-Token") == "" || json.NewDecoder(http.MaxBytesReader(w, r.Body, 8192)).Decode(&add) != nil {
			w.WriteHeader(400)
			return
		}
		if code := lookup(mc, r, "chat/sessions", "status=active", &chats); code != 200 {
			w.WriteHeader(code)
			return
		}
	}
	dir, err := os.UserConfigDir()
	if err != nil {
		w.WriteHeader(500)
		return
	}
	dir = filepath.Join(dir, "easyfleet", "threads")
	path := filepath.Join(dir, fmt.Sprintf("%x.json", sha256.Sum256([]byte(me.ID+"\n"+r.Host))))
	threadLock.Lock()
	defer threadLock.Unlock()
	all := map[string]thread{}
	if data, err := os.ReadFile(path); err == nil {
		if json.Unmarshal(data, &all) != nil || all == nil {
			w.WriteHeader(500)
			return
		}
	} else if !os.IsNotExist(err) {
		w.WriteHeader(500)
		return
	}
	if r.Method == "POST" {
		if !linkThread(all, chats, me.ID, add) {
			w.WriteHeader(409)
			return
		}
		if os.MkdirAll(dir, 0700) != nil {
			w.WriteHeader(500)
			return
		}
		f, err := os.CreateTemp(dir, "link-*")
		if err != nil {
			w.WriteHeader(500)
			return
		}
		defer os.Remove(f.Name())
		err = json.NewEncoder(f).Encode(all)
		if f.Close() != nil || err != nil || os.Rename(f.Name(), path) != nil {
			w.WriteHeader(500)
			return
		}
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(all)
}
