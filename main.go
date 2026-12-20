package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"regexp"
	"strings"
	"time"

	"github.com/nightgopher/easyfleet/internal/telemetry"
	"github.com/nightgopher/easyfleet/web"
)

var version = "dev"
var addr = os.Getenv("FLEET_ADDR")
var source = os.Getenv("FLEET_BIELD")
var token string
var allowed = strings.Split(os.Getenv("FLEET_CLIENTS"), ",")
var jobs = []Job{}
var client = &http.Client{Timeout: 8 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

type Bytes = telemetry.Bytes
type Stats = telemetry.Sample
type Device struct {
	Access       *telemetry.Access `json:",omitempty"`
	ID, Name, OS string
	Online, Self bool
	Metrics      *Stats
	Status       string
	Info         struct {
		Arch, OSVersion, Model string
		Cores                  int
	}
	Agent *struct{ Stale bool }
}
type Alert struct{ DeviceID, Title, Detail, State string }
type Snapshot struct {
	GeneratedAt time.Time
	Devices     []Device
	Alerts      []Alert
}
type Job struct {
	Model, Access                               string
	ID, Thread, Question, Device, Answer, State string
	Created                                     time.Time
	Sample                                      time.Time
	Done                                        *time.Time
}

func bield(path string) (*http.Response, error) {
	req, err := http.NewRequest("GET", source+"/api/"+path, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	r, e := client.Do(req)
	if e != nil {
		return nil, e
	}
	if r.StatusCode != 200 {
		r.Body.Close()
		return nil, fmt.Errorf("Bield HTTP %d", r.StatusCode)
	}
	return r, nil
}
func snapshot() (s Snapshot, e error) {
	r, e := bield("stream")
	if e != nil {
		return s, e
	}
	defer r.Body.Close()
	sc := bufio.NewScanner(r.Body)
	sc.Buffer(nil, 4<<20)
	for sc.Scan() {
		if strings.HasPrefix(sc.Text(), "data:") {
			if e = json.Unmarshal(sc.Bytes()[5:], &s); e != nil {
				return s, e
			}
			if time.Since(s.GeneratedAt) > 2*time.Minute {
				return s, errors.New("old snapshot")
			}
			for i, d := range s.Devices {
				s.Devices[i].Access = nil
				if !d.Self && d.OS == "linux" {
					s.Devices[i].Access = telemetry.PeerAccess(d.ID)
				}
				if d.Online && d.Metrics == nil && d.Agent == nil {
					rows := telemetry.Read(d.ID)
					if n := len(rows); n > 0 && time.Since(rows[n-1].At) < 2*time.Minute {
						s.Devices[i].Metrics = &rows[n-1]
					}
				}
				if d.Self {
					s.Devices[i].Name = "Mini"
				}
				if !d.Online || d.Agent != nil && d.Agent.Stale || d.Metrics != nil && time.Since(d.Metrics.At) > 2*time.Minute {
					s.Devices[i].Metrics = nil
				}
			}
			return s, nil
		}
	}
	return s, errors.New("missing snapshot")
}

type Point struct {
	Ts int64
	V  *float64
}
type History struct{ CPU, Memory []Point }

var valid = regexp.MustCompile("^[a-zA-Z0-9_-]{1,64}$")

func history(id string) (h History, e error) {
	if !valid.MatchString(id) {
		return h, errors.New("id")
	}
	if rows := telemetry.Read(id); len(rows) > 0 {
		for _, s := range rows {
			cpu, mem := s.CPU, 100*float64(s.Memory.Used)/float64(s.Memory.Total)
			h.CPU = append(h.CPU, Point{s.At.UnixMilli(), &cpu})
			h.Memory = append(h.Memory, Point{s.At.UnixMilli(), &mem})
		}
		return h, nil
	}
	r, e := bield("devices/" + id + "/history?range=1h")
	if e != nil {
		return h, e
	}
	defer r.Body.Close()
	e = json.NewDecoder(r.Body).Decode(&h)
	return
}

var storePath = "runs.json"

func respond(w http.ResponseWriter, x any) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(x)
}
func main() {
	localMode := flag.Bool("local", false, "run standalone local experience mode (no Tailscale/Multica/Bield required)")
	demoMode := flag.Bool("demo", false, "run local experience mode with extra sample devices")
	localAddr := flag.String("addr", "127.0.0.1:8080", "listen address for --local / --demo mode")
	openBrowser := flag.Bool("open", false, "open browser automatically in --local / --demo mode")
	showVersion := flag.Bool("version", false, "print version and exit")
	// macOS Finder passes -psn_... when launching a .app bundle; strip it before flag.Parse.
	os.Args = stripMacPSN(os.Args)
	flag.Parse()
	if *showVersion {
		fmt.Println("easyfleet " + version)
		return
	}
	if launchedFromAppBundle() && !*localMode && !*demoMode && os.Getenv("FLEET_BIELD") == "" {
		runLocal("127.0.0.1:17408", false, true)
		return
	}
	if *localMode || *demoMode {
		runLocal(*localAddr, *demoMode, *openBrowser)
		return
	}
	t, e := os.ReadFile("bield.token")
	if e != nil {
		log.Fatal(e)
	}
	token = strings.TrimSpace(string(t))
	if path := os.Getenv("FLEET_JOB_STORE"); path != "" {
		storePath = path
	}
	if b, e := os.ReadFile(storePath); e == nil {
		if json.Unmarshal(b, &jobs) != nil {
			log.Fatal("invalid job store")
		}
		for i, j := range jobs {
			if j.State == "running" {

				jobs[i].State = "failed"
				jobs[i].Answer = "旧任务已中止，可在智能对话中重新提问。"
			}
		}
	} else if !os.IsNotExist(e) {
		log.Fatal(e)
	}
	if err := telemetry.StartPeers(); err != nil {
		log.Fatal(err)
	}
	m := http.NewServeMux()
	m.HandleFunc("GET /bield", func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, source+"/", http.StatusFound)
	})
	m.HandleFunc("GET /api/quota", quota)
	m.HandleFunc("GET /api/status", func(w http.ResponseWriter, r *http.Request) {
		s, e := snapshot()
		if e != nil {
			log.Printf("snapshot: %v", e)
			http.Error(w, "Bield 暂时不可用", 502)
			return
		}
		respond(w, s)
	})
	m.HandleFunc("GET /api/history/{id}", func(w http.ResponseWriter, r *http.Request) {
		h, e := history(r.PathValue("id"))
		if e != nil {
			http.Error(w, "暂无历史", 502)
			return
		}
		respond(w, h)
	})
	m.HandleFunc("GET /api/jobs", func(w http.ResponseWriter, r *http.Request) { respond(w, jobs) })
	m.Handle("/", http.FileServer(http.FS(web.FS)))
	makeHandler := func(viaSocket bool) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			ip, _, _ := net.SplitHostPort(r.RemoteAddr)
			ok := viaSocket
			for _, v := range allowed {
				if ip != "" && v == ip {
					ok = true
				}
			}
			if !ok || r.Host != addr || r.Header.Get("Origin") != "" && r.Header.Get("Origin") != "http://"+addr {
				http.Error(w, "Forbidden", 403)
				return
			}
			w.Header().Set("Cache-Control", "no-store")
			w.Header().Set("X-Content-Type-Options", "nosniff")
			w.Header().Set("Content-Security-Policy", "default-src 'self';style-src 'self' 'unsafe-inline';frame-ancestors 'none';base-uri 'none';form-action 'self'")
			m.ServeHTTP(w, r)
		})
	}
	handler := makeHandler(false)
	// Optional reverse proxy socket. Its parent must be private to this service.
	if path := os.Getenv("FLEET_SOCKET"); path != "" {
		if fi, err := os.Lstat(path); err == nil && fi.Mode()&os.ModeSocket != 0 {
			if c, err := net.DialTimeout("unix", path, time.Second); err == nil {
				c.Close()
				log.Fatal("socket already active")
			}
			if err := os.Remove(path); err != nil {
				log.Fatal(err)
			}
		}
		l, err := net.Listen("unix", path)
		if err != nil {
			log.Fatal(err)
		}
		if err = os.Chmod(path, 0600); err != nil {
			log.Fatal(err)
		}
		go func() {
			log.Fatal((&http.Server{Handler: makeHandler(true), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, WriteTimeout: 20 * time.Second, IdleTimeout: 60 * time.Second}).Serve(l))
		}()
	}
	if addr == "" || source == "" {
		log.Fatal("missing config")
	}
	log.Fatal((&http.Server{Addr: addr, Handler: handler, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, WriteTimeout: 20 * time.Second, IdleTimeout: 60 * time.Second}).ListenAndServe())
}
