// Package project defines the small set of project changes available in EasyFleet.
package project

import (
	"encoding/json"
	"errors"
	"io"
	"regexp"
	"strings"
	"unicode/utf8"
)

type Action struct {
	Project  string `json:"project"`
	Action   string `json:"action"`
	Expected string `json:"expected"`
	Title    string `json:"title"`
	Resource string `json:"resource"`
	Daemon   string `json:"daemon"`
	Path     string `json:"path"`
}

var id = regexp.MustCompile(`^[a-zA-Z0-9-]{1,80}$`)

func ReadAction(body io.Reader) (Action, error) {
	var a Action
	invalid := errors.New("invalid project action")
	dec := json.NewDecoder(body)
	dec.DisallowUnknownFields()
	if dec.Decode(&a) != nil || dec.Decode(new(any)) != io.EOF || !id.MatchString(a.Project) || a.Expected == "" {
		return a, invalid
	}
	switch a.Action {
	case "archive", "restore":
	case "rename":
		a.Title = strings.TrimSpace(a.Title)
		if a.Title == "" || utf8.RuneCountInString(a.Title) > 100 || strings.ContainsAny(a.Title, "\x00\n\r") {
			return a, invalid
		}
	case "detach":
		if !id.MatchString(a.Resource) || a.Path == "" || a.Daemon == "" {
			return a, invalid
		}
	default:
		return a, invalid
	}
	return a, nil
}
