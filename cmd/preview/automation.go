package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"
)

const automationID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

var rulePath = regexp.MustCompile("^/autopilots/(" + automationID + ")(/runs)?$")
var ruleID = regexp.MustCompile("^" + automationID + "$")

// Keep webhook credentials, collaborator details and delivery payloads on
// the Multica side of the frame, including for the creator of a rule.
type automationDetail struct {
	Rule struct {
		ID          string `json:"id"`
		Title       string `json:"title"`
		Description string `json:"description"`
		Project     string `json:"project_id"`
		Assignee    string `json:"assignee_id"`
		Kind        string `json:"assignee_type"`
		Mode        string `json:"execution_mode"`
		Status      string `json:"status"`
		Pause       string `json:"pause_reason"`
		Updated     string `json:"updated_at"`
		Write       bool   `json:"can_write"`
	} `json:"autopilot"`
	Triggers []struct {
		ID      string `json:"id"`
		Kind    string `json:"kind"`
		Enabled bool   `json:"enabled"`
		Cron    string `json:"cron_expression"`
		Zone    string `json:"timezone"`
		Next    string `json:"next_run_at"`
		Updated string `json:"updated_at"`
	} `json:"triggers"`
}

func automationRead(w http.ResponseWriter, r *http.Request, mc http.Handler, sub string) {
	match := rulePath.FindStringSubmatch(sub)
	if sub == "/autopilots" && r.URL.RawQuery == "" {
		mc.ServeHTTP(w, r)
		return
	}
	if match == nil {
		w.WriteHeader(404)
		return
	}
	if match[2] != "" {
		offset, err := strconv.Atoi(r.URL.Query().Get("offset"))
		if r.URL.RawQuery != "" && (err != nil || offset < 0 || offset > 1000000) {
			w.WriteHeader(400)
			return
		}
		r.URL.RawQuery = "limit=20&offset=" + strconv.Itoa(offset)
		mc.ServeHTTP(w, r)
		return
	}
	var data automationDetail
	if code := lookup(mc, r, "autopilots/"+match[1], "", &data); code != 200 {
		w.WriteHeader(code)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(data)
}

type automationChange struct {
	Action         string `json:"action"`
	ID             string `json:"id"`
	Expected       string `json:"expected"`
	Title          string `json:"title"`
	Description    string `json:"description"`
	Agent          string `json:"agent"`
	Project        string `json:"project"`
	Mode           string `json:"mode"`
	Trigger        string `json:"trigger"`
	TriggerVersion string `json:"trigger_version"`
	Cron           string `json:"cron"`
	Zone           string `json:"zone"`
}

// Never forward a caller-selected method, URL, request body or workspace.
// Multica also checks actor access on each mutation.
func automationAction(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	if !validProjectCSRF(r) {
		w.WriteHeader(403)
		return
	}
	var c automationChange
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 96<<10))
	dec.DisallowUnknownFields()
	if dec.Decode(&c) != nil || dec.Decode(&struct{}{}) != io.EOF {
		w.WriteHeader(400)
		return
	}
	if c.Action == "preview" || c.Action == "schedule" {
		if len(strings.Fields(c.Cron)) != 5 || len(c.Cron) > 160 || c.Zone == "" || len(c.Zone) > 80 {
			w.WriteHeader(400)
			return
		}
		if c.Action == "preview" {
			r.Method = "GET"
			r.URL.Path = "/dispatch/autopilots/cron-preview"
			r.URL.RawPath = ""
			r.URL.RawQuery = url.Values{"expr": {c.Cron}, "tz": {c.Zone}}.Encode()
			r.Body = http.NoBody
			r.ContentLength = 0
			mc.ServeHTTP(w, r)
			return
		}
	}
	method, path := "POST", "/dispatch/autopilots"
	body := map[string]string{}
	var current automationDetail
	if c.Action != "create" {
		if !ruleID.MatchString(c.ID) || c.Expected == "" {
			w.WriteHeader(400)
			return
		}
		if code := lookup(mc, r, "autopilots/"+c.ID, "", &current); code != 200 {
			w.WriteHeader(code)
			return
		}
		if !current.Rule.Write {
			w.WriteHeader(403)
			return
		}
		if current.Rule.ID != c.ID || current.Rule.Updated != c.Expected || current.Rule.Status == "archived" {
			w.WriteHeader(409)
			return
		}
		path += "/" + c.ID
	}
	switch c.Action {
	case "create", "edit":
		if strings.TrimSpace(c.Title) == "" || strings.TrimSpace(c.Description) == "" {
			w.WriteHeader(400)
			return
		}
		body["title"] = c.Title
		body["description"] = c.Description
		if c.Action == "create" {
			if !ruleID.MatchString(c.Agent) || (c.Mode != "run_only" && c.Mode != "create_issue") || c.Project != "" && !ruleID.MatchString(c.Project) {
				w.WriteHeader(400)
				return
			}
			body["assignee_id"] = c.Agent
			body["execution_mode"] = c.Mode
			if c.Project != "" {
				body["project_id"] = c.Project
			}
		} else {
			method = "PATCH"
		}
	case "pause", "resume":
		method = "PATCH"
		body["status"] = "paused"
		if c.Action == "resume" {
			body["status"] = "active"
		}
	case "delete":
		method = "DELETE"
	case "run":
		if current.Rule.Status != "active" {
			w.WriteHeader(409)
			return
		}
		path += "/trigger"
	case "schedule":
		path += "/triggers"
		body["cron_expression"] = c.Cron
		body["timezone"] = c.Zone
		if c.Trigger == "" {
			for _, t := range current.Triggers {
				if t.Kind == "schedule" {
					w.WriteHeader(409)
					return
				}
			}
			body["kind"] = "schedule"
		} else {
			found := false
			for _, t := range current.Triggers {
				if t.Kind == "schedule" && t.ID == c.Trigger && t.Updated == c.TriggerVersion {
					found = true
				}
			}
			if !found || !ruleID.MatchString(c.Trigger) {
				w.WriteHeader(409)
				return
			}
			method = "PATCH"
			path += "/" + c.Trigger
		}
	default:
		w.WriteHeader(400)
		return
	}
	raw, _ := json.Marshal(body)
	r.Method = method
	r.URL.Path = path
	r.URL.RawPath = ""
	r.URL.RawQuery = ""
	r.Body = io.NopCloser(bytes.NewReader(raw))
	r.ContentLength = int64(len(raw))
	mc.ServeHTTP(w, r)
}
