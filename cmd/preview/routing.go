package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"time"
)

// Only values reconstructed from this vocabulary leave EasyFleet. The model
// never sees a prompt, a runtime ID, a path, or a set of candidate machines.
var vocabulary = strings.Fields("执行 运行 打开 查看 检查 生成 解释 总结 分析 介绍 整理 写作 文档 教程 博客 翻译 对比 编译 编写 代码 测试 启动 安装 签名 公证 录制 打包 构建 无需运行 不要执行 模拟器 苹果 应用 快捷指令 访达 钥匙串 性能 系统 内核 桌面 macos ios iphone linux xcode xcodebuild safari osascript xcrun launchctl codesign instruments spotlight sw_vers apt systemctl systemd journalctl cgroup lsmod ebpf dpkg modprobe proc sys docker python go swift rust node git npm")

type routeHost struct {
	OS      string `json:"os"`
	Bound   bool   `json:"bound"`
	Folders bool   `json:"folders"`
}
type inference struct {
	Platform   string  `json:"platform"`
	Confidence float64 `json:"confidence"`
	Fallback   string  `json:"fallback,omitempty"`
}

var decisionClient = &http.Client{Transport: &http.Transport{}, Timeout: 1200 * time.Millisecond, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
var slots = make(chan struct{}, 3)

func classify(ctx context.Context, client *http.Client, endpoint, key, state string) inference {
	failed := inference{Fallback: "unavailable"}
	if endpoint == "" || key == "" {
		return failed
	}
	payload, _ := json.Marshal(map[string]any{"model": "ea-jev/jev-1.13-free", "state": state, "questions": map[string]any{"platform": map[string]any{
		"type": "choice", "instructions": "根据任务关键词判断执行所需宿主系统。仅撰写、讲解和分析文档不要求目标系统。", "criteria": map[string]string{"mac": "必须使用 macOS 或苹果专属工具", "linux": "需要 Linux 或其专属工具", "any": "不限操作系统"}}}})
	req, err := http.NewRequestWithContext(ctx, "POST", endpoint, bytes.NewReader(payload))
	if err != nil {
		return failed
	}
	req.Header.Set("Authorization", "Bearer "+key)
	req.Header.Set("Content-Type", "application/json")
	res, err := client.Do(req)
	if err != nil {
		return failed
	}
	defer res.Body.Close()
	var v struct {
		Answers struct {
			Platform struct {
				Type, Choice string
				Confidence   *float64
			}
		}
	}
	if res.StatusCode != 200 || json.NewDecoder(io.LimitReader(res.Body, 32768)).Decode(&v) != nil {
		return failed
	}
	a := v.Answers.Platform
	if a.Type != "choice" || a.Confidence == nil || *a.Confidence > 1 || *a.Confidence < 0 || (a.Choice != "mac" && a.Choice != "linux" && a.Choice != "any") {
		return failed
	}
	if *a.Confidence < 0.85 {
		return inference{Fallback: "uncertain"}
	}
	return inference{Platform: a.Choice, Confidence: *a.Confidence}
}

func routing(w http.ResponseWriter, r *http.Request, mc http.Handler) {
	check := r.Clone(r.Context())
	check.Method = "GET"
	check.URL.Path = "/dispatch/me"
	check.URL.RawQuery = ""
	check.URL.RawPath = ""
	check.Body = http.NoBody
	check.ContentLength = 0
	check.Header.Del("Content-Length")
	out := httptest.NewRecorder()
	mc.ServeHTTP(out, check)
	var user struct{ ID string }
	if out.Code != 200 || json.Unmarshal(out.Body.Bytes(), &user) != nil || user.ID == "" {
		w.WriteHeader(401)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	if r.Method == "GET" {
		hosts := routeHosts()
		json.NewEncoder(w).Encode(map[string]any{"orcaText": r.Host == "fleet-integration" && os.Getenv("FLEET_ORCA_ROUTES") != "", "serverContext": r.Host == "fleet-integration", "turnEffort": r.Host == "fleet-integration", "hosts": hosts, "terms": vocabulary, "infrastructure": readInfrastructure("infrastructure.json", hosts)})
		return
	}
	var in struct {
		Tags []int `json:"tags"`
	}
	d := json.NewDecoder(io.LimitReader(r.Body, 1024))
	d.DisallowUnknownFields()
	if d.Decode(&in) != nil || len(in.Tags) == 0 || len(in.Tags) > 24 {
		w.WriteHeader(400)
		return
	}
	words := []string{}
	for _, i := range in.Tags {
		if i < 0 || i >= len(vocabulary) {
			w.WriteHeader(400)
			return
		}
		words = append(words, vocabulary[i])
	}
	select {
	case slots <- struct{}{}:
		defer func() { <-slots }()
	default:
		json.NewEncoder(w).Encode(inference{Fallback: "busy"})
		return
	}
	key, _ := os.ReadFile(os.Getenv("FLEET_ROUTER_KEY_FILE"))
	json.NewEncoder(w).Encode(classify(r.Context(), decisionClient, os.Getenv("FLEET_ROUTER_URL"), strings.TrimSpace(string(key)), strings.Join(words, " ")))
}

func routeHosts() map[string]routeHost {
	hosts := map[string]routeHost{}
	for _, pair := range strings.Split(os.Getenv("FLEET_HOSTS"), ",") {
		id, osName, _ := strings.Cut(pair, "=")
		if id != "" && (osName == "mac" || osName == "linux") {
			hosts[id] = routeHost{OS: osName, Bound: id == *directoryDaemon, Folders: folderTarget(id) != "" && len(locations[id]) > 0}
		}
	}
	return hosts
}
