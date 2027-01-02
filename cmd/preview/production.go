package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"flag"
	"log"
	"net"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/nightgopher/easyfleet/internal/telemetry"
)

var socket = flag.String("socket", "", "serve the HTTPS gateway on this private Unix socket")
var uiOrigin = flag.String("ui-origin", "", "EasyFleet HTTPS origin")
var apiOrigin = flag.String("api-origin", "", "Multica HTTPS origin")
var directoryDaemon = flag.String("directory-daemon", "", "one daemon bound to the gateway's single-device directory endpoint")

type checkout struct {
	Handoff bool            `json:"handoff,omitempty"`
	Review  json.RawMessage `json:"review,omitempty"`
	Kind    string          `json:"kind"`
	Repo    string          `json:"repo,omitempty"`
	Head    string          `json:"head,omitempty"`
	Branch  string          `json:"branch,omitempty"`
	Dirty   *bool           `json:"dirty,omitempty"`
}
type repoResult struct {
	Staged  bool       `json:"staged,omitempty"`
	Status  string     `json:"status,omitempty"`
	Matches [][]string `json:"matches,omitempty"`
	URL     string     `json:"url,omitempty"`
}
type listing struct {
	GrantStatus string          `json:"grantStatus,omitempty"`
	Product     json.RawMessage `json:"product,omitempty"`
	repoResult
	Git     *checkout `json:"git,omitempty"`
	Path    string    `json:"path"`
	Parts   []string  `json:"parts"`
	Names   []string  `json:"names"`
	Root    string    `json:"root"`
	Virtual bool      `json:"virtual"`
}
type directoryJob struct {
	Grant   *grantJob       `json:"grant,omitempty"`
	Product *productRequest `json:"product,omitempty"`
	repoAction
	Inspect bool     `json:"inspect,omitempty"`
	ID      string   `json:"id"`
	Parts   []string `json:"parts"`
	result  chan *listing
	ctx     context.Context
}
type broker struct {
	jobs    chan *directoryJob
	waiting sync.Map
}

func newBroker() *broker { return &broker{jobs: make(chan *directoryJob)} }
func jsonReply(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(v)
}
func folderTarget(id string) string {
	if id == "" {
		return ""
	}
	if id == *directoryDaemon {
		return "fleet-directory-peer"
	}
	for _, pair := range strings.Split(os.Getenv("FLEET_FOLDER_PEERS"), ",") {
		host, daemon, ok := strings.Cut(pair, "=")
		if ok && daemon == id && (host == "local" || strings.HasPrefix(host, "fleet-folders-")) {
			return host
		}
	}
	return ""
}

type directoryPool map[string]*broker

func newPool() directoryPool {
	pool := directoryPool{}
	for id := range locations {
		if host := folderTarget(id); host != "" && host != "local" {
			pool[host] = newBroker()
		}
	}
	return pool
}
func (pool directoryPool) directories(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	var f folderRequest
	if json.NewDecoder(r.Body).Decode(&f) != nil || !f.valid() {
		http.Error(w, "invalid selection", 400)
		return
	}
	host := folderTarget(f.Daemon)
	b := pool[host]
	if b == nil && host != "local" {
		http.NotFound(w, r)
		return
	}
	if !mayBrowse(mc, r, f.Daemon) {
		http.Error(w, "unavailable", 403)
		return
	}
	roots := locations[f.Daemon]
	if !f.resolve(roots) {
		http.Error(w, "unknown location", 403)
		return
	}
	if len(f.Parts) == 0 {
		jsonReply(w, listing{Parts: []string{}, Names: roots, Root: "可访问的位置", Virtual: true})
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), f.timeout())
	defer cancel()
	if host == "local" {
		cmd := directoryCommand(ctx, host, f.Parts[0])
		body, _ := json.Marshal(f)
		cmd.Stdin = bytes.NewReader(body)
		raw, err := cmd.Output()
		if err != nil || !json.Valid(raw) {
			http.Error(w, "directory unavailable", 502)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write(raw)
		return
	}
	b.dispatchJob(w, &directoryJob{repoAction: f.repoAction, Parts: f.Parts, Inspect: f.Inspect, ctx: ctx})
}

func (b *broker) dispatchJob(w http.ResponseWriter, job *directoryJob) {
	ctx := job.ctx
	var id [16]byte
	if _, err := rand.Read(id[:]); err != nil {
		w.WriteHeader(503)
		return
	}
	job.ID = hex.EncodeToString(id[:])
	job.result = make(chan *listing, 1)
	b.waiting.Store(job.ID, job)
	defer b.waiting.Delete(job.ID)
	select {
	case b.jobs <- job:
	case <-ctx.Done():
		http.Error(w, "offline", 504)
		return
	}
	select {
	case data := <-job.result:
		if data == nil {
			http.Error(w, "unavailable", 502)
			return
		}
		jsonReply(w, data)
	case <-ctx.Done():
		http.Error(w, "offline", 504)
	}
}

// The gateway routes these two operations only from the configured peer.
func (b *broker) worker(w http.ResponseWriter, r *http.Request) {
	switch r.URL.Path {
	case "/_directories/metrics":
		telemetry.Receive(w, r)
	case "/_directories/next":
		select {
		case j := <-b.jobs:
			if j.ctx.Err() != nil {
				w.WriteHeader(204)
				return
			}
			jsonReply(w, j)
		case <-r.Context().Done():
			return
		case <-time.After(28 * time.Second):
			w.WriteHeader(204)
		}
	case "/_directories/result":
		var v struct {
			Product     json.RawMessage
			GrantStatus string
			repoResult
			ID    string
			Path  string
			Names []string
			Git   *checkout
		}
		if json.NewDecoder(r.Body).Decode(&v) != nil {
			http.Error(w, "bad response", 400)
			return
		}
		value, ok := b.waiting.LoadAndDelete(v.ID)
		if ok {
			j := value.(*directoryJob)
			var data *listing
			if j.Grant != nil {
				data = &listing{GrantStatus: v.GrantStatus}
			} else if j.Product != nil {
				if len(v.Product) > 0 && len(v.Product) <= 65536 {
					data = &listing{Product: v.Product}
				}
			} else if v.Names != nil && strings.HasPrefix(v.Path, "/") && strings.HasSuffix(v.Path, "/"+strings.Join(j.Parts, "/")) {
				data = &listing{Path: v.Path, Names: v.Names, Parts: j.Parts, Root: "可访问的位置"}
				if j.Op != "" {
					data.repoResult = v.repoResult
					for _, match := range v.Matches {
						if len(match) == 0 || match[0] != j.Parts[0] || !(folderRequest{Parts: match}).valid() {
							data = nil
							break
						}
					}
				}
				if j.Inspect || j.Op == "handoff" || j.Op == "fast-forward" || j.Op == "clone" || j.Op == "import" {
					data.Git = v.Git
				}
				for _, n := range v.Names {
					if !(folderRequest{Parts: []string{n}}).valid() {
						data = nil
						break
					}
				}
			}
			j.result <- data
		}
		w.WriteHeader(204)
	default:
		http.NotFound(w, r)
	}
}
func production(mc http.Handler) http.Handler {
	native := newNativeBridge(mc)
	catalog := native.catalog()
	files := webFiles()
	pool := newPool()
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Referrer-Policy", "no-referrer")
		if r.Host != "fleet-integration" || (!strings.HasSuffix(r.URL.Path, "/upload") && r.URL.Path != "/_fleet/dispatch/voice") {
			r.Body = http.MaxBytesReader(w, r.Body, 2<<20)
		}
		p := r.URL.Path
		switch r.Host {
		case "fleet-enroll":
			if r.URL.RawQuery == "" {
				switch p {
				case "/_entry/metrics":
					serveEntry(w, r, "metrics")
					return
				case "/_entry/check":
					serveEntry(w, r, "check")
					return
				case "/_entry/status":
					serveEntry(w, r, "status")
					return
				case "/_entry/join":
					serveEntry(w, r, "join")
					return
				}
			}
		case "fleet-workbench":
			w.Header().Set("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-src "+*apiOrigin+"; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
			if r.Method == "GET" || r.Method == "HEAD" {
				switch p {
				case "/easyfleet-mac.zip":
					// A bundled offline kit can take longer than the API deadline over a relay.
					_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(10 * time.Minute))
					files.ServeHTTP(w, r)
					return
				case "/join":
					http.ServeFile(w, r, "web/join.html")
					return
				case "/join.js", "/enroll.js", "/join.css":
					files.ServeHTTP(w, r)
					return
				case "/fleet-config.js":
					w.Header().Set("Content-Type", "application/javascript")
					s, _ := json.Marshal(*apiOrigin)
					w.Write(append([]byte("window.fleetApiOrigin="), s...))
					return
				default:
					if !workbenchAsset(p) {
						http.NotFound(w, r)
						return
					}
					if p == "/manifest.webmanifest" {
						w.Header().Set("Content-Type", "application/manifest+json")
					}
					files.ServeHTTP(w, r)
					return
				}
			}
		case "fleet-integration":
			w.Header().Set("Content-Security-Policy", "default-src 'none'; connect-src 'self'; script-src 'self'; frame-ancestors "+*uiOrigin+"; base-uri 'none'")
			if r.Method == "GET" && p == "/_fleet/connect" {
				w.Header().Set("Content-Type", "text/html; charset=utf-8")
				w.Write([]byte(`<!doctype html><meta charset="utf-8"><title>EasyFleet</title><script src="/_fleet/config.js"></script><script src="/_fleet/bridge.js"></script>`))
				return
			}
			if r.Method == "GET" && p == "/_fleet/config.js" {
				w.Header().Set("Content-Type", "application/javascript")
				s, _ := json.Marshal(*uiOrigin)
				w.Write(append([]byte("window.fleetParent="), s...))
				return
			}
			if r.Method == "GET" && p == "/_fleet/bridge.js" {
				http.ServeFile(w, r, "deploy/bridge.js")
				return
			}
			if strings.HasPrefix(p, "/_fleet/dispatch/") && r.Header.Get("X-Fleet") == "1" {
				sub := strings.TrimPrefix(p, "/_fleet/dispatch")
				r.URL.Path = "/dispatch" + sub
				post := r.Method == "POST" && r.Header.Get("Origin") == *apiOrigin && r.Header.Get("X-CSRF-Token") != ""
				if sub == "/enroll" && post {
					if requireOwner(w, r, mc) != "" {
						serveEntry(w, r, "admin")
					}
					return
				}
				if strings.HasPrefix(sub, "/monitor/") {
					ownerMetrics(w, r, mc, sub)
					return
				}
				if native.serve(w, r, sub, post) {
					return
				}
				if attachmentRequest(w, r, mc, post) {
					return
				}
				if post && stopLegacyDispatch(w, r, mc, sub) {
					return
				}
				if post && chatPost.MatchString(sub) {
					forwardChat(w, r, mc, strings.TrimSuffix(strings.TrimPrefix(sub, "/chat/sessions/"), "/messages"), "infrastructure.json")
					return
				}
				if sub == "/steward" && post {
					serveSteward(w, r, mc)
					return
				}
				if sub == "/alerts" && post {
					alerts(w, r, mc)
					return
				}
				if sub == "/desk" && (post || r.Method == "GET") {
					desk(w, r, catalog)
					return
				}
				if sub == "/threads" && (post || r.Method == "GET") {
					threads(w, r, catalog)
					return
				}
				if sub == "/routing" && (post || r.Method == "GET") {
					routing(w, r, mc)
					return
				}
				if post && sub == "/voice" {
					voice(w, r, mc)
					return
				}
				if post && sub == "/meetings" {
					meetings(w, r, mc)
					return
				}
				if r.Method == "GET" && strings.HasPrefix(sub, "/autopilots") {
					automationRead(w, r, mc, sub)
					return
				}
				if post && sub == "/automation" {
					automationAction(w, r, mc)
					return
				}
				if post && sub == "/project-action" {
					projectAction(w, r, mc, localGrant)
					return
				}
				if post && sub == "/project-model" {
					pool.grants(w, r, mc, localGrant)
					return
				}
				if post && sub == "/library" {
					quietLibrary(w, r, mc)
					return
				}
				if post && sub == "/knowledge" {
					knowledge(w, r, mc)
					return
				}
				if r.Method == "GET" && sub == "/quiet-status" {
					quietStatus(w, r, mc)
					return
				}
				if post && sub == "/product" {
					pool.product(w, r, mc)
					return
				}
				if post && sub == "/agents" && r.URL.Query().Has("workspace_id") {
					preset(w, r, mc)
					return
				}
				if post && sub == "/folders" {
					pool.directories(w, r, mc)
					return
				}
				if (r.Method == "GET" && reads.MatchString(sub)) || (post && writes.MatchString(sub)) {
					mc.ServeHTTP(w, r)
					return
				}
			}
		default:
			b := pool[r.Host]
			if r.URL.Path == "/_directories/metrics" && r.Host != "fleet-directory-peer" {
				http.NotFound(w, r)
				return
			}
			if b != nil && r.Method == "POST" && r.Header.Get("Origin") == "" {
				b.worker(w, r)
				return
			}
		}
		http.NotFound(w, r)
	})
}
func serveGateway(mc http.Handler) {
	if !strings.HasPrefix(*uiOrigin, "https://") || !strings.HasPrefix(*apiOrigin, "https://") {
		log.Fatal("HTTPS origins required")
	}
	if fi, e := os.Lstat(*socket); e == nil && fi.Mode()&os.ModeSocket != 0 {
		if c, e := net.DialTimeout("unix", *socket, time.Second); e == nil {
			c.Close()
			log.Fatal("socket in use")
		}
		if e := os.Remove(*socket); e != nil {
			log.Fatal(e)
		}
	}
	ln, e := net.Listen("unix", *socket)
	if e != nil {
		log.Fatal(e)
	}
	if e := os.Chmod(*socket, 0600); e != nil {
		log.Fatal(e)
	}
	srv := http.Server{Handler: production(mc), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, WriteTimeout: 50 * time.Second, IdleTimeout: 65 * time.Second}
	log.Fatal(srv.Serve(ln))
}
