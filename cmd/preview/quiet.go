package main

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"os"
	"path/filepath"
	"time"
)

func quietOwner(id string) bool { return id != "" && id == os.Getenv("FLEET_QUIET_OWNER") }

func quietStatus(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	var me struct{ ID string }
	if lookup(mc, r, "me", "", &me) != 200 || !quietOwner(me.ID) {
		w.WriteHeader(403)
		return
	}
	home, err := os.UserHomeDir()
	if err != nil {
		w.WriteHeader(503)
		return
	}
	var status struct {
		Synced    int64 `json:"synced"`
		Conflicts int   `json:"conflicts"`
		OK        bool  `json:"ok"`
	}
	data, err := os.ReadFile(filepath.Join(home, ".local/state/easyfleet/quiet.json"))
	if err != nil || json.Unmarshal(data, &status) != nil {
		status.OK = false
	}
	status.OK = status.OK && status.Conflicts == 0 && time.Since(time.Unix(status.Synced, 0)) < 5*time.Minute
	w.Header().Set("Cache-Control", "no-store")
	jsonReply(w, status)
}

func localQuiet(w http.ResponseWriter, r *http.Request, req productRequest) {
	ctx, cancel := context.WithTimeout(r.Context(), 14*time.Second)
	defer cancel()
	cmd := directoryCommand(ctx, "local", "Projects")
	cmd.Args[len(cmd.Args)-2] = "--quiet"
	body, _ := json.Marshal(req)
	cmd.Stdin = bytes.NewReader(body)
	out, err := cmd.Output()
	if err != nil || !json.Valid(out) {
		http.Error(w, "Quiet unavailable", 502)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.Write(out)
}

// The library belongs to the Quiet owner, independent of project membership.
// Never forward arbitrary product operations or a client-supplied filesystem path.
func quietLibrary(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	var me struct{ ID string }
	if lookup(mc, r, "me", "", &me) != 200 || !quietOwner(me.ID) {
		w.WriteHeader(403)
		return
	}
	var input struct{ ID, Query string }
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 2048))
	dec.DisallowUnknownFields()
	if dec.Decode(&input) != nil || len(input.ID) > 64 || len(input.Query) > 512 || (input.ID != "" && input.Query != "") {
		w.WriteHeader(400)
		return
	}
	localQuiet(w, r, productRequest{Action: "library", Destination: input.ID, Query: input.Query})
}
