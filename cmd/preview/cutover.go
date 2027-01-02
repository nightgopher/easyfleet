package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"strings"
)

// Keep historical reads, in-flight results and cancellations available. Never
// forward a rejected submission to the other scheduler (even after a timeout).
func stopLegacyDispatch(w http.ResponseWriter, r *http.Request, mc http.Handler, sub string) bool {
	disabled := strings.TrimSpace(os.Getenv("FLEET_NATIVE_PROJECTS"))
	if disabled == "" {
		return false
	}
	var project string
	switch {
	case sub == "/chat/sessions":
		raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 128<<10))
		var ref chatRef
		if err != nil || json.Unmarshal(raw, &ref) != nil {
			http.Error(w, "invalid session", 400)
			return true
		}
		r.Body = io.NopCloser(bytes.NewReader(raw))
		project = ref.Project
	case chatPost.MatchString(sub):
		id := strings.TrimSuffix(strings.TrimPrefix(sub, "/chat/sessions/"), "/messages")
		var ref chatRef
		if code := lookup(mc, r, "chat/sessions/"+id, "", &ref); code != 200 || ref.ID != id {
			http.Error(w, "cannot confirm session project", 409)
			return true
		}
		project = ref.Project
	default:
		return false
	}
	if project == "" {
		return false
	}
	for _, id := range strings.Split(disabled, ",") {
		if strings.TrimSpace(id) == project {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(http.StatusConflict)
			json.NewEncoder(w).Encode(map[string]string{"error": "此项目已转到 EasyFleet 独立调度。请在独立工作台提交新任务，旧记录仍可查看。"})
			return true
		}
	}
	return false
}
