package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/nightgopher/easyfleet/internal/project"
	"github.com/nightgopher/easyfleet/internal/telemetry"
	"github.com/nightgopher/easyfleet/web"
)

type localState struct {
	mu         sync.Mutex
	demo       bool
	hostName   string
	deviceID   string
	osName     string
	arch       string
	cores      int
	cwd        string
	detected   []string
	samples    []telemetry.Sample
	prevCPU    [2]uint64
	hasPrevCPU bool
	runtimes   []map[string]any
	agents     []map[string]any
	projects   []map[string]any
	sessions   []map[string]any
	messages   map[string][]map[string]any
	nextSeq    int
	startedAt  time.Time
}

func newLocalState(demo bool) *localState {
	host, err := os.Hostname()
	if err != nil || strings.TrimSpace(host) == "" {
		host = "localhost"
	}
	host = strings.TrimSuffix(host, ".local")
	cwd, _ := os.Getwd()
	if cwd == "" {
		cwd, _ = os.UserHomeDir()
	}

	s := &localState{
		demo:      demo,
		hostName:  host,
		deviceID:  "local-host",
		osName:    runtime.GOOS,
		arch:      runtime.GOARCH,
		cores:     runtime.NumCPU(),
		cwd:       cwd,
		messages:  map[string][]map[string]any{},
		startedAt: time.Now(),
	}

	for _, tool := range []struct{ bin, provider, label string }{
		{"claude", "claude", "Claude Code"},
		{"codex", "codex", "Codex"},
		{"pi", "pi", "Pi"},
		{"zcode", "zcode", "ZCode"},
	} {
		if _, err := exec.LookPath(tool.bin); err == nil {
			s.detected = append(s.detected, tool.label)
			s.runtimes = append(s.runtimes, map[string]any{
				"id":           "rt-local-" + tool.provider,
				"workspace_id": "ws-local",
				"owner_id":     "local-user",
				"daemon_id":    "daemon-local",
				"provider":     tool.provider,
				"name":         fmt.Sprintf("%s (%s)", tool.label, host),
				"device_info":  host,
				"status":       "online",
			})
		}
	}
	if len(s.runtimes) == 0 {
		s.runtimes = append(s.runtimes, map[string]any{
			"id":           "rt-local-codex",
			"workspace_id": "ws-local",
			"owner_id":     "local-user",
			"daemon_id":    "daemon-local",
			"provider":     "codex",
			"name":         fmt.Sprintf("Codex (%s)", host),
			"device_info":  host,
			"status":       "online",
		})
	}
	if demo {
		s.runtimes = append(s.runtimes, map[string]any{
			"id":           "rt-demo-mini",
			"workspace_id": "ws-local",
			"owner_id":     "local-user",
			"daemon_id":    "daemon-demo-mini",
			"provider":     "claude",
			"name":         "Claude Code (Mini · 示例节点)",
			"device_info":  "Mini",
			"status":       "online",
		})
	}

	firstRT := s.runtimes[0]["id"].(string)
	firstName := s.runtimes[0]["name"].(string)
	s.agents = []map[string]any{
		{
			"id":              "agent-local-1",
			"workspace_id":    "ws-local",
			"owner_id":        "local-user",
			"runtime_id":      firstRT,
			"name":            firstName,
			"model":           "local-preview",
			"thinking_level":  "medium",
			"permission_mode": "private",
		},
	}
	s.projects = []map[string]any{
		{
			"id":           "proj-local-1",
			"workspace_id": "ws-local",
			"owner_id":     "local-user",
			"title":        "本地工作区",
			"creator_id":   "local-user", "visibility": "private",
			"description": "EasyFleet 本地体验项目（数据仅保留在内存中）",
		},
	}

	nowISO := time.Now().UTC().Format(time.RFC3339)
	s.sessions = []map[string]any{
		{
			"id":           "session-local-welcome",
			"workspace_id": "ws-local",
			"agent_id":     "agent-local-1",
			"project_id":   "proj-local-1",
			"title":        "欢迎体验 EasyFleet 本地模式",
			"status":       "active",
			"created_at":   nowISO,
			"updated_at":   nowISO,
		},
	}

	toolsLine := "未在 PATH 中检测到外部 AI CLI（已启用内置模拟执行器）"
	if len(s.detected) > 0 {
		toolsLine = "已在本机检测到 CLI：" + strings.Join(s.detected, "、")
	}
	s.messages["session-local-welcome"] = []map[string]any{
		{
			"id":         "msg-welcome-1",
			"role":       "assistant",
			"created_at": nowISO,
			"content": fmt.Sprintf(
				"### 欢迎来到 EasyFleet 本地体验模式\n\n"+
					"当前运行在 **零依赖本地模式**（`--local`），无需 Tailscale、Multica 或 Bield，所有对话数据仅保存在内存中。\n\n"+
					"- **当前主机**：`%s`（`%s/%s`，%d 核）\n"+
					"- **工作目录**：`%s`\n"+
					"- **本机工具探测**：%s\n\n"+
					"你可以：\n"+
					"1. 点击左侧 **设备监控 / 总览** 查看本机实时 CPU、内存、磁盘曲线；\n"+
					"2. 直接在下方输入框发消息、试传附件，或按 `↑ / ↓` 翻看历史输入；\n"+
					"3. 准备好接入多台电脑和服务器时，参考仓库 `docs/deployment.md` 部署完整私网工作台。",
				host, runtime.GOOS, runtime.GOARCH, runtime.NumCPU(), cwd, toolsLine,
			),
		},
	}

	s.collectSample()
	return s
}

func (s *localState) collectSample() {
	sample := s.sampleHost()
	s.mu.Lock()
	defer s.mu.Unlock()
	s.samples = append(s.samples, sample)
	if len(s.samples) > 360 {
		s.samples = s.samples[len(s.samples)-360:]
	}
}

func (s *localState) sampleHost() telemetry.Sample {
	now := time.Now()
	memUsed, memTotal := hostMemory()
	diskUsed, diskTotal := hostDisk("/")
	load := hostLoad()
	uptime := hostUptime()
	cpuPct := s.hostCPU()
	return telemetry.Sample{
		At:     now,
		CPU:    clamp(cpuPct, 0, 100),
		Memory: telemetry.Bytes{Used: memUsed, Total: memTotal},
		Disk:   telemetry.Bytes{Used: diskUsed, Total: diskTotal},
		Load:   load,
		Uptime: uptime,
	}
}

func clamp(v, lo, hi float64) float64 {
	if v < lo {
		return lo
	}
	if v > hi {
		return hi
	}
	return v
}

func hostDisk(path string) (used, total int64) {
	var st syscall.Statfs_t
	if err := syscall.Statfs(path, &st); err != nil || st.Blocks == 0 {
		return 0, 1
	}
	total = int64(st.Blocks) * int64(st.Bsize)
	avail := int64(st.Bavail) * int64(st.Bsize)
	used = total - avail
	if used < 0 {
		used = 0
	}
	return used, total
}

func (s *localState) hostCPU() float64 {
	if runtime.GOOS == "linux" {
		b, err := os.ReadFile("/proc/stat")
		if err == nil {
			for _, line := range strings.Split(string(b), "\n") {
				if strings.HasPrefix(line, "cpu ") {
					fields := strings.Fields(line)[1:]
					var total, idle uint64
					for i, f := range fields {
						v, _ := strconv.ParseUint(f, 10, 64)
						total += v
						if i == 3 || i == 4 {
							idle += v
						}
					}
					s.mu.Lock()
					prev := s.prevCPU
					has := s.hasPrevCPU
					s.prevCPU = [2]uint64{total, idle}
					s.hasPrevCPU = true
					s.mu.Unlock()
					if has && total > prev[0] {
						dt := float64(total - prev[0])
						di := float64(idle - prev[1])
						return 100 * (1 - di/dt)
					}
					return 0
				}
			}
		}
	}
	if runtime.GOOS == "darwin" {
		out, err := exec.Command("ps", "-A", "-o", "%cpu").Output()
		if err == nil {
			var sum float64
			for _, line := range strings.Split(string(out), "\n")[1:] {
				if v, err := strconv.ParseFloat(strings.TrimSpace(line), 64); err == nil {
					sum += v
				}
			}
			cores := float64(runtime.NumCPU())
			if cores < 1 {
				cores = 1
			}
			return sum / cores
		}
	}
	return 0
}

func hostMemory() (used, total int64) {
	if runtime.GOOS == "linux" {
		b, err := os.ReadFile("/proc/meminfo")
		if err == nil {
			var memTotal, memAvail int64
			for _, line := range strings.Split(string(b), "\n") {
				fields := strings.Fields(line)
				if len(fields) < 2 {
					continue
				}
				v, _ := strconv.ParseInt(fields[1], 10, 64)
				switch fields[0] {
				case "MemTotal:":
					memTotal = v * 1024
				case "MemAvailable:":
					memAvail = v * 1024
				}
			}
			if memTotal > 0 {
				used = memTotal - memAvail
				if used < 0 {
					used = 0
				}
				return used, memTotal
			}
		}
	}
	if runtime.GOOS == "darwin" {
		if out, err := exec.Command("sysctl", "-n", "hw.memsize").Output(); err == nil {
			total, _ = strconv.ParseInt(strings.TrimSpace(string(out)), 10, 64)
		}
		if out, err := exec.Command("vm_stat").Output(); err == nil && total > 0 {
			var pageSize int64 = 4096
			var free, inactive, speculative int64
			for _, line := range strings.Split(string(out), "\n") {
				if strings.Contains(line, "page size of") {
					for _, f := range strings.Fields(line) {
						if v, err := strconv.ParseInt(f, 10, 64); err == nil && v >= 4096 {
							pageSize = v
							break
						}
					}
				}
				parts := strings.SplitN(line, ":", 2)
				if len(parts) != 2 {
					continue
				}
				valStr := strings.TrimSuffix(strings.TrimSpace(parts[1]), ".")
				v, err := strconv.ParseInt(valStr, 10, 64)
				if err != nil {
					continue
				}
				switch strings.TrimSpace(parts[0]) {
				case "Pages free":
					free = v
				case "Pages inactive":
					inactive = v
				case "Pages speculative":
					speculative = v
				}
			}
			avail := (free + inactive + speculative) * pageSize
			used = total - avail
			if used < 0 {
				used = 0
			}
			return used, total
		}
	}
	return 0, 1
}

func hostLoad() []float64 {
	if runtime.GOOS == "linux" {
		if b, err := os.ReadFile("/proc/loadavg"); err == nil {
			f := strings.Fields(string(b))
			if len(f) >= 3 {
				a, _ := strconv.ParseFloat(f[0], 64)
				b1, _ := strconv.ParseFloat(f[1], 64)
				c, _ := strconv.ParseFloat(f[2], 64)
				return []float64{a, b1, c}
			}
		}
	}
	if runtime.GOOS == "darwin" {
		if out, err := exec.Command("sysctl", "-n", "vm.loadavg").Output(); err == nil {
			clean := strings.Trim(strings.TrimSpace(string(out)), "{}")
			f := strings.Fields(clean)
			if len(f) >= 3 {
				a, _ := strconv.ParseFloat(f[0], 64)
				b1, _ := strconv.ParseFloat(f[1], 64)
				c, _ := strconv.ParseFloat(f[2], 64)
				return []float64{a, b1, c}
			}
		}
	}
	return []float64{0, 0, 0}
}

func hostUptime() int64 {
	if runtime.GOOS == "linux" {
		if b, err := os.ReadFile("/proc/uptime"); err == nil {
			if f := strings.Fields(string(b)); len(f) > 0 {
				if v, err := strconv.ParseFloat(f[0], 64); err == nil {
					return int64(v)
				}
			}
		}
	}
	if runtime.GOOS == "darwin" {
		if out, err := exec.Command("sysctl", "-n", "kern.boottime").Output(); err == nil {
			str := string(out)
			if idx := strings.Index(str, "sec = "); idx >= 0 {
				rest := str[idx+6:]
				if comma := strings.Index(rest, ","); comma > 0 {
					if sec, err := strconv.ParseInt(strings.TrimSpace(rest[:comma]), 10, 64); err == nil {
						if up := time.Now().Unix() - sec; up > 0 {
							return up
						}
					}
				}
			}
		}
	}
	return 0
}

func (s *localState) snapshot() Snapshot {
	s.mu.Lock()
	defer s.mu.Unlock()
	var latest *telemetry.Sample
	if n := len(s.samples); n > 0 {
		cp := s.samples[n-1]
		latest = &cp
	}
	d := Device{
		ID:      s.deviceID,
		Name:    s.hostName,
		OS:      s.osName,
		Online:  true,
		Self:    true,
		Metrics: latest,
		Status:  "healthy",
	}
	d.Info.Arch = s.arch
	d.Info.OSVersion = s.osName + " (本地模式)"
	d.Info.Cores = s.cores
	devices := []Device{d}
	if s.demo {
		demoMetrics := telemetry.Sample{
			At:     time.Now(),
			CPU:    18.4,
			Memory: telemetry.Bytes{Used: 6 << 30, Total: 16 << 30},
			Disk:   telemetry.Bytes{Used: 112 << 30, Total: 512 << 30},
			Load:   []float64{0.42, 0.38, 0.31},
			Uptime: 86400 * 5,
		}
		mini := Device{
			ID:      "demo-mini",
			Name:    "Mini",
			OS:      "linux",
			Online:  true,
			Metrics: &demoMetrics,
			Status:  "healthy",
		}
		mini.Info.Arch = "amd64"
		mini.Info.OSVersion = "Ubuntu 24.04 (示例节点)"
		mini.Info.Cores = 8
		devices = append(devices, mini)
	}
	return Snapshot{
		GeneratedAt: time.Now(),
		Devices:     devices,
		Alerts:      []Alert{},
	}
}

func (s *localState) history(id string) History {
	s.mu.Lock()
	defer s.mu.Unlock()
	var h History
	if id == s.deviceID {
		for _, r := range s.samples {
			cpu := r.CPU
			mem := 0.0
			if r.Memory.Total > 0 {
				mem = 100 * float64(r.Memory.Used) / float64(r.Memory.Total)
			}
			h.CPU = append(h.CPU, Point{Ts: r.At.UnixMilli(), V: &cpu})
			h.Memory = append(h.Memory, Point{Ts: r.At.UnixMilli(), V: &mem})
		}
	} else if s.demo && id == "demo-mini" {
		now := time.Now()
		for i := 11; i >= 0; i-- {
			ts := now.Add(-time.Duration(i*5) * time.Minute).UnixMilli()
			cpu := 15.0 + float64((i*7)%12)
			mem := 37.5
			h.CPU = append(h.CPU, Point{Ts: ts, V: &cpu})
			h.Memory = append(h.Memory, Point{Ts: ts, V: &mem})
		}
	}
	return h
}

func (s *localState) nextID(prefix string) string {
	s.nextSeq++
	return fmt.Sprintf("%s-%d-%d", prefix, time.Now().Unix(), s.nextSeq)
}

func (s *localState) handleDispatch(w http.ResponseWriter, r *http.Request) {
	sub := strings.TrimPrefix(r.URL.Path, "/dispatch")
	switch {
	case r.Method == "GET" && sub == "/me":
		respond(w, map[string]any{"id": "local-user", "name": "本地体验用户", "email": "local@easyfleet.local"})
	case r.Method == "GET" && sub == "/workspaces":
		respond(w, []map[string]any{{"id": "ws-local", "slug": "easyfleet", "name": "EasyFleet 本地体验"}})
	case r.Method == "GET" && sub == "/runtimes":
		s.mu.Lock()
		defer s.mu.Unlock()
		respond(w, s.runtimes)
	case r.Method == "GET" && sub == "/agents":
		s.mu.Lock()
		defer s.mu.Unlock()
		respond(w, s.agents)
	case r.Method == "POST" && sub == "/agents":
		var in map[string]any
		if json.NewDecoder(io.LimitReader(r.Body, 64<<10)).Decode(&in) != nil {
			http.Error(w, "bad request", 400)
			return
		}
		s.mu.Lock()
		in["id"] = s.nextID("agent")
		in["workspace_id"] = "ws-local"
		in["owner_id"] = "local-user"
		if _, ok := in["permission_mode"]; !ok {
			in["permission_mode"] = "private"
		}
		s.agents = append(s.agents, in)
		s.mu.Unlock()
		w.WriteHeader(201)
		respond(w, in)
	case r.Method == "GET" && sub == "/projects":
		s.mu.Lock()
		defer s.mu.Unlock()
		rows := make([]map[string]any, 0, len(s.projects))
		for _, p := range s.projects {
			if p["archived_at"] == nil || r.URL.Query().Get("include_archived") == "true" {
				rows = append(rows, p)
			}
		}
		respond(w, map[string]any{"projects": rows})
	case r.Method == "POST" && sub == "/projects":
		var in struct{ Title string }
		if json.NewDecoder(io.LimitReader(r.Body, 64<<10)).Decode(&in) != nil || strings.TrimSpace(in.Title) == "" {
			w.WriteHeader(400)
			return
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		p := map[string]any{"id": s.nextID("proj"), "workspace_id": "ws-local", "owner_id": "local-user", "creator_id": "local-user", "visibility": "private", "title": strings.TrimSpace(in.Title)}
		s.projects = append(s.projects, p)
		w.WriteHeader(201)
		respond(w, p)
	case r.Method == "POST" && sub == "/project-action":
		a, err := project.ReadAction(http.MaxBytesReader(w, r.Body, 8192))
		if err != nil || a.Action == "detach" {
			w.WriteHeader(400)
			return
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		for _, p := range s.projects {
			if p["id"] != a.Project {
				continue
			}
			if p["title"] != a.Expected || (p["archived_at"] != nil) != (a.Action == "restore") {
				w.WriteHeader(409)
				return
			}
			switch a.Action {
			case "archive":
				p["archived_at"] = time.Now().UTC().Format(time.RFC3339)
			case "restore":
				delete(p, "archived_at")
			case "rename":
				p["title"] = a.Title
			}
			respond(w, p)
			return
		}
		w.WriteHeader(404)
	case r.Method == "GET" && strings.HasPrefix(sub, "/projects/") && strings.HasSuffix(sub, "/resources"):
		// Local mode simulates chat and never binds a real execution directory.
		respond(w, map[string]any{"resources": []any{}})
	case r.Method == "GET" && sub == "/chat/sessions":
		s.mu.Lock()
		defer s.mu.Unlock()
		respond(w, s.sessions)
	case r.Method == "POST" && sub == "/chat/sessions":
		var in map[string]any
		if json.NewDecoder(io.LimitReader(r.Body, 64<<10)).Decode(&in) != nil {
			http.Error(w, "bad request", 400)
			return
		}
		nowISO := time.Now().UTC().Format(time.RFC3339)
		s.mu.Lock()
		id := s.nextID("session")
		sess := map[string]any{
			"id":           id,
			"workspace_id": "ws-local",
			"agent_id":     in["agent_id"],
			"project_id":   in["project_id"],
			"title":        in["title"],
			"status":       "active",
			"created_at":   nowISO,
			"updated_at":   nowISO,
		}
		s.sessions = append([]map[string]any{sess}, s.sessions...)
		s.messages[id] = []map[string]any{}
		s.mu.Unlock()
		w.WriteHeader(201)
		respond(w, sess)
	case r.Method == "GET" && sub == "/chat/pending-tasks":
		respond(w, map[string]any{"tasks": []any{}})
	case r.Method == "GET" && sub == "/threads":
		respond(w, map[string]any{})
	case r.Method == "POST" && sub == "/threads":
		respond(w, map[string]any{"ok": true})
	case r.Method == "GET" && sub == "/routing":
		respond(w, map[string]any{"hosts": map[string]any{}, "terms": []any{}})
	case strings.HasPrefix(sub, "/chat/sessions/") && strings.HasSuffix(sub, "/pending-task"):
		respond(w, map[string]any{})
	case strings.HasPrefix(sub, "/chat/sessions/") && strings.HasSuffix(sub, "/upload") && r.Method == "POST":
		_, _ = io.Copy(io.Discard, io.LimitReader(r.Body, 55<<20))
		s.mu.Lock()
		id := s.nextID("att")
		s.mu.Unlock()
		w.WriteHeader(201)
		respond(w, map[string]any{"id": id})
	case strings.HasPrefix(sub, "/chat/sessions/") && strings.HasSuffix(sub, "/messages"):
		sessID := strings.TrimSuffix(strings.TrimPrefix(sub, "/chat/sessions/"), "/messages")
		if r.Method == "GET" {
			s.mu.Lock()
			msgs := s.messages[sessID]
			if msgs == nil {
				msgs = []map[string]any{}
			}
			s.mu.Unlock()
			respond(w, msgs)
			return
		}
		if r.Method == "POST" {
			var in struct {
				Content       string   `json:"content"`
				AttachmentIDs []string `json:"attachment_ids"`
			}
			if json.NewDecoder(io.LimitReader(r.Body, 256<<10)).Decode(&in) != nil {
				http.Error(w, "bad request", 400)
				return
			}
			nowISO := time.Now().UTC().Format(time.RFC3339)
			snap := s.snapshot()
			var metricSummary string
			if len(snap.Devices) > 0 && snap.Devices[0].Metrics != nil {
				m := snap.Devices[0].Metrics
				memPct := 0.0
				if m.Memory.Total > 0 {
					memPct = 100 * float64(m.Memory.Used) / float64(m.Memory.Total)
				}
				metricSummary = fmt.Sprintf("本机 `%s` 当前 CPU **%.1f%%**、内存 **%.1f%%**。", s.hostName, m.CPU, memPct)
			}
			s.mu.Lock()
			userMsg := map[string]any{
				"id":         s.nextID("msg"),
				"role":       "user",
				"content":    in.Content,
				"created_at": nowISO,
			}
			replyMsg := map[string]any{
				"id":         s.nextID("msg"),
				"role":       "assistant",
				"created_at": time.Now().UTC().Add(100 * time.Millisecond).Format(time.RFC3339),
				"content": fmt.Sprintf(
					"已收到你的消息（本地体验模式模拟回复）。\n\n%s\n\n> 当前为 `--local` 零依赖预览，未连接真实模型或远端设备。如需接入真实的 Claude Code / Codex / 多设备调度，请参考 `docs/deployment.md` 部署完整工作台。",
					metricSummary,
				),
			}
			s.messages[sessID] = append(s.messages[sessID], userMsg, replyMsg)
			taskID := s.nextID("task")
			s.mu.Unlock()
			w.WriteHeader(201)
			respond(w, map[string]any{
				"task_id":        taskID,
				"attachment_ids": in.AttachmentIDs,
			})
			return
		}
	case strings.HasPrefix(sub, "/runtimes/") && strings.Contains(sub, "/models"):
		if r.Method == "POST" {
			respond(w, map[string]any{"id": "req-local", "status": "completed", "models": []map[string]any{{"id": "local-preview", "name": "本地体验模式"}}})
			return
		}
		respond(w, map[string]any{"status": "completed", "models": []map[string]any{{"id": "local-preview", "name": "本地体验模式"}}})
	default:
		http.NotFound(w, r)
	}
}

func localHandler(state *localState) http.Handler {
	m := http.NewServeMux()
	m.HandleFunc("GET /api/status", func(w http.ResponseWriter, r *http.Request) {
		respond(w, state.snapshot())
	})
	m.HandleFunc("GET /api/history/{id}", func(w http.ResponseWriter, r *http.Request) {
		respond(w, state.history(r.PathValue("id")))
	})
	m.HandleFunc("GET /api/jobs", func(w http.ResponseWriter, r *http.Request) {
		respond(w, []any{})
	})
	m.HandleFunc("GET /api/quota", func(w http.ResponseWriter, r *http.Request) {
		respond(w, []any{})
	})
	m.HandleFunc("/dispatch/", state.handleDispatch)

	static := http.FileServer(http.FS(web.FS))
	m.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/" || r.URL.Path == "/index.html" {
			b, err := fs.ReadFile(web.FS, "index.html")
			if err == nil {
				banner := `<div id="localBanner" style="position:fixed;top:0;left:0;right:0;z-index:999;background:#0f766e;color:#fff;font:12px/1.4 system-ui;padding:4px 12px;text-align:center">EasyFleet 本地体验模式（--local）· 实时本机监控 + 内存示例工作台 · 数据不落盘</div>`
				if idx := bytes.Index(b, []byte("<body")); idx >= 0 {
					if end := bytes.IndexByte(b[idx:], '>'); end >= 0 {
						pos := idx + end + 1
						b = append(append(append([]byte{}, b[:pos]...), banner...), b[pos:]...)
					}
				}
				w.Header().Set("Content-Type", "text/html; charset=utf-8")
				_, _ = w.Write(b)
				return
			}
		}
		static.ServeHTTP(w, r)
	})

	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
		m.ServeHTTP(w, r)
	})
}

func stripMacPSN(args []string) []string {
	out := make([]string, 0, len(args))
	for i, a := range args {
		if i > 0 && strings.HasPrefix(a, "-psn_") {
			continue
		}
		out = append(out, a)
	}
	return out
}

func launchedFromAppBundle() bool {
	if runtime.GOOS != "darwin" {
		return false
	}
	exe, err := os.Executable()
	return err == nil && strings.Contains(exe, ".app/Contents/MacOS/")
}

func openURL(u string) {
	switch runtime.GOOS {
	case "darwin":
		_ = exec.Command("open", u).Start()
	case "linux":
		_ = exec.Command("xdg-open", u).Start()
	}
}

func runLocal(listenAddr string, demo bool, autoOpen bool) {
	url := "http://" + listenAddr
	if autoOpen {
		if c, err := net.DialTimeout("tcp", listenAddr, 300*time.Millisecond); err == nil {
			_ = c.Close()
			openURL(url)
			return
		}
	}
	ln, err := net.Listen("tcp", listenAddr)
	if err != nil {
		log.Fatal(err)
	}
	state := newLocalState(demo)
	go func() {
		ticker := time.NewTicker(5 * time.Second)
		defer ticker.Stop()
		for range ticker.C {
			state.collectSample()
		}
	}()
	mode := "--local"
	if demo {
		mode = "--demo"
	}
	log.Printf("EasyFleet (%s) listening at %s", mode, url)
	log.Printf("Open %s in your browser to try EasyFleet.", url)
	if autoOpen {
		go func() {
			time.Sleep(250 * time.Millisecond)
			openURL(url)
		}()
	}
	srv := &http.Server{
		Handler:           localHandler(state),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
	log.Fatal(srv.Serve(ln))
}
