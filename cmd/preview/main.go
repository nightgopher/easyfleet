// Local preview and private gateway for the EasyFleet workbench.
package main

import (
	"flag"
	"fmt"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"regexp"
	"strings"
	"time"

	"github.com/nightgopher/easyfleet/web"
)

var version = "dev"

func webFiles() http.Handler {
	if fi, err := os.Stat("web"); err == nil && fi.IsDir() {
		return http.FileServer(http.Dir("web"))
	}
	return http.FileServer(http.FS(web.FS))
}

var addr = "127.0.0.1:17402"

var reads = regexp.MustCompile("^/(tasks/[a-zA-Z0-9-]+/messages|me|workspaces|projects|projects/[a-zA-Z0-9-]+/resources|agents|runtimes|runtimes/[a-zA-Z0-9-]+/models/[a-zA-Z0-9-]+|chat/pending-tasks|chat/sessions|chat/sessions/[a-zA-Z0-9-]+/(messages|pending-task))$")
var writes = regexp.MustCompile("^/(projects|projects/[a-zA-Z0-9-]+/resources|agents|runtimes/[a-zA-Z0-9-]+/models|chat/sessions|chat/sessions/[a-zA-Z0-9-]+/messages|chat/sessions/[a-zA-Z0-9-]+/queued-tasks/[a-zA-Z0-9-]+/prioritize|tasks/[a-zA-Z0-9-]+/cancel)$")
var monitor = regexp.MustCompile("^/api/(status|history/[a-zA-Z0-9_.-]+|jobs)$")

func proxy(raw string, fleet bool) http.Handler {
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" || (u.Scheme != "https" && !(u.Scheme == "http" && u.Hostname() == "127.0.0.1")) {
		log.Fatal("use an HTTPS upstream or a local tunnel")
	}
	return &httputil.ReverseProxy{Rewrite: func(p *httputil.ProxyRequest) {
		p.SetURL(u)
		p.Out.Header = make(http.Header)
		if p.In.Method == "POST" || p.In.Method == "PUT" || p.In.Method == "PATCH" {
			if p.In.URL.Path == "/dispatch/upload-file" {
				p.Out.Header.Set("Content-Type", p.In.Header.Get("Content-Type"))
			} else {
				p.Out.Header.Set("Content-Type", "application/json")
			}
		}
		if fleet {
			p.Out.Header.Set("X-Fleet", "1")
		} else {
			p.Out.URL.Path = "/api" + strings.TrimPrefix(p.In.URL.Path, "/dispatch")
			p.Out.URL.RawPath = ""
			for _, name := range []string{"multica_auth", "multica_csrf_session", "multica_csrf"} {
				if cookie, err := p.In.Cookie(name); err == nil {
					p.Out.AddCookie(cookie)
				}
			}
			p.Out.Header.Set("X-CSRF-Token", p.In.Header.Get("X-CSRF-Token"))
			p.Out.Header.Set("X-Workspace-Slug", "easyfleet")
		}
	}, ModifyResponse: func(r *http.Response) error {
		r.Header.Del("Set-Cookie")
		if !fleet && r.StatusCode == 200 && strings.HasPrefix(r.Request.URL.Path, "/api/tasks/") && strings.HasSuffix(r.Request.URL.Path, "/messages") {
			if err := filterProgress(r); err != nil {
				return err
			}
		}
		r.Header.Del("Access-Control-Allow-Origin")
		r.Header.Set("Cache-Control", "no-store")
		if r.StatusCode >= 300 && r.StatusCode < 400 {
			r.Header.Del("Location")
			r.StatusCode = 502
		}
		return nil
	}}
}
func workbenchAsset(path string) bool {
	switch path {
	case "/", "/easyfleet-network.py", "/easyfleet-mac.zip", "/rich.js", "/diagram.min.js", "/format.min.js", "/format.LICENSE.txt", "/logo.svg", "/app.js", "/icons.js", "/style.css", "/connect.js", "/fleet-config.js", "/inbox.js", "/desk.js", "/steward.js", "/alerts.js", "/dispatch.js", "/dispatch.css", "/mobile.css", "/pwa.js", "/sw.js", "/manifest.webmanifest", "/icon-180.png", "/icon-192.png", "/icon-512.png", "/icon-maskable.png":
		return true
	}
	return false
}
func handler(mc, fleet, static http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
		path := r.URL.Path
		get := r.Method == "GET"
		post := r.Method == "POST" && r.Header.Get("Origin") == "http://"+addr && r.Header.Get("X-Fleet") == "1"
		if r.Host != addr || (r.Header.Get("Sec-Fetch-Site") == "cross-site" && path != "/") || (!get && !post) {
			http.Error(w, "forbidden", 403)
			return
		}
		if attachmentRequest(w, r, mc, post) {
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 128<<10)
		switch {
		case get && strings.HasPrefix(path, "/dispatch/autopilots"):
			automationRead(w, r, mc, strings.TrimPrefix(path, "/dispatch"))
			return
		case post && path == "/dispatch/steward":
			serveSteward(w, r, mc)
			return
		case post && path == "/dispatch/automation":
			automationAction(w, r, mc)
			return
		case path == "/dispatch/project-action" && post:
			projectAction(w, r, mc, localGrant)
			return
		case path == "/dispatch/desk" && (post || get):
			desk(w, r, mc)
			return
		case path == "/dispatch/threads":
			threads(w, r, mc)
			return
		case path == "/dispatch/routing":
			routing(w, r, mc)
			return
		case path == "/dispatch/folders" && post:
			browse(w, r, mc)
			return
		case strings.HasPrefix(path, "/dispatch/"):
			sub := strings.TrimPrefix(path, "/dispatch")
			if post && stopLegacyDispatch(w, r, mc, sub) {
				return
			}
			if (get && reads.MatchString(sub)) || (post && writes.MatchString(sub)) {
				mc.ServeHTTP(w, r)
				return
			}
		case monitor.MatchString(path):
			if get {
				fleet.ServeHTTP(w, r)
				return
			}
		case path == "/bield" && get:
			http.Redirect(w, r, *fleetURL+"/bield", 302)
			return
		case get && workbenchAsset(path):
			if path == "/manifest.webmanifest" {
				w.Header().Set("Content-Type", "application/manifest+json")
			}
			static.ServeHTTP(w, r)
			return
		}
		http.NotFound(w, r)
	})
}

var fleetURL = flag.String("fleet", "", "existing EasyFleet HTTPS origin")

func main() {
	mc := flag.String("multica", "http://127.0.0.1:17881", "Multica API origin")
	port := flag.Uint("port", 17402, "loopback preview port")
	showVersion := flag.Bool("version", false, "print version and exit")
	flag.Parse()
	if *showVersion {
		fmt.Println("easyfleet-workbench " + version)
		return
	}

	addr = fmt.Sprintf("127.0.0.1:%d", *port)
	if *socket != "" {
		serveGateway(proxy(*mc, false))
		return
	}
	srv := &http.Server{Addr: addr, Handler: handler(proxy(*mc, false), proxy(*fleetURL, true), webFiles()), ReadHeaderTimeout: 5 * time.Second, WriteTimeout: 60 * time.Second}
	log.Println("http://" + addr)
	log.Fatal(srv.ListenAndServe())
}
