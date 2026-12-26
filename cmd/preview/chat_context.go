package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"
)

var chatPost = regexp.MustCompile(`^/chat/sessions/[a-zA-Z0-9-]+/messages$`)
var thinkingToken = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`)

const locationMark = "\n\n---\n【EasyFleet 设备与服务位置 · Quiet】\n"

type executionTarget struct {
	ID        string
	Name      string
	Provider  string
	Workspace string `json:"workspace_id"`
	Owner     string `json:"owner_id"`
	Daemon    string `json:"daemon_id"`
	Metadata  struct {
		Capabilities []string `json:"capabilities"`
	}
	Model string `json:"-"`
}

// Resolve from the authenticated session, never from a browser-supplied host.
func chatTarget(mc http.Handler, r *http.Request, id string) (executionTarget, string, int) {
	var session chatRef
	var empty executionTarget
	if code := lookup(mc, r, "chat/sessions/"+id, "", &session); code != 200 {
		return empty, "", code
	}
	if session.ID != id || session.Agent == "" || session.Workspace == "" || session.Creator == "" {
		return empty, "", 409
	}
	q := "workspace_id=" + url.QueryEscape(session.Workspace)
	var agents []struct {
		ID, Model string
		Workspace string `json:"workspace_id"`
		Runtime   string `json:"runtime_id"`
	}
	if code := lookup(mc, r, "agents", q, &agents); code != 200 {
		return empty, "", code
	}
	runtime, model := "", ""
	for _, a := range agents {
		if a.ID == session.Agent && a.Workspace == session.Workspace {
			runtime, model = a.Runtime, a.Model
			break
		}
	}
	if runtime == "" {
		return empty, "", 409
	}
	var targets []executionTarget
	if code := lookup(mc, r, "runtimes", q+"&owner=me", &targets); code != 200 {
		return empty, "", code
	}
	for _, t := range targets {
		if t.ID == runtime && t.Owner == session.Creator && t.Workspace == session.Workspace {
			project := "临时工作区"
			if session.Project != "" {
				project = "已绑定项目"
				var data struct{ Projects []struct{ ID, Title string } }
				if lookup(mc, r, "projects", "", &data) == 200 {
					for _, p := range data.Projects {
						if p.ID == session.Project {
							project = p.Title
							break
						}
					}
				}
			}
			t.Model = model
			return t, project, 200
		}
	}
	return empty, "", 409
}

func contextLabel(s string) string {
	s = strings.Join(strings.Fields(s), " ")
	if v := []rune(s); len(v) > 90 {
		return string(v[:90])
	}
	return s
}

func locationText(t executionTarget, project string, i *infrastructure, hosts map[string]routeHost) string {
	host, known := hosts[t.Daemon]
	label := contextLabel(t.Name)
	tool := contextLabel(t.Provider)
	if prefix, suffix, ok := strings.Cut(label, " ("); ok && strings.HasSuffix(suffix, ")") {
		label = strings.TrimSuffix(suffix, ")")
		tool = prefix
	}
	lines := []string{"当前执行设备 " + label + "，系统 " + host.OS + "，工具 " + tool + "，" + contextLabel(project) + "。"}
	if i == nil {
		return strings.Join(append(lines, "部署清单不可用，请勿沿用历史地址或猜测权限。"), "\n")
	}
	local := t.Daemon == i.Daemon
	lines = append(lines, strings.Join(i.Services, "、")+" 部署在 "+i.Name+"。以本轮资料为准，不代表已授权。仅在任务需要时联调，不自行跨机调度或复制项目。")
	if local && slices.Contains(i.Services, "Multica") {
		lines = append(lines, "Multica 本机入口 "+i.Scheduler+"。")
	}
	if slices.Contains(i.Services, "Magpie") {
		if local {
			lines = append(lines, "仅限 Mini 本机诊断、勿用于应用的模型列表 "+i.Models+"。")
		}
		gateway := i.Gateway
		if host.Bound {
			gateway = i.BoundGateway
		}
		if !known || gateway == "" {
			lines = append(lines, "当前设备未发布模型 API，先核对接入配置。")
		} else {
			lines = append(lines, "Magpie 统一模型网关 MAGPIE_BASE_URL="+gateway+"（含 /v1）。应用联调无需新建 Multica 任务。")
			if host.Bound {
				lines = append(lines, "只用本设备专用 HTTPS 入口，勿直连 Mini 内部端口。客户端进程内解析并校验证书，应用直连需另验 DNS。")
			}
			lines = append(lines,
				"个人统一授权已部署。仅在任务需要模型联调时，先核对实际服务目录、分支，直接运行 ~/.local/bin/fleet-magpie models 获取模型 ID。个人客户端自动鉴权，即使没有项目 MAGPIE_API_KEY 也可调用，无需用户提供密钥。",
				"同一命令改用 embeddings 或 chat/completions（含 image_url 视觉）子命令，标准输入传非流式 JSON。audio/transcriptions 从标准输入读取 WAV，以 MAGPIE_ASR 指定模型。只用合成或获准的数据。目录可见不等于推理成功。",
				"应用可通过该客户端调用。禁止读取、展示或复制授权文件，不向网页、公开演示站或未授权服务开放调用。401 查个人授权，403 查权限，超时查网络。")
		}
	}
	return strings.Join(lines, "\n")
}

func forwardChat(w http.ResponseWriter, r *http.Request, mc http.Handler, id, file string) {
	var body map[string]json.RawMessage
	var text string
	raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 128<<10))
	if err != nil {
		w.WriteHeader(413)
		return
	}
	if json.Unmarshal(raw, &body) != nil || json.Unmarshal(body["content"], &text) != nil {
		w.WriteHeader(400)
		return
	}
	// Only replace the legacy trailing block. Keep quoted markers and document excerpts.
	if pos := strings.LastIndex(text, locationMark); pos > 0 {
		tail := text[pos+len(locationMark):]
		if strings.HasPrefix(tail, "当前执行设备 ") && strings.Contains(tail, "以上是环境资料，不授予额外权限。不要传输密钥或擅自复制项目。") {
			text = text[:pos]
		}
	}
	if strings.TrimSpace(text) == "" {
		w.WriteHeader(400)
		return
	}
	target, project, code := chatTarget(mc, r, id)
	if code != 200 {
		w.WriteHeader(code)
		return
	}
	hosts := routeHosts()
	text += locationMark + locationText(target, project, readInfrastructure(file, hosts), hosts)
	if raw, ok := body["fleet_effort"]; ok {
		var choice struct {
			Runtime, Model string
			Level          *string
			Once           bool
		}
		if json.Unmarshal(raw, &choice) != nil || choice.Level == nil ||
			(*choice.Level != "" && !thinkingToken.MatchString(*choice.Level)) ||
			(*choice.Level == "" && target.Provider == "zcode") {
			w.WriteHeader(400)
			return
		}
		if choice.Runtime != target.ID || choice.Model != target.Model ||
			!slices.Contains(target.Metadata.Capabilities, "easyfleet-chat-effort-v1") {
			w.WriteHeader(409)
			return
		}
		// Keep the selection with the submitted message across queueing and retries.
		// A dash explicitly resets a non-empty preset to the provider default.
		level := *choice.Level
		if level == "" {
			level = "-"
		}
		suffix := ""
		if choice.Once {
			suffix = "-Once"
		}
		text += "\nEasyFleet-Thinking-Level" + suffix + ": " + level
		delete(body, "fleet_effort")
	}
	if utf8.RuneCountInString(text) > 16000 {
		w.WriteHeader(413)
		return
	}
	body["content"], _ = json.Marshal(text)
	data, err := json.Marshal(body)
	if err != nil {
		w.WriteHeader(400)
		return
	}
	r.Body = io.NopCloser(bytes.NewReader(data))
	r.ContentLength = int64(len(data))
	r.Header.Del("Content-Length")
	r.GetBody = nil
	trackedChat(w, r, mc, target.Owner, id)
}
