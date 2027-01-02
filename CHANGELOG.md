# 更新记录

## 未发布

- 新增 [EasyFleet 独立任务工作台](docs/native-scheduler.md)，支持持久队列、设备并发配额、事件补读、取消和断线核对。旧工作台可按项目停收新对话和消息。
- 新增[本机 EasyFleet Agent](docs/easyfleet-agent.md)，可直接调用 Codex、Pi 或 Antigravity 并行处理最多四个会话，逐行输出进度并保存 LayerFS 检查点。工作台沿用 Multica 调度。
- 私网工作台可为指定设备和项目启用 [LayerFS 并行开发](docs/layerfs.md)。内置 Codex、Pi 和 Antigravity 可按项目启用，一次最多创建四个独立会话，支持原生挂载和目录导出。
- 工作台支持查看分支进度、检查点和变更项数，可为单个或多个检查点生成设备端试合并命令。发布 LayerFS 基线需要人工确认，Git 仓库保持原样。
- 升级已配置的设备前请核对[执行方式](docs/layerfs.md#哪些任务走-layerfs)。匹配项目的隔离任务优先使用 LayerFS，原有 Git 工作树绑定保留。

## v0.1.1 (2026-12-19)

- **macOS 签名公证 Universal `.dmg`**：新增 `EasyFleet.app` 打包脚本（`deploy/build_dmg.sh`）与 CI 自动签名公证流水线，支持 Apple Silicon 与 Intel 双架构，双击自动启动本地工作台并打开浏览器（支持单实例复用）。

## v0.1.0 (2026-12-19)

- **10 秒零依赖本机体验模式**：新增 `easyfleet --local` 与 `--demo` 模式，纯 Go 零依赖采集 macOS / Linux 实时主机资源并内置内存态工作台，免配 Tailscale / Multica / Bield 即可体验。
- **单文件自包含内嵌资源**：新增 `web/embed.go`，`easyfleet` 与 `easyfleet-workbench` 均支持无外部目录独立运行。
- **自动发版与一键安装**：新增 `.github/workflows/release.yml`、`deploy/build_deb.sh`（Linux `.deb`）与 `deploy/install.sh`（`dl.hwj123hwj.asia` 一键安装）。
- **大文件分片上传与体验优化**：
  - 大于 512 KiB 的附件自动 512 KiB 分片顺序上传 + 单片重试 + 实时百分比进度 + 取消上传，彻底解决纯 DERP 弱网下传视频卡死/断连问题；
  - 修复发送附件中途切换会话导致消息被静默取消、留下空会话的问题（改为后台继续上传并提交）；
  - 输入框新增终端式 `↑ / ↓` 历史人工消息回溯。
