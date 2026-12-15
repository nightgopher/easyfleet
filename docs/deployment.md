# EasyFleet 私网部署与回滚

2026-12-14 · Mini 上的正式工作台

## 服务边界

- 原 easyfleet 服务继续处理监控和巡检。新 easyfleet-workbench 用户服务从 Unix 套接字提供网页和调度桥接。浏览器通过同一私网中的 Multica 域名登录，工作区标识为 `easyfleet`。两个域名均需能直连。
- 设备监控与执行工具分别发现。只给登记在 Multica 的在线执行端派发任务。工具已连接时仍可能需要登录或配置模型。
- 远端目录助手只列授权位置的可见子目录，不跟随符号链接，不读取文件内容。当前配置为单台执行端的 Projects。此限制仅适用于目录选择器，执行工具的读写权限由其自身配置决定。

## 发布

1. 运行 `go test -race ./...` 和 `node --test tests/*.test.cjs`。用 `GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -o workbench ./cmd/preview` 构建 Mini 版本。
2. 备份当前版本，将二进制、web 和 deploy/bridge.js 按原结构放入 Mini 的 `~/easyfleet/workbench`。核对校验和，替换运行中的二进制时使用同文件系统重命名。保留原监控进程。
3. 首次安装时，配置 `~/easyfleet/workbench.env` 中的 UI_ORIGIN、API_ORIGIN（完整 HTTPS 来源，无尾斜杠）、DIRECTORY_DAEMON（执行端 ID）、DIRECTORY_ROOT（执行端 ID=Projects）。确认网关已挂载 socket 目录且有权限连接，安装 deploy/easyfleet-workbench.service 到用户 systemd，启用用户驻留和开机启动。
4. 首次接入网关时，备份原配置。仅在现有私网监听和专属执行端访问限制已生效时运行 `python3 deploy/gateway.py 原配置 工作台域名 调度域名 私网监听地址 > 候选配置`。审查差异。单文件挂载需原位写回，再在网关 Compose 目录运行 `docker compose exec -T gateway nginx -t`，通过后执行 `docker compose exec -T gateway nginx -s reload`。
5. 目录助手由执行端登录用户的 LaunchAgent 启动。将 deploy/directories.py 放入 `~/.local/share/easyfleet/`，替换 deploy/directory.plist 的 __HOME__ 和 __URL__（专用私网 HTTPS 来源，端口 17443），作为 asia.easyfleet.directories.plist 装入用户 LaunchAgents。执行端需要在线且该用户已登录。
6. 更新时执行 `systemctl --user restart easyfleet-workbench`。检查首页、历史会话、模型、目录浏览、监控和未登录提示。避免重发结果未知的任务。

## 回滚

仅版本异常时，恢复匹配的二进制和网页备份并重启工作台。完整撤回时，先比对当前网关与 nginx.conf.before-workbench，保留其他后续修改，原位撤回工作台相关路由。检查 nginx 配置并重载，验证旧首页及监控后再执行 `systemctl --user disable --now easyfleet-workbench`。在执行端登录用户下使用 `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/asia.easyfleet.directories.plist` 并将该 plist 移出 LaunchAgents。保留 Multica 数据与原监控服务。

## 智能调度

在工作台服务的环境文件中设置以下三项，重启 easyfleet-workbench。只配置已核对过归属的执行端。配置缺失时仍可手动指定。

- `FLEET_HOSTS` 采用逗号分隔的 `执行端ID=linux,执行端ID=mac`。当前部署的目录助手设备由 DIRECTORY_DAEMON 标识，只允许绑定该执行端的项目自动使用它。变更公司设备时同时更新两个配置。新设备未经归类只能手动使用。
- `FLEET_ROUTER_URL` 指向 Mini 自己的 Magpie System One 端点。只使用免费模型 ea-jev/jev-1.13-free，调用限时 1.2 秒。
- `FLEET_ROUTER_KEY_FILE` 指向服务用户可读的网关授权文件。密钥不进入网页。

新对话默认智能调度。极速调度只走规则。智能调度在规则不能确定平台时咨询 Jev。Jev 调度对提取到关键词的任务优先咨询 Jev。没有词表匹配、响应异常或置信度低于 85% 时使用规则，明确的系统约束优先。外部分类只收到固定词表中的词，任务派发后所选工具仍需接收原始任务。实验结果见 experiments/routing，线上采用关键词，实验准确率不能直接套用。

首次点击推荐设备，检查工具、显式模型、项目与设备范围，同类候选按 CPU 和内存平均使用率排序，缺少指标按 50 计，通用任务给 Linux 主机 15 分偏好。未明确指定模型时沿用执行端默认配置，无法提前保证上游账号可用。确认时重新检查运行时、目录和显式模型。推荐不再有效时停止。切换为具体设备可手动发送。已有会话沿用原绑定。调度记录按工作区和账号保存在当前浏览器，最多 30 条，不保存原始输入。

本次升级前副本位于 Mini 的 ~/easyfleet/before-routing。回退时核对后续变更，恢复工作台二进制、web/dispatch.js、web/dispatch.css 和 workbench.env，再重启工作台并刷新网页。


## 会话交接数据

工作台在运行用户的系统配置目录下使用 `easyfleet/threads/` 保存会话 ID 关联和默认执行会话。Linux 默认位置为 `~/.config/easyfleet/threads/`。备份和迁移时保留此目录和访问权限。预览和正式网关按访问主机隔离。消息内容由 Multica 保存，附带发送的 Markdown 摘要也是消息的一部分。

升级时一起更新工作台二进制和前端资源。在测试项目中从一台设备交接到另一台，再切回第一台，刷新页面验证消息时间线、默认设备和原会话都能恢复。
