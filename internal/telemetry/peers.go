package telemetry

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"time"
)

var peerID = regexp.MustCompile("^[a-zA-Z0-9_-]{1,64}$")

func peerFile(id string) string {
	dir := os.Getenv("FLEET_PEER_SAMPLES")
	if dir == "" || !peerID.MatchString(id) {
		return ""
	}
	return filepath.Join(dir, id+".json")
}

// WhoIs binds the connection to a stable node ID, even after an IP is recycled.
// Never use a forwarded address or an ID supplied in a report.
var local = &http.Client{Timeout: 3 * time.Second, Transport: &http.Transport{
	DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", "/var/run/tailscale/tailscaled.sock")
	}}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func identify(ctx context.Context, addr string) string {
	req, err := http.NewRequestWithContext(ctx, "GET", "http://local-tailscaled.sock/localapi/v0/whois?addr="+url.QueryEscape(addr), nil)
	if err != nil {
		return ""
	}
	res, err := local.Do(req)
	if err != nil {
		return ""
	}
	defer res.Body.Close()
	var w struct {
		Node struct {
			StableID string
			Tags     []string
		}
	}
	if res.StatusCode != 200 || json.NewDecoder(res.Body).Decode(&w) != nil || !slices.Contains(w.Node.Tags, "tag:easyfleet-monitor") {
		return ""
	}
	return w.Node.StableID
}
func peerHandler(who func(context.Context, string) string) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /metrics", func(w http.ResponseWriter, r *http.Request) {
		addr, err := netip.ParseAddrPort(r.RemoteAddr)
		if err != nil || !netip.MustParsePrefix("100.64.0.0/10").Contains(addr.Addr()) || r.Header.Get("Origin") != "" || r.Header.Get("Content-Type") != "application/json" {
			w.WriteHeader(403)
			return
		}
		id := who(r.Context(), r.RemoteAddr)
		path := peerFile(id)
		if path == "" || id == os.Getenv("FLEET_SAMPLE_ID") {
			w.WriteHeader(403)
			return
		}
		receive(w, r, path)
	})
	return mux
}
func StartPeers() error {
	dir := os.Getenv("FLEET_PEER_SAMPLES")
	if dir == "" {
		return nil
	}
	if !filepath.IsAbs(dir) {
		return fmt.Errorf("absolute FLEET_PEER_SAMPLES required")
	}
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	srv := &http.Server{Addr: "100.64.0.1:14701", Handler: peerHandler(identify), ReadTimeout: 6 * time.Second, WriteTimeout: 8 * time.Second, IdleTimeout: 10 * time.Second, MaxHeaderBytes: 4096}
	go func() {
		// Tailscale can start later than the dashboard after a reboot.
		for {
			log.Printf("metrics listener: %v", srv.ListenAndServe())
			time.Sleep(15 * time.Second)
		}
	}()
	return nil
}

// Access is an administrative receipt, never an authorization decision.
type Access struct {
	ID       string   `json:"id"`
	IP       string   `json:"ip,omitempty"`
	Sources  []string `json:"sources"`
	Services []string `json:"services"`
	Unknown  bool     `json:"unknown,omitempty"`
}

var managedID = regexp.MustCompile("^[1-9][0-9]{0,15}$")

func PeerAccess(id string) *Access {
	path := peerFile(id)
	if path == "" || !managedID.MatchString(id) {
		return nil
	}
	if _, err := os.Stat(path); err != nil {
		return nil
	}
	data, err := os.ReadFile(filepath.Join(filepath.Dir(path), id+".access"))
	if os.IsNotExist(err) {
		return &Access{ID: id, Sources: []string{}, Services: []string{}}
	}
	invalid := &Access{ID: id, Unknown: true}
	var a Access
	if err != nil || json.Unmarshal(data, &a) != nil || a.ID != id || a.Sources == nil || a.Services == nil {
		return invalid
	}
	ip, err := netip.ParseAddr(a.IP)
	if err != nil || !netip.MustParsePrefix("100.64.0.0/10").Contains(ip) || a.IP == "100.64.0.1" {
		return invalid
	}
	for i, s := range a.Sources {
		if !managedID.MatchString(s) || s == id || slices.Contains(a.Sources[:i], s) {
			return invalid
		}
	}
	for i, s := range a.Services {
		if (s != "magpie" && s != "multica") || slices.Contains(a.Services[:i], s) {
			return invalid
		}
	}
	return &a
}
