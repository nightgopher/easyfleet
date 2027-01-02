# EasyFleet

**Go 驱动的开源多设备 AI 工作台与只读监控看板，一台手机或电脑即可统一指挥 Mac 与 Linux 服务器上的 Agent。**

官网：[hwj123hwj.asia/easyfleet](https://hwj123hwj.asia/easyfleet/) | 发布页：[GitHub Releases](https://github.com/nightgopher/easyfleet/releases/latest) | 文档索引：[docs](docs/)

在浏览器或桌面打开同一个页面，即可查看分散在私网里的 Mac、Linux 服务器实时资源状态，在同一段对话里自由切换 Agent（EasyAgent / Claude Code / Codex / Pi / ZCode）与模型，并通过 `/handoff` 跨设备无缝交接任务。单二进制零外部依赖，支持 `--local` 10 秒本机免依赖体验，也支持完整的 Tailscale + Multica 私网部署。

## 能做什么

- **10 秒零依赖本机体验（`--local` / `--demo`）**：无需提前部署 Tailscale、Multica 或 Bield，单二进制自动采集本机实时 CPU / 内存 / 磁盘并启动内置工作台，快速体验核心交互。
- **同一段对话里跨设备交接（`/handoff`）**：一轮结束后点「交接」或输入 `/handoff`，核对可编辑 Markdown 摘要即可切到另一台机器继续；临时查询别的主机用 `@ 仅本条`，不修改默认设备。
- **同设备自由切换 Agent 与模型**：在同一台机器上按需切换 EasyAgent、Claude Code、Codex、Pi 等在线工具和模型。工作台与执行端[同步升级](docs/deployment.md#在原会话调整思考强度)后，只调思考强度会沿用原会话。
- **独立任务工作台** 用 [EasyFleet Server](docs/native-scheduler.md) 在本机管理项目任务、并行额度、进度、取消和续跑，无需 Multica 账号。
- **同设备并行开发（可选）** 在私网工作台用 [LayerFS](docs/layerfs.md) 一次创建最多四个会话，可选已配置的 Codex、Pi 和 Antigravity。各会话从同一个项目的基础快照分叉，分别保存检查点，可在独立审查分支上试合并。需要配置执行端和项目，单机体验模式不包含此能力。
- **只读监控与诚实状态标示**：实时展示 macOS / Linux 的 CPU、内存与磁盘余量，明确区分网络在线、采集端可用与数据过期，不拿陈旧采样误导判断。
- **弱网稳定的大文件上传与快捷输入**：附件采用 512 KiB 分片顺序上传 + 单片重试 + 实时进度与取消，在纯 DERP 中继下也能稳定传完视频；输入框支持 `↑ / ↓` 翻看历史输入，发送中切换会话自动在后台完成提交。
- **多设备授权目录与隐私边界**：按设备白名单浏览授权项目目录，不读取整个主目录；支持手机扫码审批配对，SSH 访问、部署账号与模型授权各自独立管理。
- **知识库阅读与会议专家（可选）**：支持从 Quiet.md 私有知识库按需引用资料、阅读检索，以及在常驻主机接入飞书会议转写与纪要整理。

## 安装发行版

### macOS（签名公证 Universal `.dmg`）

从 [GitHub Releases](https://github.com/nightgopher/easyfleet/releases/latest) 或国内加速入口直接下载通用安装包（同时支持 Apple Silicon 与 Intel，已通过 Apple Developer ID 签名与公证）：

- [EasyFleet_0.1.1_universal.dmg](https://dl.hwj123hwj.asia/dl/easyfleet/v0.1.1/EasyFleet_0.1.1_universal.dmg)

拖入 `Applications` 后双击即可在 `http://127.0.0.1:17408` 启动本地体验模式并自动打开浏览器。

### 一键命令行安装（macOS / Linux）

```bash
curl -fsSL https://dl.hwj123hwj.asia/dl/easyfleet/install.sh | bash
easyfleet --local
# 打开 http://127.0.0.1:8080（如需带示例多机节点，使用 easyfleet --demo）
```

安装脚本自动识别系统与架构，校验 `SHA256SUMS.txt`，免 `sudo` 装入 `~/.local/bin`。

### Debian / Ubuntu 服务端安装包（`.deb`）

内置 `easyfleet`、`easyfleet-workbench`、`bridge.js` 与 `systemd` 单元模板：

```bash
curl -fsSL -o easyfleet.deb https://dl.hwj123hwj.asia/dl/easyfleet/v0.1.1/easyfleet_0.1.1_amd64.deb
sudo dpkg -i easyfleet.deb
easyfleet --local
```

ARM64 机器请下载 `easyfleet_0.1.1_arm64.deb`；完整私网生产部署见 [部署与回滚手册](docs/deployment.md)。

## 从源码开始

需要 Go 1.24+（零第三方 Go 依赖，前端静态资源已内嵌进二进制）：

```bash
git clone https://github.com/nightgopher/easyfleet.git
cd easyfleet
go test -race ./... && node --test tests/*.test.cjs
go build -trimpath -o easyfleet .
./easyfleet --local
```

构建完整私网工作台网关：

```bash
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -o easyfleet-workbench ./cmd/preview
```

## 文档

| 需要做什么 | 文档 |
| --- | --- |
| 浏览全部文档目录 | [文档索引](docs/README.md) |
| 生产私网部署、反代、回滚与功能验收 | [部署与回滚手册](docs/deployment.md) |
| 接入 Linux 服务器（采样、SSH 与访问控制） | [Linux 服务器接入指南](docs/linux-onboarding.md) |
| 新设备邀请、手机审批配对与 Mac 接入助手 | [设备接入与审批](docs/device-enrollment.md) |
| 分叉对话、委派 Issue 与汇总进度 | [项目工作台](docs/project-workbench.md) |
| 配置 LayerFS、试合并与恢复 | [LayerFS 并行开发指南](docs/layerfs.md) |
| 在本机独立执行并续跑 Codex、Pi、Antigravity 任务 | [EasyFleet Agent](docs/easyfleet-agent.md) |
| 理解当前调度链路和独立执行端规划 | [执行架构](docs/execution-architecture.md) |
| 打 tag、CI 自动发版、`.deb` 与 macOS 公证 `.dmg` | [版本与发布](docs/RELEASING.md) · [更新记录](CHANGELOG.md) |
| 设计原则与交互约束 | [DESIGN.md](DESIGN.md) · [PRODUCT.md](PRODUCT.md) |
