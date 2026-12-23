package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"time"
)

// Shared services are restricted to the owner of the paired daemon.
func requireOwner(w http.ResponseWriter, r *http.Request, mc http.Handler) string {
	var me struct{ ID string }
	if status := lookup(mc, r, "me", "", &me); status != 200 {
		w.WriteHeader(status)
		return ""
	}
	var list []struct {
		Daemon string `json:"daemon_id"`
		Owner  string `json:"owner_id"`
	}
	if status := lookup(mc, r, "runtimes", "owner=me", &list); status != 200 {
		w.WriteHeader(status)
		return ""
	}
	allowed := false
	for _, v := range list {
		if v.Daemon == *directoryDaemon && v.Daemon != "" && v.Owner == me.ID && me.ID != "" {
			allowed = true
			break
		}
	}
	if !allowed {
		w.WriteHeader(403)
		return ""
	}
	return me.ID
}

func meetings(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	owner := requireOwner(w, r, mc)
	if owner == "" {
		return
	}
	home, _ := os.UserHomeDir()
	socket := filepath.Join(home, ".local/share/easyfleet/meeting-runtime/api.sock")
	client := http.Client{Timeout: 10 * time.Second, Transport: &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", socket)
	}}}
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 16384))
	if err != nil {
		w.WriteHeader(413)
		return
	}
	// A chat may only be associated with a private project owned by this user.
	var payload map[string]json.RawMessage
	if json.Unmarshal(data, &payload) != nil {
		w.WriteHeader(400)
		return
	}
	var action, project string
	var clear bool
	_ = json.Unmarshal(payload["action"], &action)
	_ = json.Unmarshal(payload["project"], &project)
	_ = json.Unmarshal(payload["clear"], &clear)
	if action == "expert-factory" || (action == "inbox-memory" && project != "" && !clear) {
		if uid, code := privateOwner(mc, r, project); code != 200 || uid != owner {
			w.WriteHeader(403)
			return
		}
	}
	req, _ := http.NewRequestWithContext(r.Context(), "POST", "http://meeting/", bytes.NewReader(data))
	req.Header.Set("X-Owner", owner)
	res, err := client.Do(req)
	if err != nil {
		w.WriteHeader(503)
		return
	}
	defer res.Body.Close()
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(res.StatusCode)
	io.Copy(w, res.Body)
}
