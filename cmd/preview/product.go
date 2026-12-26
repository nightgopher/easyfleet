package main

import (
	"context"
	"encoding/json"
	"net/http"
	"time"
)

type productPrefs struct {
	Notes   string   `json:"notes"`
	Sources []string `json:"sources"`
	Model   string   `json:"model"`
}
type productRequest struct {
	Action      string        `json:"action,omitempty"`
	Folder      string        `json:"folder,omitempty"`
	Query       string        `json:"query,omitempty"`
	Offset      int           `json:"offset,omitempty"`
	Items       []string      `json:"items,omitempty"`
	Destination string        `json:"destination,omitempty"`
	Decision    string        `json:"decision,omitempty"`
	Ticket      string        `json:"ticket,omitempty"`
	Project     string        `json:"project"`
	Daemon      string        `json:"daemon"`
	Save        *productPrefs `json:"save,omitempty"`
	ActiveOnly  bool          `json:"activeOnly,omitempty"`
}

func (pool directoryPool) product(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	var req productRequest
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 16384))
	dec.DisallowUnknownFields()
	if r.Header.Get("X-CSRF-Token") == "" || dec.Decode(&req) != nil || req.Project == "" || req.Daemon == "" {
		w.WriteHeader(400)
		return
	}
	owner, code := privateOwner(mc, r, req.Project)
	if code != 200 {
		w.WriteHeader(code)
		return
	}
	if req.Action == "wx-groups" || req.Action == "wx-history" {
		if !validProjectCSRF(r) || !quietOwner(owner) || req.Daemon != *directoryDaemon || req.Save != nil {
			w.WriteHeader(403)
			return
		}
	}
	if req.Action == "publish" {
		d, code := deskFile(owner, r.Host, deskRequest{Action: "read"}, nil)
		if !validProjectCSRF(r) || !quietOwner(owner) || code != 200 || req.Folder == "" || d.Bindings[req.Project].Folder != req.Folder || req.Save != nil {
			w.WriteHeader(403)
			return
		}
	}
	if req.Daemon == "quiet-mini" {
		if !quietOwner(owner) {
			w.WriteHeader(403)
			return
		}
		localQuiet(w, r, req)
		return
	}
	b := pool[folderTarget(req.Daemon)]
	if b == nil || !mayBrowse(mc, r, req.Daemon) {
		w.WriteHeader(403)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 12*time.Second)
	defer cancel()
	b.dispatchJob(w, &directoryJob{Product: &req, ctx: ctx})
}

func privateOwner(mc http.Handler, r *http.Request, project string) (string, int) {
	var me struct{ ID string }
	if status := lookup(mc, r, "me", "", &me); status != 200 {
		return "", status
	}
	var data struct {
		Projects []struct {
			ID, Visibility string
			Creator        string  `json:"creator_id"`
			Archived       *string `json:"archived_at"`
		}
	}
	if status := lookup(mc, r, "projects", "", &data); status != 200 {
		return "", status
	}
	allowed := false
	for _, p := range data.Projects {
		if p.ID == project && me.ID != "" && p.Creator == me.ID && p.Visibility == "private" && p.Archived == nil {
			allowed = true
			break
		}
	}
	if !allowed {
		return "", 403
	}
	return me.ID, 200
}
