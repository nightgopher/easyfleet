# EasyFleet 私网部署与回滚

2026-12-14 · Mini 上的正式工作台

## 服务边界

- 原 easyfleet 服务继续处理监控和巡检。新 easyfleet-workbench 用户服务从 Unix 套接字提供网页和调度桥接。浏览器通过同一私网中的 Multica 域名登录，工作区标识为 `easyfleet`。两个域名均需能直连。
- 设备监控与执行工具分别发现。只给登记在 Multica 的在线执行端派发任务。工具已连接时仍可能需要登录或配置模型。
- 浏览时只列授权位置的可见子目录，不跟随符号链接。匹配时在目标设备本地比对 Git 指纹，返回候选目录。核对版本时返回分支、提交和改动状态。准备克隆时只返回允许站点的规范 HTTPS 地址，拒绝含用户凭据的 URL。此限制仅适用于目录选择器，执行工具的读写权限由其自身配置决定。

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


## 多设备项目关联

更新工作台时，同步更新已登记的远端 deploy/directories.py 并重启对应的目录助手。旧助手仍可浏览，但不能核对版本。目录助手的可用性与是否允许临时工作区自动派发分别通过 folders 和 bound 标记。

在项目空间为私有项目打开「设备目录」。匹配同路径只尝试第一台已关联设备在授权目录下的相对位置。其他位置使用「选择目录」。确认关联只添加 Multica 的 local_directory 资源，一台设备最多一个。不同仓库禁止关联，无法证明相同的普通目录需要手选。独立工作树暂不支持跨设备核对。

自动派发到有多个目录的项目要求各设备可核对、仓库和版本一致且工作区干净。手动交接发现版本差异或未提交改动需确认，发送前重新检查。状态检查只比较 Git 返回的标记，无法区分两次不同的未提交编辑。不会自动拉取、复制或覆盖文件。

### EasyAgent 执行端

监控服务只读取 Bield 与旧 runs.json，不再依赖 EasyAgent 环境文件。升级时同时替换监控二进制、工作台和静态文件，保留旧归档。新任务都在 Multica 的私有会话中执行。

在每台已授权的设备上安装 Python 3、Multica daemon 和 ~/.easyagent/bin/easyagent。适配器使用设备本地 ~/.config/easyagent/core.env 中配置的 OpenAI 兼容服务及 EA_MODEL（供应商/模型），或已安装的 ~/.local/bin/ea-fleet run mini 启动器。模型列表只发布该设备已配置的一个模型。使用各自的授权，勿复制其他设备的凭据。

```sh
install -m 700 deploy/easyagent-multica ~/.local/bin/easyagent-multica
multica --profile easyfleet runtime profile create --runtime-type pi --display-name EasyAgent --command-name easyagent-multica
```

每台设备注册一次，工作区内重名时追加「 · 设备别名」。名称用于展示，实际派发使用 runtime ID。自定义运行时采用 Pi 的 JSON/RPC 通信格式，实际执行 EasyAgent 的 run 模式，不自动批准工具，也不支持运行中插话。CLI 通过命令行参数接收提示，只在可信单用户设备启用。适配器把任务目录传给 EA_WORKSPACE，单独存储会话，不把 Multica 任务凭据转交 CLI。保留 ~/.multica/pi-sessions 的会话引用与 ~/.local/share/easyfleet/agent-sessions 中的对应数据。验收时分别测试模型发现、两轮续聊和跨设备交接。

## 项目副本和目录助手验收

工作台按运行端上报的工具过滤新任务，仅展示 EasyAgent、Claude Code、Codex、Pi、ZCode、Antigravity。历史会话仍按原运行端标注。工具注册数按设备累计，不代表模型登录成功。

- 新建私有项目时选择首个仓库。在新对话切到第二台设备，检查草稿保留。已有关联直接复用，未关联时自动查找授权根目录下的普通 Git 副本。现有会话在交接面板点「匹配仓库」。唯一、同分支、同提交且工作区干净时自动关联，其余情况需确认差异或手动选目录。来源不可用时停止。不会自动 pull 或覆盖已有目录。
- 查无副本后显示克隆地址和路径。使用目标机 Git 凭据，默认克隆远端默认分支，不含子模块和 LFS 大文件。默认仅允许 GitHub 和 GitLab.com 的 HTTPS 地址。升级前在源设备和目标设备的 ~/.config/easyfleet/git-hosts 中分别添加需要保留的自建 Git 站点，每行一个完整域名，不带协议、端口或路径。修改后重启对应的目录助手，超时 32 秒。未登录时在目标机单独配置只读权限。不要把个人令牌写入仓库地址或助手配置。
- 可选离线模式由设备所有者通过独立可信通道预置 Git 包。用 git bundle create 输出当前分支和 HEAD，将文件放到目标用户 ~/.local/share/easyfleet/inbox/ 下，文件名为仓库指纹、短横线、完整 HEAD 和 .bundle 后缀。只放可信内容，设备端核对 HEAD 并把 origin 设回源仓库。成功后尝试删除包。此过程不向工作台上传仓库或凭据。
- 自动推荐遇到多副本有改动时，应提供手动选择，不自动派发。验收时用无文件操作的测试消息往返一次，检查工作目录、交接摘要、刷新后消息数和是否重复发送。
- macOS 助手在系统 DNS 无法解析私网域名时可选用 deploy/peer_resolver.py。把脚本放在设备的助手目录。备份目录与采样两个 LaunchAgent 的 plist，在原 Python 参数 -I -B 后、原脚本路径前插入包装脚本绝对路径及已核实的私网地址。保留原 HTTPS 地址和其余参数。仅当对应主机的 17443 解析失败时回退，保留主机名证书校验。逐个重新加载并验证目录浏览和连续采样。回滚时恢复备份 plist，重新加载对应助手。Mini 地址变更时同步更新两处回退地址。

## 可选的私网构建与聊天资源

需要固定调度端私网地址时，在目标平台运行以下命令。构建脚本核对上游版本并通过 Go overlay 编译，保留 HTTPS 主机名和证书校验。仅替换指定域名的 17443 连接。

```sh
python3 deploy/build_multica_peer.py "$MULTICA_SERVER_DIR" "$OUTPUT" "$MULTICA_HOST" "$PEER_IP"
```

聊天资源已随仓库提供。需要更新依赖时，在 tools/format 运行 `npm ci --ignore-scripts && node build.cjs`，将两个压缩脚本和许可文件一起发布。已有网关升级时对照 deploy/gateway.py 更新工作台静态文件规则，放行 rich.js、format.min.js、diagram.min.js 和 format.LICENSE.txt。检查 Nginx 配置并重载，验收历史会话中的标题、图表和放大操作。
