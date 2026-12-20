# 更新记录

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
