package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"net/http"
	"net/http/httptest"
	"os/exec"
	"strings"
	"time"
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

// Fixed command. Paths enter as JSON on stdin, never as shell arguments.
// Walk relative to open descriptors so a symlink cannot escape the workspace.
const folderScript = `python3 -c '
import json,os,sys
req=json.load(sys.stdin)
home=os.path.expanduser("~")
parts=req["parts"]
flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
fd=os.open(home,flags)
for name in parts:
    if not name or name.startswith(".") or "/" in name: sys.exit(2)
    child=os.open(name,flags,dir_fd=fd)
    os.close(fd)
    fd=child
with os.scandir(fd) as items:
    names=sorted((e.name for e in items if not e.name.startswith(".") and e.is_dir(follow_symlinks=False)),key=str.casefold)
print(json.dumps(dict(path=os.path.join(home,*parts),names=names,parts=parts,root="可访问的位置")))
'`

type folderRequest struct {
	Initial bool
	Daemon  string   `json:"daemon"`
	Parts   []string `json:"parts"`
}

func (f folderRequest) valid() bool {
	if f.Parts == nil || len(f.Parts) > 40 {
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
	ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=6", "-o", "ClearAllForwardings=yes", "--", host, folderScript)
	b, _ := json.Marshal(map[string]any{"parts": f.Parts})
	cmd.Stdin = bytes.NewReader(b)
	data, err := cmd.Output()
	if err != nil || !json.Valid(data) {
		http.Error(w, "directory unavailable", 502)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.Write(data)
}
