package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"sync"
)

// Serialize identical new presets across devices using this gateway. Conversations
// remain separate. Never change an existing agent's model or tool permissions.
var presetLocks [256]sync.Mutex

type presetFields struct {
	Runtime    string `json:"runtime_id"`
	Model      string `json:"model"`
	Level      string `json:"thinking_level"`
	Permission string `json:"permission_mode"`
}

func preset(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	var input struct {
		presetFields
		Name string `json:"name"`
	}
	workspace := r.URL.Query().Get("workspace_id")
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 8192))
	dec.DisallowUnknownFields()
	if dec.Decode(&input) != nil || input.Runtime == "" || input.Permission != "private" || workspace == "" {
		w.WriteHeader(400)
		return
	}
	var user struct{ ID string }
	if lookup(mc, r, "me", "", &user) != 200 || user.ID == "" {
		w.WriteHeader(403)
		return
	}
	key := struct {
		User, Workspace string
		Config          presetFields
	}{user.ID, workspace, input.presetFields}
	// A fixed set of locks bounds memory even as more models are used.
	raw, _ := json.Marshal(key)
	var bucket byte
	for _, v := range raw {
		bucket = bucket*31 + v
	}
	mu := &presetLocks[bucket]
	mu.Lock()
	defer mu.Unlock()
	var rows []json.RawMessage
	if code := lookup(mc, r, "agents", "workspace_id="+url.QueryEscape(workspace), &rows); code != 200 {
		w.WriteHeader(code)
		return
	}
	for _, row := range rows {
		var a struct {
			presetFields
			ID        string
			Owner     string  `json:"owner_id"`
			Workspace string  `json:"workspace_id"`
			Archived  *string `json:"archived_at"`
		}
		if json.Unmarshal(row, &a) == nil && a.ID != "" && a.Owner == user.ID && a.Workspace == workspace && a.Archived == nil && a.presetFields == input.presetFields {
			jsonReply(w, row)
			return
		}
	}
	r.URL.RawQuery = ""
	data, _ := json.Marshal(input)
	r.Body = io.NopCloser(bytes.NewReader(data))
	r.ContentLength = int64(len(data))
	r.Header.Del("Content-Length")
	mc.ServeHTTP(w, r)
}
