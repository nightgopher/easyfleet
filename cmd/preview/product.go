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
	var me struct{ ID string }
	if status := lookup(mc, r, "me", "", &me); status != 200 {
		w.WriteHeader(status)
		return
	}
	var data struct {
		Projects []struct {
			ID, Visibility string
			Creator        string `json:"creator_id"`
		}
	}
	if status := lookup(mc, r, "projects", "", &data); status != 200 {
		w.WriteHeader(status)
		return
	}
	allowed := false
	for _, p := range data.Projects {
		if p.ID == req.Project && me.ID != "" && p.Creator == me.ID && p.Visibility == "private" {
			allowed = true
			break
		}
	}
	b := pool[folderTarget(req.Daemon)]
	if !allowed || b == nil || !mayBrowse(mc, r, req.Daemon) {
		w.WriteHeader(403)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 12*time.Second)
	defer cancel()
	b.dispatchJob(w, &directoryJob{Product: &req, ctx: ctx})
}
