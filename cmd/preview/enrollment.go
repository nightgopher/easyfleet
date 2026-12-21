package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/nightgopher/easyfleet/internal/telemetry"
)

type enrollment struct {
	ID     string `json:"id"`
	Kind   string `json:"kind"`
	Name   string `json:"name"`
	IP     string `json:"ip,omitempty"`
	State  string `json:"state"`
	Until  int64  `json:"until,omitempty"`
	Peer   string `json:"peer,omitempty"`
	Digest string `json:"digest,omitempty"`
}
type entryInput struct {
	Action string `json:"action"`
	Kind   string `json:"kind"`
	Name   string `json:"name"`
	Token  string `json:"token"`
	ID     string `json:"id"`
}

var entryMu sync.Mutex
var entryNet = netip.MustParsePrefix("100.64.0.0/10")
var entryToken = regexp.MustCompile("^[0-9a-f]{48}$")

func entryKey(size int) string {
	buf := make([]byte, size)
	if _, err := rand.Read(buf); err != nil {
		panic(err)
	}
	return hex.EncodeToString(buf)
}
func entryHash(s string) string { h := sha256.Sum256([]byte(s)); return hex.EncodeToString(h[:]) }
func saveEntries(path string, list []enrollment) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".enroll-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	err = json.NewEncoder(f).Encode(list)
	if err == nil {
		err = f.Sync()
	}
	if e := f.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}
func decodeEntry(w http.ResponseWriter, r *http.Request, in *entryInput) bool {
	d := json.NewDecoder(http.MaxBytesReader(w, r.Body, 2048))
	d.DisallowUnknownFields()
	return d.Decode(in) == nil && d.Decode(new(any)) == io.EOF
}
func entryCSRF(r *http.Request) bool {
	c, e := r.Cookie("multica_csrf_session")
	if e != nil || c.Value == "" {
		c, e = r.Cookie("multica_csrf")
	}
	return e == nil && c.Value != "" && c.Value == r.Header.Get("X-CSRF-Token")
}

// Bind new grants to the node as well as the address. Do not trust a client-provided name.
var currentPeer = func(ip string) string {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	data, e := exec.CommandContext(ctx, "/usr/bin/tailscale", "whois", "--json", ip).Output()
	var result struct {
		Node struct {
			StableID string
			Tags     []string
		}
	}
	if e != nil || json.Unmarshal(data, &result) != nil || len(result.Node.Tags) > 0 {
		return ""
	}
	return result.Node.StableID
}

// Only the internal nginx location supplies the peer address, never the form.
func serveEntry(w http.ResponseWriter, r *http.Request, action string) {
	path := os.Getenv("FLEET_ENROLLMENTS")
	if path == "" {
		w.WriteHeader(503)
		return
	}
	ip := r.Header.Get("X-Fleet-Peer")
	var in entryInput
	if action != "admin" {
		addr, e := netip.ParseAddr(ip)
		if e != nil || !entryNet.Contains(addr) {
			w.WriteHeader(403)
			return
		}
	}
	if action == "admin" || action == "join" {
		if r.Method != "POST" || !decodeEntry(w, r, &in) {
			w.WriteHeader(400)
			return
		}
		if action == "join" && (r.Header.Get("Origin") != *uiOrigin || r.Header.Get("X-Fleet") != "1" || (in.Action != "redeem" && in.Action != "request")) {
			w.WriteHeader(403)
			return
		}
		if action == "admin" && (!entryCSRF(r) || r.Header.Get("Origin") != *apiOrigin) {
			w.WriteHeader(403)
			return
		}
	}
	if action == "status" && r.Header.Get("X-Fleet-Legacy") == "1" {
		jsonReply(w, map[string]string{"state": "legacy", "ip": ip})
		return
	}
	if action == "join" && r.Header.Get("X-Fleet-Legacy") == "1" {
		w.WriteHeader(409)
		return
	}
	peer := ""
	if action != "admin" {
		peer = currentPeer(ip)
		if peer == "" {
			w.WriteHeader(403)
			return
		}
	}
	entryMu.Lock()
	defer entryMu.Unlock()
	var list []enrollment
	data, e := os.ReadFile(path)
	if (e != nil && !errors.Is(e, os.ErrNotExist)) || (e == nil && json.Unmarshal(data, &list) != nil) {
		w.WriteHeader(503)
		return
	}
	now := time.Now().Unix()
	current := list[:0]
	for _, item := range list {
		if item.Until == 0 || item.Until > now {
			current = append(current, item)
		}
	}
	list = current
	find := func(state string) int {
		for i, item := range list {
			if item.IP == ip && item.Peer == peer && item.State == state {
				return i
			}
		}
		return -1
	}
	active := find("active")
	if action == "metrics" {
		if active < 0 || (list[active].Kind != "mac" && list[active].Kind != "team") || r.Method != "POST" || r.Header.Get("Origin") != "" || r.Header.Get("Content-Type") != "application/json" {
			w.WriteHeader(403)
			return
		}
		telemetry.ReceiveEnrolled(w, r, peer)
		return
	}
	if action == "check" {
		if active >= 0 {
			v := list[active]
			meta, _ := json.Marshal(map[string]string{"Grant": v.ID, "Name": v.Name, "Kind": v.Kind, "IP": ip})
			w.Header().Set("X-Fleet-Enrollment", base64.RawURLEncoding.EncodeToString(meta))
			w.WriteHeader(204)
		} else {
			w.WriteHeader(403)
		}
		return
	}
	if action == "status" {
		state, kind := "new", ""
		if active >= 0 {
			state = "active"
			kind = list[active].Kind
		} else if find("pending") >= 0 {
			state = "pending"
		}
		jsonReply(w, map[string]string{"state": state, "ip": ip, "kind": kind})
		return
	}
	if action == "join" && active >= 0 {
		w.WriteHeader(409)
		return
	}
	out := map[string]any{}
	switch in.Action {
	case "list":
	case "request", "invite":
		if (in.Action == "request") != (action == "join") {
			w.WriteHeader(403)
			return
		}
		in.Name = strings.TrimSpace(in.Name)
		if len(list) >= 512 {
			w.WriteHeader(429)
			return
		}
		if len(in.Name) > 120 || in.Name == "" || strings.ContainsAny(in.Name, "\r\n\x00") ||
			(in.Kind != "mac" && in.Kind != "team" && in.Kind != "phone" && in.Kind != "linux" && in.Kind != "windows") {
			w.WriteHeader(400)
			return
		}
		v := enrollment{ID: entryKey(16), Kind: in.Kind, Name: in.Name, Until: now + 900}
		if action == "join" {
			if find("pending") >= 0 {
				w.WriteHeader(409)
				return
			}
			v.IP = ip
			v.Peer = peer
			v.State = "pending"
		} else {
			token := entryKey(24)
			v.Digest = entryHash(token)
			v.State = "invite"
			out["token"] = token
		}
		list = append(list, v)
	case "redeem":
		if action != "join" || !entryToken.MatchString(in.Token) {
			w.WriteHeader(400)
			return
		}
		found := false
		for i, v := range list {
			if v.State == "invite" && v.Digest == entryHash(in.Token) {
				v.State = "active"
				v.Digest = ""
				v.IP = ip
				v.Peer = peer
				v.Until = 0
				list[i] = v
				found = true
				out["kind"] = v.Kind
				break
			}
		}
		if !found {
			w.WriteHeader(410)
			return
		}
		if i := find("pending"); i >= 0 {
			list = append(list[:i], list[i+1:]...)
		}
	case "approve", "revoke":
		found := false
		for i, v := range list {
			if v.ID != in.ID {
				continue
			}
			if in.Action == "approve" {
				if v.State != "pending" {
					w.WriteHeader(409)
					return
				}
				v.State = "active"
				v.Until = 0
				list[i] = v
			} else {
				list = append(list[:i], list[i+1:]...)
			}
			found = true
			break
		}
		if !found {
			w.WriteHeader(404)
			return
		}
	default:
		w.WriteHeader(400)
		return
	}
	if in.Action != "list" && saveEntries(path, list) != nil {
		w.WriteHeader(503)
		return
	}
	if action == "admin" {
		for i := range list {
			list[i].Digest = ""
			list[i].Peer = ""
		}
		if list == nil {
			list = []enrollment{}
		}
		out["entries"] = list
	}
	jsonReply(w, out)
}

var metricPath = regexp.MustCompile(`^/monitor/(status|jobs|quota|history/[a-zA-Z0-9_.-]+)$`)

func ownerMetrics(w http.ResponseWriter, r *http.Request, mc http.Handler, sub string) {
	if !metricPath.MatchString(sub) || r.URL.RawQuery != "" || r.Method != "GET" {
		w.WriteHeader(404)
		return
	}
	if requireOwner(w, r, mc) == "" {
		return
	}
	sock := os.Getenv("FLEET_MONITOR_SOCKET")
	if sock == "" {
		w.WriteHeader(503)
		return
	}
	transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", sock)
	}, DisableKeepAlives: true}
	ctx, cancel := context.WithTimeout(r.Context(), 9*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, "GET", "http://100.64.0.1:4810/api/"+strings.TrimPrefix(sub, "/monitor/"), nil)
	if err != nil {
		w.WriteHeader(400)
		return
	}
	res, err := transport.RoundTrip(req)
	if err != nil {
		w.WriteHeader(502)
		return
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		w.WriteHeader(502)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	io.Copy(w, res.Body)
}
