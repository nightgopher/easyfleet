package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"slices"
	"strings"
	"sync"

	"github.com/nightgopher/easyfleet/internal/project"
)

// Serialize changes to a project's eligibility for model grants with grant changes.
var projectLocks [128]sync.Mutex

func lockProject(id string) func() {
	var key byte
	for _, b := range []byte(id) {
		key = key*31 + b
	}
	mu := &projectLocks[int(key)%len(projectLocks)]
	mu.Lock()
	return mu.Unlock
}

func projectAction(w http.ResponseWriter, r *http.Request, mc http.Handler, run func(string, modelRequest) (grantResult, error)) {
	if !validProjectCSRF(r) {
		w.WriteHeader(403)
		return
	}
	a, err := project.ReadAction(http.MaxBytesReader(w, r.Body, 8192))
	if err != nil {
		w.WriteHeader(400)
		return
	}
	defer lockProject(a.Project)()
	var me struct{ ID string }
	if code := lookup(mc, r, "me", "", &me); code != 200 {
		w.WriteHeader(code)
		return
	}
	var p struct {
		ID, Title, Visibility string
		Creator               string  `json:"creator_id"`
		Archived              *string `json:"archived_at"`
	}
	path := "projects/" + a.Project
	if code := lookup(mc, r, path, "", &p); code != 200 {
		w.WriteHeader(code)
		return
	}
	if me.ID == "" || p.ID != a.Project || p.Creator != me.ID || p.Visibility != "private" {
		w.WriteHeader(403)
		return
	}
	if p.Title != a.Expected || (p.Archived != nil) != (a.Action == "restore") {
		w.WriteHeader(409)
		return
	}
	if a.Action == "archive" || a.Action == "detach" {
		if code := projectIdle(mc, r, p.ID); code != 200 {
			w.WriteHeader(code)
			return
		}
		if slices.Contains(strings.Split(os.Getenv("FLEET_MODEL_OWNERS"), ","), me.ID) {
			state, err := run(me.ID, modelRequest{Project: p.ID, Action: "status"})
			if err != nil {
				w.WriteHeader(503)
				return
			}
			if state.Enabled || state.Drift {
				w.WriteHeader(423)
				return
			}
		}
	}
	// Build a fresh method, path and body. Never proxy arbitrary project mutations.
	raw := []byte("{}")
	switch a.Action {
	case "archive", "restore":
		path += "/" + a.Action
	case "rename":
		r.Method = http.MethodPut
		raw, _ = json.Marshal(map[string]string{"title": a.Title})
	case "detach":
		var data struct {
			Resources []struct {
				ID      string
				Project string `json:"project_id"`
				Kind    string `json:"resource_type"`
				Ref     struct {
					Daemon string `json:"daemon_id"`
					Path   string `json:"local_path"`
				} `json:"resource_ref"`
			}
		}
		if code := lookup(mc, r, path+"/resources", "", &data); code != 200 {
			w.WriteHeader(code)
			return
		}
		found := false
		for _, res := range data.Resources {
			if res.ID == a.Resource && res.Project == p.ID && res.Kind == "local_directory" && res.Ref.Daemon == a.Daemon && res.Ref.Path == a.Path {
				found = true
				break
			}
		}
		if !found {
			w.WriteHeader(409)
			return
		}
		r.Method = http.MethodDelete
		path += "/resources/" + a.Resource
		raw = nil
	}
	r.URL.Path = "/dispatch/" + path
	r.URL.RawPath = ""
	r.URL.RawQuery = ""
	r.Body = io.NopCloser(bytes.NewReader(raw))
	r.GetBody = nil
	r.ContentLength = int64(len(raw))
	r.Header.Del("Content-Length")
	mc.ServeHTTP(w, r)
}

func projectIdle(mc http.Handler, r *http.Request, id string) int {
	var pending struct {
		Tasks []struct {
			Session string `json:"chat_session_id"`
		}
	}
	if code := lookup(mc, r, "chat/pending-tasks", "", &pending); code != 200 {
		return code
	}
	if pending.Tasks == nil {
		return 502
	}
	for _, t := range pending.Tasks {
		if !grantID.MatchString(t.Session) {
			return 502
		}
		var s chatRef
		if code := lookup(mc, r, "chat/sessions/"+t.Session, "", &s); code != 200 {
			return code
		}
		if s.ID != t.Session {
			return 502
		}
		if s.Project == id {
			return 412
		}
	}
	return 200
}
