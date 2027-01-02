# 版本与发布

EasyFleet 使用 GitHub Actions（[release.yml](../.github/workflows/release.yml)）在推送 `v*` tag 时自动构建、签名、公证并发布所有平台产物。

## 发布产物

每次发布包含以下资产并附带 `SHA256SUMS.txt`：

- **macOS Universal `.dmg`**（`EasyFleet_<ver>_universal.dmg`）：通过 `lipo` 合并 `arm64` + `amd64`，使用 Apple Developer ID 签名（Hardened Runtime + Timestamp）并完成 `notarytool` 公证与 `stapler` 装订。
- **Linux `.deb`**（`easyfleet_<ver>_{amd64,arm64}.deb`）：由 [deploy/build_deb.sh](../deploy/build_deb.sh) 构建，包含 `/usr/local/bin/easyfleet`、`/usr/local/bin/easyfleet-workbench`、`bridge.js`、systemd 单元与环境示例。
- **跨平台压缩包**（`easyfleet_<ver>_{darwin,linux}_{arm64,amd64}.tar.gz`）：包含监控端、旧工作台网关、独立服务 `easyfleet-server` 和执行器 `easyfleet-agent`。独立服务内嵌本机工作台，使用方法见[独立调度指南](native-scheduler.md)。
- **一键安装脚本**（`install.sh`）：同时通过 `https://dl.hwj123hwj.asia/dl/easyfleet/install.sh` 分发。

## 所需 GitHub Secrets（macOS 签名与公证）

在仓库 `Settings → Secrets and variables → Actions` 配置以下 5 项（缺失证书时工作流自动降级为未签名 DMG，仅用于验证）：

| Secret | 说明 |
| --- | --- |
| `MACOS_CERTIFICATE` | Apple Developer ID Application 证书 `.p12` 的 Base64 |
| `MACOS_CERTIFICATE_PASSWORD` | `.p12` 导出密码 |
| `APPLE_ID` | Apple Developer 账号邮箱 |
| `APPLE_APP_SPECIFIC_PASSWORD` | 在 account.apple.com 生成的 App 专用密码 |
| `APPLE_TEAM_ID` | Apple Developer Team ID |

## 发版步骤

1. 确认本地测试全部通过：
   ```bash
   go test -race ./... && node --test tests/*.test.cjs
   ```
2. 更新 `CHANGELOG.md`（如有需要），提交并推送 `main`。
3. 打 tag 并推送：
   ```bash
   git tag -a v0.1.2 -m "EasyFleet v0.1.2"
   git push origin v0.1.2
   ```
4. 等待 GitHub Actions `Release` 工作流全部变绿，检查 GitHub Releases 资产与 `https://dl.hwj123hwj.asia/dl/easyfleet/v0.1.2/...` 跳转正常。
5. 若官网 `/easyfleet/` 有固定版本号直链，同步更新版本号。
