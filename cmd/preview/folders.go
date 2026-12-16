package main

import (
	"bytes"
	"context"
	"encoding/hex"
	"encoding/json"
	"flag"
	"net/http"
	"net/http/httptest"
	"os/exec"
	"strings"
	"time"

	"github.com/nightgopher/easyfleet/deploy"
)

// Each target is explicitly paired with a Multica daemon by the operator.
type targets map[string]string

var folders = targets{}
var locations = map[string][]string{}

func init() {
	flag.Func("location", "daemon-id=folder beneath account home (repeatable, first is default)", func(s string) error {
		id, name, ok := strings.Cut(s, "=")
		if !ok || id == "" || !(folderRequest{Parts: []string{name}}).valid() {
			return flag.ErrHelp
		}
		locations[id] = append(locations[id], name)
		return nil
	})
	flag.Func("folders", "daemon-id=user@host for read-only browsing under ~/Projects (repeatable)", func(s string) error {
		id, host, _ := strings.Cut(s, "=")
		if id == "" || host == "" || strings.HasPrefix(host, "-") || strings.ContainsAny(host, " \n\t") {
			return flag.ErrHelp
		}
		folders[id] = host
		return nil
	})
}

// The peer receives a fixed reader and an operator-authorized root. All other input is JSON.
func shellQuote(value string) string {
	return "'" + strings.ReplaceAll(value, "'", "'\\''") + "'"
}
func directoryCommand(ctx context.Context, host, root string) *exec.Cmd {
	if host == "local" {
		return exec.CommandContext(ctx, "/usr/bin/python3", "-I", "-B", "-c", deploy.DirectoryReader, "--once", root)
	}
	script := "python3 -I -B -c " + shellQuote(deploy.DirectoryReader) + " --once " + shellQuote(root)
	return exec.CommandContext(ctx, "ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=6", "-o", "ClearAllForwardings=yes", "--", host, script)
}

type repoAction struct {
	Next   string `json:"next,omitempty"`
	Branch string `json:"branch,omitempty"`
	Head   string `json:"head,omitempty"`
	Op     string `json:"op,omitempty"`
	Repo   string `json:"repo,omitempty"`
	URL    string `json:"url,omitempty"`
}

func (f folderRequest) timeout() time.Duration {
	if f.Op == "fast-forward" || f.Op == "clone" || f.Op == "import" {
		return 40 * time.Second
	}
	return 12 * time.Second
}

type folderRequest struct {
	repoAction
	Inspect bool `json:"inspect"`
	Initial bool
	Daemon  string   `json:"daemon"`
	Parts   []string `json:"parts"`
}

func (f folderRequest) valid() bool {
	if f.Parts == nil || len(f.Parts) > 40 {
		return false
	}
	if f.Op != "" {
		if f.Head != "" || f.Op == "import" {
			h, e := hex.DecodeString(f.Head)
			if e != nil || (len(h) != 20 && len(h) != 32) {
				return false
			}
		}
		digest, err := hex.DecodeString(f.Repo)
		if f.Initial || f.Inspect || err != nil || len(digest) != 32 || len(f.Parts) == 0 {
			return false
		}
		switch f.Op {
		case "find":
			if len(f.Parts) != 1 || f.URL != "" {
				return false
			}
		case "fast-forward", "handoff":
			if f.Head == "" || f.URL != "" || len(f.Parts) < 2 {
				return false
			}
			if f.Op == "fast-forward" {
				h, e := hex.DecodeString(f.Next)
				if e != nil || len(h)*2 != len(f.Head) || f.Branch == "" || len(f.Branch) > 255 {
					return false
				}
			}
		case "origin":
			if f.URL != "" {
				return false
			}
		case "clone", "import":
			if len(f.Parts) < 2 || len(f.URL) > 2048 || !strings.HasPrefix(f.URL, "https://") {
				return false
			}
		default:
			return false
		}
	} else if f.Repo != "" || f.URL != "" {
		return false
	}
	for _, p := range f.Parts {
		if p == "" || len(p) > 1024 || strings.HasPrefix(p, ".") || strings.ContainsAny(p, "/\x00") {
			return false
		}
	}
	return true
}
func mayBrowse(mc http.Handler, r *http.Request, id string) bool {
	req := r.Clone(r.Context())
	req.Method = "GET"
	req.URL.Path = "/dispatch/runtimes"
	req.URL.RawQuery = "owner=me"
	req.URL.RawPath = ""
	req.Body = http.NoBody
	req.ContentLength = 0
	req.Header.Del("Content-Length")
	out := httptest.NewRecorder()
	mc.ServeHTTP(out, req)
	var list []struct {
		Daemon string `json:"daemon_id"`
		Status string `json:"status"`
	}
	if out.Code != 200 || json.Unmarshal(out.Body.Bytes(), &list) != nil {
		return false
	}
	for _, v := range list {
		if v.Daemon == id && v.Status == "online" {
			return true
		}
	}
	return false
}
func (f *folderRequest) resolve(roots []string) bool {
	if !f.valid() || len(roots) == 0 {
		return false
	}
	if f.Initial {
		f.Parts = []string{roots[0]}
	}
	if len(f.Parts) == 0 {
		return true
	}
	for _, name := range roots {
		if name == f.Parts[0] {
			return true
		}
	}
	return false
}
func browse(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	var f folderRequest
	if json.NewDecoder(r.Body).Decode(&f) != nil || !f.valid() {
		http.Error(w, "invalid selection", 400)
		return
	}
	host := folders[f.Daemon]
	if host == "" {
		http.Error(w, "not configured", 404)
		return
	}
	if !mayBrowse(mc, r, f.Daemon) {
		http.Error(w, "device unavailable", 403)
		return
	}
	roots := locations[f.Daemon]
	if len(roots) == 0 {
		roots = []string{"Projects"}
	}
	if !f.resolve(roots) {
		http.Error(w, "unknown location", 403)
		return
	}
	if len(f.Parts) == 0 {
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{"parts": []string{}, "root": "可访问的位置", "names": roots, "virtual": true})
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), f.timeout())
	defer cancel()
	cmd := directoryCommand(ctx, host, f.Parts[0])
	b, _ := json.Marshal(f)
	cmd.Stdin = bytes.NewReader(b)
	data, err := cmd.Output()
	if err != nil || !json.Valid(data) {
		http.Error(w, "directory unavailable", 502)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.Write(data)
}
