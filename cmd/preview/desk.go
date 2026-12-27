package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/nightgopher/easyfleet/deploy"
)

// The browser never receives provider credentials. No ambient gh/glab identity.
type deskBinding struct {
	Repo   string `json:"repo"`
	Folder string `json:"folder"`
}
type deskLink struct {
	Change   int    `json:"change,omitempty"`
	Accepted bool   `json:"accepted,omitempty"`
	Project  string `json:"project"`
	Parent   string `json:"parent,omitempty"`
	Point    int    `json:"point,omitempty"`
	Issue    int    `json:"issue,omitempty"`
	Repo     string `json:"repo,omitempty"`
}
type deskData struct {
	Bindings map[string]deskBinding `json:"bindings"`
	Links    map[string]deskLink    `json:"links"`
}
type deskRequest struct {
	Change         int
	Accepted       bool
	PreviousChange int
	Action         string
	Project        string
	Session        string
	Parent         string
	Point          int
	Issue          int
	Repo           string
	Folder         string
	Previous       deskBinding
	Page           int
}

var deskLock sync.Mutex
var repoPart = regexp.MustCompile(`^[a-zA-Z0-9_][a-zA-Z0-9._-]{0,119}$`)
var gitlabHost = regexp.MustCompile(`^[a-z0-9][a-z0-9.-]*[a-z0-9]$`)

func allowedGitLabHost(host string) bool {
	if !gitlabHost.MatchString(host) {
		return false
	}
	for _, entry := range strings.Split(os.Getenv("FLEET_GITLAB_HOST"), ",") {
		if strings.EqualFold(strings.TrimSpace(entry), host) && entry != "" {
			return true
		}
	}
	return false
}

func splitRepo(raw string) (string, string, bool) {
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "https" || u.User != nil || u.Host == "" || raw != "https://"+u.Host+u.Path || len(raw) > 400 {
		return "", "", false
	}
	parts := strings.Split(strings.TrimPrefix(u.Path, "/"), "/")
	if len(parts) < 2 || strings.HasSuffix(raw, ".git") {
		return "", "", false
	}
	for _, s := range parts {
		if !repoPart.MatchString(s) {
			return "", "", false
		}
	}
	switch u.Host {
	case "github.com":
		if len(parts) != 2 {
			return "", "", false
		}
	case "gitlab.com":
	default:
		if !allowedGitLabHost(u.Host) {
			return "", "", false
		}
	}
	return u.Host, strings.Join(parts, "/"), true
}

func (d *deskData) change(a deskRequest, uid string, chats []chatRef) int {
	if a.Action == "bind" {
		if !ruleID.MatchString(a.Project) || len(a.Folder) > 480 || strings.ContainsAny(a.Folder, "\\\r\n\x00") {
			return 400
		}
		if a.Repo != "" {
			if _, _, ok := splitRepo(a.Repo); !ok {
				return 400
			}
		}
		if a.Folder != "" {
			for _, p := range strings.Split(a.Folder, "/") {
				if p == "" || p == "." || p == ".." || strings.HasPrefix(p, ".") {
					return 400
				}
			}
		}
		if d.Bindings[a.Project] != a.Previous {
			return 409
		}
		d.Bindings[a.Project] = deskBinding{a.Repo, a.Folder}
		return 200
	}
	if a.Action != "link" && a.Action != "detach" && a.Action != "review" {
		return 400
	}
	if !ruleID.MatchString(a.Session) || a.Parent == a.Session {
		return 400
	}
	own := map[string]chatRef{}
	for _, c := range chats {
		if c.Project == a.Project && c.Creator == uid && c.Workspace != "" {
			own[c.ID] = c
		}
	}
	child, ok := own[a.Session]
	if !ok {
		return 403
	}
	if a.Action == "review" {
		l := d.Links[a.Session]
		if l.Project != a.Project || l.Issue <= 0 || l.Repo != a.Repo || a.Repo != d.Bindings[a.Project].Repo || a.Change < 1 || l.Change != a.PreviousChange || (a.Accepted && a.Change != l.Change) {
			return 409
		}
		l.Change, l.Accepted = a.Change, a.Accepted
		d.Links[a.Session] = l
		return 200
	}
	if a.Action == "detach" {
		delete(d.Links, a.Session)
		return 200
	}
	if _, ok := d.Links[a.Session]; ok {
		return 409
	}
	if a.Parent != "" {
		if !ruleID.MatchString(a.Parent) || own[a.Parent].Workspace != child.Workspace || a.Point < 1 || a.Issue != 0 {
			return 403
		}
		for p, depth := a.Parent, 0; p != ""; p, depth = d.Links[p].Parent, depth+1 {
			if p == a.Session || depth > 64 {
				return 409
			}
		}
		a.Repo = ""
	} else {
		if a.Issue <= 0 || a.Repo == "" || a.Repo != d.Bindings[a.Project].Repo {
			return 409
		}
		for _, l := range d.Links {
			if l.Project == a.Project && l.Repo == a.Repo && l.Issue == a.Issue {
				return 409
			}
		}
	}
	d.Links[a.Session] = deskLink{Project: a.Project, Parent: a.Parent, Point: a.Point, Issue: a.Issue, Repo: a.Repo}
	return 200
}

func deskFile(uid, host string, a deskRequest, chats []chatRef) (deskData, int) {
	deskLock.Lock()
	defer deskLock.Unlock()
	d := deskData{map[string]deskBinding{}, map[string]deskLink{}}
	dir, err := os.UserConfigDir()
	if err != nil {
		return d, 500
	}
	dir = filepath.Join(dir, "easyfleet", "desk")
	name := filepath.Join(dir, fmt.Sprintf("%x.json", sha256.Sum256([]byte(uid+"\n"+host))))
	if b, e := os.ReadFile(name); e == nil {
		if json.Unmarshal(b, &d) != nil || d.Links == nil || d.Bindings == nil {
			return d, 500
		}
	} else if !os.IsNotExist(e) {
		return d, 500
	}
	if a.Action == "read" || a.Action == "issues" || a.Action == "changes" || a.Action == "ci" {
		return d, 200
	}
	if code := d.change(a, uid, chats); code != 200 {
		return d, code
	}
	if os.MkdirAll(dir, 0700) != nil {
		return d, 500
	}
	f, e := os.CreateTemp(dir, "save-*")
	if e != nil {
		return d, 500
	}
	defer os.Remove(f.Name())
	e = json.NewEncoder(f).Encode(d)
	if f.Close() != nil || e != nil || os.Rename(f.Name(), name) != nil {
		return d, 500
	}
	return d, 200
}
func desk(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	w.Header().Set("Cache-Control", "no-store")
	var me struct{ ID string }
	var a deskRequest
	var chats []chatRef
	if r.Method == "GET" {
		a.Action = "read"
	} else {
		if !validProjectCSRF(r) {
			w.WriteHeader(403)
			return
		}
		if json.NewDecoder(http.MaxBytesReader(w, r.Body, 8192)).Decode(&a) != nil {
			w.WriteHeader(400)
			return
		}
	}
	if a.Project != "" {
		if !ruleID.MatchString(a.Project) {
			w.WriteHeader(400)
			return
		}
		uid, status := privateOwner(mc, r, a.Project)
		if status != 200 {
			w.WriteHeader(status)
			return
		}
		me.ID = uid
	} else {
		if status := lookup(mc, r, "me", "", &me); status != 200 {
			w.WriteHeader(status)
			return
		}
	}
	if me.ID == "" {
		w.WriteHeader(403)
		return
	}
	if a.Action == "helper" && a.Project != "" {
		jsonReply(w, map[string]string{"source": deploy.ProjectKnowledge})
		return
	}
	if a.Action == "link" || a.Action == "detach" || a.Action == "review" {
		if code := lookup(mc, r, "chat/sessions", "status=active", &chats); code != 200 {
			w.WriteHeader(code)
			return
		}
	}
	d, code := deskFile(me.ID, r.Host, a, chats)
	if code != 200 {
		w.WriteHeader(code)
		return
	}
	if a.Action == "issues" || a.Action == "changes" || a.Action == "ci" {
		if a.Project == "" || a.Repo == "" || d.Bindings[a.Project].Repo != a.Repo {
			w.WriteHeader(409)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 13*time.Second)
		defer cancel()
		v, code := repoRead(ctx, me.ID, a)
		if code != 200 {
			w.WriteHeader(code)
			return
		}
		jsonReply(w, v)
		return
	}
	jsonReply(w, d)
}

type forgeItem struct {
	Number    int                      `json:"number"`
	IID       int                      `json:"iid,omitempty"`
	Title     string                   `json:"title"`
	Pull      json.RawMessage          `json:"pull_request,omitempty"`
	Draft     bool                     `json:"draft,omitempty"`
	Head      struct{ SHA string }     `json:"head,omitempty"`
	Pipeline  *struct{ Status string } `json:"head_pipeline,omitempty"`
	Assignees []struct {
		Login    string
		Username string
	} `json:"assignees,omitempty"`
}

var commitID = regexp.MustCompile("^[a-f0-9]{40,64}$")
var forgeClient = &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func repoRead(ctx context.Context, uid string, a deskRequest) (any, int) {
	host, path, ok := splitRepo(a.Repo)
	if !ok || a.Page < 0 || a.Page > 10000 {
		return nil, 400
	}
	github := host == "github.com"
	base := "https://" + host + "/api/v4/projects/" + url.PathEscape(path)
	if github {
		base = "https://api.github.com/repos/" + path
	}
	get := func(s string, d any) int {
		req, e := http.NewRequestWithContext(ctx, "GET", base+s, nil)
		if e != nil {
			return 400
		}
		req.Header.Set("Accept", "application/json")
		if uid == os.Getenv("FLEET_FORGE_OWNER") && a.Repo == os.Getenv("FLEET_FORGE_REPO") && os.Getenv("FLEET_FORGE_TOKEN") != "" {
			req.Header.Set("Authorization", "Bearer "+os.Getenv("FLEET_FORGE_TOKEN"))
		}
		res, e := forgeClient.Do(req)
		if e != nil {
			return 502
		}
		defer res.Body.Close()
		if res.StatusCode != 200 {
			if res.StatusCode == 429 || res.Header.Get("X-RateLimit-Remaining") == "0" {
				return 429
			}
			if res.StatusCode == 404 || res.StatusCode == 403 || res.StatusCode == 401 {
				return 404
			}
			return 502
		}
		if json.NewDecoder(io.LimitReader(res.Body, 8<<20)).Decode(d) != nil {
			return 502
		}
		return 200
	}
	kind, state := "issues", "opened"
	if github {
		state = "open"
	}
	if a.Action == "changes" || a.Action == "ci" {
		kind = "merge_requests"
		if github {
			kind = "pulls"
		}
	}
	if a.Action == "ci" {
		if a.Issue <= 0 {
			return nil, 400
		}
		var pr forgeItem
		if code := get(fmt.Sprintf("/%s/%d", kind, a.Issue), &pr); code != 200 {
			return nil, code
		}
		status := "暂无流水线"
		if github && commitID.MatchString(pr.Head.SHA) {
			var checks struct {
				Runs  []struct{ Status, Conclusion string } `json:"check_runs"`
				Total int                                   `json:"total_count"`
			}
			if code := get("/commits/"+pr.Head.SHA+"/check-runs?per_page=100", &checks); code != 200 {
				return nil, code
			}
			if len(checks.Runs) > 0 {
				status = "检查通过"
			}
			if checks.Total > len(checks.Runs) {
				status = "检查未全部加载"
			}
			for _, v := range checks.Runs {
				if v.Status != "completed" {
					status = "检查中"
					continue
				}
				if v.Conclusion != "success" && v.Conclusion != "skipped" && v.Conclusion != "neutral" {
					status = "需检查 · " + v.Conclusion
					break
				}
			}
		} else if pr.Pipeline != nil {
			status = pr.Pipeline.Status
		}
		return map[string]string{"status": status}, 200
	}
	var rows []forgeItem
	if code := get(fmt.Sprintf("/%s?state=%s&per_page=50&page=%d&sort=updated&direction=desc", kind, state, a.Page+1), &rows); code != 200 {
		return nil, code
	}
	items := []map[string]any{}
	for _, it := range rows {
		if github && a.Action == "issues" && len(it.Pull) > 0 {
			continue
		}
		if !github {
			it.Number = it.IID
		}
		if it.Number < 1 {
			continue
		}
		owners := []string{}
		for _, o := range it.Assignees {
			owners = append(owners, o.Login+o.Username)
		}
		items = append(items, map[string]any{"number": it.Number, "title": it.Title, "draft": it.Draft, "owners": owners})
	}
	return map[string]any{"items": items, "more": len(rows) == 50}, 200
}
