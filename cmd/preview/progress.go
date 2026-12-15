package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"strconv"
)

// Multica checks the caller's access. Only pass visible reply fragments
// and tool names across the bridge, never inputs, outputs or reasoning.
func filterProgress(r *http.Response) error {
	type event struct {
		Seq     int64  `json:"seq"`
		Type    string `json:"type"`
		Tool    string `json:"tool,omitempty"`
		Content string `json:"content,omitempty"`
		Hidden  bool   `json:"details_hidden,omitempty"`
	}
	defer r.Body.Close()
	var events []event
	if err := json.NewDecoder(io.LimitReader(r.Body, 32<<20)).Decode(&events); err != nil {
		return err
	}
	out := make([]event, 0, len(events))
	var last int64 = -1
	for _, e := range events {
		if e.Seq > last {
			last = e.Seq
		}
		if e.Hidden {
			continue
		}
		switch e.Type {
		case "text":
			e.Tool = ""
		case "tool_use", "tool_result":
			e.Content = ""
		default:
			continue
		}
		out = append(out, e)
	}
	b, err := json.Marshal(map[string]any{"events": out, "last": last})
	if err != nil {
		return err
	}
	r.Body = io.NopCloser(bytes.NewReader(b))
	r.ContentLength = int64(len(b))
	r.Header.Set("Content-Length", strconv.Itoa(len(b)))
	r.Header.Del("ETag")
	return nil
}
