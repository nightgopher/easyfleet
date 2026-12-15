package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"flag"
	"github.com/nightgopher/easyfleet/internal/telemetry"
	"log"
	"net"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"
)

var socket = flag.String("socket", "", "serve the HTTPS gateway on this private Unix socket")
var uiOrigin = flag.String("ui-origin", "", "EasyFleet HTTPS origin")
var apiOrigin = flag.String("api-origin", "", "Multica HTTPS origin")
var directoryDaemon = flag.String("directory-daemon", "", "one daemon bound to the gateway's single-device directory endpoint")

type listing struct {
	Path    string   `json:"path"`
	Parts   []string `json:"parts"`
	Names   []string `json:"names"`
	Root    string   `json:"root"`
	Virtual bool     `json:"virtual"`
}
type directoryJob struct {
	ID     string   `json:"id"`
	Parts  []string `json:"parts"`
	result chan *listing
	ctx    context.Context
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
func (b *broker) directories(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	var f folderRequest
	if json.NewDecoder(r.Body).Decode(&f) != nil || !f.valid() {
		http.Error(w, "invalid selection", 400)
		return
	}
	if *directoryDaemon == "" || f.Daemon != *directoryDaemon {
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
	ctx, cancel := context.WithTimeout(r.Context(), 12*time.Second)
	defer cancel()
	var id [16]byte
	if _, err := rand.Read(id[:]); err != nil {
		http.Error(w, "unavailable", 503)
		return
	}
	job := &directoryJob{hex.EncodeToString(id[:]), f.Parts, make(chan *listing, 1), ctx}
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
			ID    string
			Path  string
			Names []string
		}
		if json.NewDecoder(r.Body).Decode(&v) != nil {
			http.Error(w, "bad response", 400)
			return
		}
		value, ok := b.waiting.LoadAndDelete(v.ID)
		if ok {
			j := value.(*directoryJob)
			var data *listing
			if v.Names != nil && strings.HasPrefix(v.Path, "/") && strings.HasSuffix(v.Path, "/"+strings.Join(j.Parts, "/")) {
				data = &listing{Path: v.Path, Names: v.Names, Parts: j.Parts, Root: "可访问的位置"}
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
	files := http.FileServer(http.Dir("web"))
	b := newBroker()
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Referrer-Policy", "no-referrer")
		r.Body = http.MaxBytesReader(w, r.Body, 2<<20)
		p := r.URL.Path
		switch r.Host {
		case "fleet-workbench":
			w.Header().Set("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-src "+*apiOrigin+"; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
			if r.Method == "GET" || r.Method == "HEAD" {
				switch p {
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
				if sub == "/threads" && (post || r.Method == "GET") {
					threads(w, r, mc)
					return
				}
				if sub == "/routing" && (post || r.Method == "GET") {
					routing(w, r, mc)
					return
				}
				if post && sub == "/folders" {
					b.directories(w, r, mc)
					return
				}
				if (r.Method == "GET" && reads.MatchString(sub)) || (post && writes.MatchString(sub)) {
					mc.ServeHTTP(w, r)
					return
				}
			}
		case "fleet-directory-peer":
			if r.Method == "POST" && r.Header.Get("Origin") == "" {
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
