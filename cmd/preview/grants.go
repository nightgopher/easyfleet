package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"regexp"
	"slices"
	"strings"
	"sync"
	"time"
)

type modelRequest struct {
	Project  string `json:"project"`
	Action   string `json:"action"`
	Revision int    `json:"revision"`
	Daily    int    `json:"daily"`
	Model    string `json:"model"`
	Daemon   string `json:"daemon"`
}

// Only this public subset can reach the dispatch bridge.
type grantView struct {
	Enabled  bool          `json:"enabled"`
	Drift    bool          `json:"drift"`
	Revision int           `json:"revision"`
	Daily    int           `json:"daily"`
	Used     int64         `json:"used"`
	Model    string        `json:"model"`
	Models   []string      `json:"models"`
	Devices  []grantDevice `json:"devices"`
}
type grantDevice struct {
	Daemon string `json:"daemon"`
	Status string `json:"status"`
}
type grantResult struct {
	grantView
	Secret   string
	Conflict bool
}
type grantJob struct {
	Project  string `json:"project"`
	Revision int    `json:"revision"`
	Enabled  bool   `json:"enabled"`
	Bound    bool   `json:"bound"`
	Check    bool   `json:"check"`
	Model    string `json:"model"`
	Secret   string `json:"secret,omitempty"`
}

var grantID = regexp.MustCompile("^[a-zA-Z0-9-]{1,80}$")

func localGrant(owner string, in modelRequest) (grantResult, error) {
	var out grantResult
	body, err := json.Marshal(struct {
		modelRequest
		Owner string `json:"owner"`
	}{in, owner})
	if err != nil {
		return out, err
	}
	// Let the adapter finish its atomic operation even on browser disconnect.
	ctx, cancel := context.WithTimeout(context.Background(), 35*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/usr/bin/python3", "-I", "-B", "deploy/project_grants.py")
	cmd.Stdin = bytes.NewReader(body)
	raw, err := cmd.Output()
	if err != nil {
		return out, err
	}
	err = json.Unmarshal(raw, &out)
	return out, err
}

func (pool directoryPool) sendGrant(ctx context.Context, host string, g grantJob) string {
	timeout := 8 * time.Second
	if g.Check {
		timeout = 3 * time.Second
	}
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	j := &directoryJob{Grant: &g, Parts: []string{}, ctx: ctx}
	var raw []byte
	if host == "local" {
		cmd := directoryCommand(ctx, host, "Projects")
		body, _ := json.Marshal(j)
		cmd.Stdin = bytes.NewReader(body)
		var err error
		raw, err = cmd.Output()
		if err != nil {
			return "pending"
		}
	} else if b := pool[host]; b != nil {
		res := httptest.NewRecorder()
		b.dispatchJob(res, j)
		raw = res.Body.Bytes()
	}
	var ack struct {
		Status string `json:"grantStatus"`
	}
	if json.Unmarshal(raw, &ack) == nil && slices.Contains([]string{"configured", "restarted", "pending", "cleared"}, ack.Status) {
		return ack.Status
	}
	return "pending"
}

func (pool directoryPool) grants(w http.ResponseWriter, r *http.Request, mc http.Handler, run func(string, modelRequest) (grantResult, error)) {
	var in modelRequest
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 2048))
	dec.DisallowUnknownFields()
	if dec.Decode(&in) != nil || dec.Decode(new(any)) != io.EOF || !grantID.MatchString(in.Project) || in.Revision < 0 ||
		!slices.Contains([]string{"status", "enable", "sync", "revoke"}, in.Action) ||
		(in.Action == "enable" && (in.Daily < 1 || in.Daily > 20000000 || in.Model == "")) ||
		(in.Action == "sync") != (in.Daemon != "") {
		w.WriteHeader(400)
		return
	}
	if !validProjectCSRF(r) {
		w.WriteHeader(403)
		return
	}
	defer lockProject(in.Project)()
	owner, status := privateOwner(mc, r, in.Project)
	if status != 200 {
		w.WriteHeader(status)
		return
	}
	if !slices.Contains(strings.Split(os.Getenv("FLEET_MODEL_OWNERS"), ","), owner) {
		w.WriteHeader(403)
		return
	}

	var data struct {
		Resources []struct {
			Kind string `json:"resource_type"`
			Ref  struct {
				Daemon string `json:"daemon_id"`
			} `json:"resource_ref"`
		}
	}
	status = lookup(mc, r, "projects/"+in.Project+"/resources", "", &data)
	// A directory outage must not prevent revocation at the gateway.
	if status != 200 && in.Action != "revoke" {
		w.WriteHeader(status)
		return
	}
	var ids []string
	for _, res := range data.Resources {
		id := res.Ref.Daemon
		if res.Kind == "local_directory" && id != "" && !slices.Contains(ids, id) {
			ids = append(ids, id)
		}
	}
	if in.Daemon != "" && !slices.Contains(ids, in.Daemon) {
		w.WriteHeader(403)
		return
	}
	var runtimes []struct {
		Daemon string `json:"daemon_id"`
		Status string `json:"status"`
	}
	online := map[string]bool{}
	if lookup(mc, r, "runtimes", "owner=me", &runtimes) == 200 {
		for _, rt := range runtimes {
			if rt.Status == "online" && folderTarget(rt.Daemon) != "" {
				online[rt.Daemon] = true
			}
		}
	}
	if in.Daemon != "" && !online[in.Daemon] {
		w.WriteHeader(409)
		return
	}
	out, err := run(owner, in)
	if err != nil {
		w.WriteHeader(502)
		return
	}
	if out.Conflict {
		w.WriteHeader(409)
		return
	}
	view := out.grantView
	view.Devices = make([]grantDevice, len(ids))
	var wg sync.WaitGroup
	for i, id := range ids {
		view.Devices[i] = grantDevice{id, "offline"}
		if !online[id] {
			continue
		}
		view.Devices[i].Status = "pending"
		if view.Drift || view.Revision == 0 {
			continue
		}
		job := grantJob{Project: in.Project, Revision: view.Revision, Enabled: view.Enabled, Bound: id == *directoryDaemon, Model: view.Model,
			Check: in.Action == "status" || (in.Action == "sync" && id != in.Daemon)}
		if !job.Check && view.Enabled {
			if out.Secret == "" {
				continue
			}
			job.Secret = out.Secret
		}
		wg.Add(1)
		go func() {
			defer wg.Done()
			view.Devices[i].Status = pool.sendGrant(r.Context(), folderTarget(id), job)
		}()
	}
	wg.Wait()
	jsonReply(w, view)
}

func validProjectCSRF(r *http.Request) bool {
	csrf, err := r.Cookie("multica_csrf_session")
	if err != nil || csrf.Value == "" {
		csrf, err = r.Cookie("multica_csrf")
	}
	return err == nil && csrf.Value != "" && csrf.Value == r.Header.Get("X-CSRF-Token")
}
