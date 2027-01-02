# EasyFleet 私网部署与回滚

2026-12-14 · Mini 上的正式工作台

[独立任务调度](native-scheduler.md)可在本机运行。[原看板切换与回退](native-scheduler.md#原看板切换与回退)说明同机部署、项目白名单及用户服务。仅设置 `FLEET_NATIVE_PROJECTS` 会暂停这些项目的旧入口写入。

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

省略最后两个参数时沿用系统网络。使用代理的终端应将 Multica 私网域名加入 NO_PROXY 和 no_proxy。同步更新守护进程和命令行使用的二进制，确认没有运行和排队任务后再重启。用对应 profile 验证 workspace list 和 issue list。升级上游版本时需重新核对补丁。

**ZCode 使用本机 Magpie 自动路由时的排查**

执行工具仍是 ZCode。选择 `magpie/auto/…` 后，模型请求可能依次尝试多个供应渠道。执行端在收到 `model_request_failed` 时，会从执行用户的 `~/.config/magpie/routing/YYYY-MM-DD.jsonl` 读取文件末尾最多 1 MiB，跨午夜时也检查前一天。只有工具、会话、路由组、本轮时间和末次错误全部匹配才把各渠道的失败原因按首次出现顺序展示。重复项合并，提示只使用预设文案和 HTTP 状态码。没有匹配记录时保留原错误。此功能仅限 EasyFleet 私聊，不改重试、失败分类或续聊策略，也不会更新历史消息。

在执行设备上用 `magpie groups` 核对成员，`magpie group auto skip` 查看已排除的供应商。要排除 WorkBuddy，把 `workbuddy` 连同原有排除项一起传给 `magpie group auto skip`。这只影响自动发现的组，手动渠道保留。只剩一个供应商的自动组会消失，已有会话需改选对应的直连模型。恢复时重新传入之前的列表，原列表为空才使用 `magpie group auto skip none`。

切换网络时，检查执行端、本机 Magpie 和独立供应商适配器各自的启动环境。分别设置 HTTPS 代理并让本机与私网地址直连。macOS 上 Multica 会在启动时刷新自己管理的登录项。需要自定义环境时，使用独立管理的 LaunchAgent，并在重启服务后复核磁盘配置、实际进程环境和模型请求。

两个构建都通过 `easyfleet-directory-v1` 声明调度能力。只更新 EasyFleet 工作区，项目与设备的目录绑定不变。

- 可选的 [LayerFS 并行工作区](layerfs.md) 支持内置 Codex、Pi 和 Antigravity。默认关闭，需单独配置设备和项目。Pi 与 Antigravity 还需[配置工具目录和系统写入限制](layerfs.md#为项目启用-pi-和反重力)。匹配后，项目对话的分叉、工作台 Issue 委派及隔离任务直接用 LayerFS 分支，跳过 Git 工作树。
- 原目录写任务继续互斥。等待时，聊天和执行详情使用占用任务的完整 ID 查询经授权的进度，只展示任务编号、工具名和次数。旧版只显示短编号，不用短编号猜测具体任务。
- 未启用上述 LayerFS 路由时，Git 项目中的发布、下载和验收请求按消息开头或 Issue 标题识别。也可以在「本条执行方式」中选「独立工作树」或输入 `/isolated 任务`。创建快照时短暂加锁，执行时使用 Multica 的独立工作树，分支需要单独检查和合并。非 Git 目录默认继续串行，显式请求独立工作树时准备失败会停止。
- 内置 Codex 可选「只读提问」或输入 `/ask 问题`。以「只读查看」「只读分析」等明确指令开头的提问也会使用该模式。原目录的辅助文件放到独立临时目录，Codex 本轮使用只读沙箱、关闭命令网络和提权。已启用并行的 Pi 和 Antigravity 也可显式选择「只读提问」或输入 `/ask 问题`。它们仅在临时目录与指定工具状态位置写入，网络权限需单独管理。读取的是正在变化的文件。普通提问不按问号推断权限。同一会话仍按顺序执行，要并行请在同一项目另开对话。

先备份执行端，按平台构建并验证空闲后切换版本。检查运行时上报能力，再更新工作台的 `web/dispatch.js`。使用 `node tests/directory.browser.cjs` 验证占用进度、旧版兼容、恢复执行和排队。回退时先撤下页面入口，待使用新模式的任务及队列清空后再还原执行端。

单会话执行时按 Enter 加入服务端队列。编辑会把待执行消息取回输入框，重新发送后入队。立即补充仅在执行端支持时显示。验收时检查刷新后队列、优先顺序、移除、自动接续和停止本轮。队列操作需同步部署工作台网关与网页。

聊天资源已随仓库提供。需要更新依赖时，在 tools/format 运行 `npm ci --ignore-scripts && node build.cjs`，将两个压缩脚本和许可文件一起发布。已有网关升级时对照 deploy/gateway.py 更新工作台静态文件规则，放行 rich.js、format.min.js、diagram.min.js 和 format.LICENSE.txt。检查 Nginx 配置并重载，验收历史会话中的标题、图表和放大操作。

## 产品 Agent（Pi）

使用单独的 Multica Pi 运行时。执行端需要 Pi、已配置的模型及能在 daemon 的 PATH 中找到的 ~/.local/bin。每台执行设备安装一次，重复更新时只需替换角色和启动器。

```sh
mkdir -p ~/.local/bin ~/.local/share/easyfleet/product
install -m 600 agents/product/AGENTS.md ~/.local/share/easyfleet/product/AGENTS.md
install -m 700 deploy/fleet-product ~/.local/bin/fleet-product
multica --profile easyfleet runtime profile create --runtime-type pi --command-name fleet-product --display-name 'Fleet Product'
```

其他设备重名时使用「Fleet Product · 设备别名」。在「智能对话」选项目，点「梳理需求」，核对设备和模型后发送。该入口保留现有草稿。Pi 本身关闭文件和命令工具。工作台按私有项目加载已选的 Quiet 资料及项目补充说明。可设置执行端环境变量 FLEET_PRODUCT_MODEL 作为默认模型，显式选择优先。需要延续决定时重开原会话。请用户确认需求卡后再通过现有交接功能切换到开发工具，发送前检查摘要和目标设备的项目副本。

### 关联 Quiet 项目资料

需要在执行 Mac 安装 quiet CLI 和更新后的目录助手。工作台通过已配对的目录助手读取资料，仅限已登录的私有项目创建者和其在线设备。配置按项目 ID 分开保存在设备用户的 ~/.config/easyfleet/product 目录。无需逐份登记，已有 .sources.json 中的限定段落仍可用，只读摘录不允许直接回写。

在「Agent 配置」选择项目与设备，点「从 Quiet 选择文件夹或文档」。可按名称搜索，目录范围是该设备上 Quiet 已打开的库。勾选文件夹会展开为当下的文档清单（最多 6 份），更大的目录请进入后选取。保存前核对实际摘录。每次讨论重新读取，整篇文档超过 2400 字时仅附末尾 2400 字。资料和问题合计限 16000 字，保留在 Multica 历史并发给模型。取消勾选仅影响后续消息。临时工作区及普通工具不会自动加载。

在产品回复点击「整理决策」，编辑本次决定，明确选择已保存的目标文档。检查文末与待追加 Markdown，再点「确认写入 Quiet」。预览 5 分钟有效，设备助手重启或原文版本变化后需重新预览。写入使用 Quiet CLI 版本检查并读回核对，按项目及内容生成去重标记。关闭预览不会写入。产品 Agent 自身仍无写权限。

## 专家中心和会议服务（Mini）

- 专家中心 → 项目与 Quiet 资料 → 按需引用。新建专家默认开启，已有配置默认保留全量引用。先部署 experts.py 并重新加载会议服务，再更新网页。Multica 已绑定的会话沿用绑定时的配置，改动后从专家中心发起新会话。
- 长期偏好用于每轮都需要遵守的简短规则。项目事实保留在 Quiet 原文，经验可直接勾选 agent-lessons 中的笔记。专家配置只保存来源 ID，不复制知识库。Mini 对话和 Multica 专家请求仍可能在历史记录中保留已引用的内容。
- 浏览器从所选私有项目和设备读取最多六份预览（长文通常仅文末 2400 字），用当前问题的中文相邻字对和英文单词匹配标题与段落。每份最多一段，总计最多三段，每段最多 300 字。与长期偏好或其他命中段落相同的内容去重，手动引用同一 ID 优先。无匹配不附加，读取失败暂停发送。重要规则不要只放在按需摘录里。
- 普通开发对话、Skill 加载、会议自动纪要和知识库全文搜索不经过这一步。没有新增后台写入，也没有向量服务依赖。回归用合成数据运行 node --test tests/expert-recall.test.cjs、node tests/experts.browser.cjs 和 python3 -m unittest discover -s tests -p 'experts_test.py'。

- 在 `#roles` 新建或配置专家，在 `#agent` 选择专家。Mini 的 Pi 讨论不使用工具，续聊引用最近 20 条消息。配置和对话按用户保存在运行目录的 experts 下，备份时保留该目录。选择原生 Agent 时，工作台通过 Multica 建立独立会话，沿用对应工具的执行权限。
- 开启飞书参会的专家共用 easyagent 助手。粘贴邀请后需确认入会。

### 飞书消息助手

- 更新工作台二进制（静态文件白名单新增 `/inbox.js`）、`web/index.html`、`web/inbox.js`、`web/dispatch.js`、`web/dispatch.css`、`deploy/meeting_service.py` 和 `deploy/feishu_inbox.py`。复用 Mini 现有专家服务的私有套接字和配对所有者校验。一个运行目录绑定一位 Multica 用户。
- 以运行服务的用户准备专用的 lark-cli 配置，完成用户身份授权。需能核实本人、搜索本人消息、读取聊天上下文、以用户身份回复原消息。按公司授权范围选择可处理工作消息的 Pi 模型，使用 `lark-cli` 1.0.96 的命令格式。不要切换默认配置，不要用会议 bot 代替用户授权。若 EasyAgent 已为同一账号拟稿，先决定保留哪一路，避免重复提醒。
- 在 Mini 运行 `python3 -IB deploy/feishu_inbox.py --owner MULTICA_USER_ID --profile LARK_PROFILE --model APPROVED_PI_MODEL`，替换三个参数。Mini 复用已有的 EasyAgent 助手时使用 `--profile easyfleet-meeting`，追加 `--expect-app "EXPECTED_APP_NAME" --source recent`（替换为飞书中实际显示的应用名称），按应用名称和用户身份核对。显式指定用户身份读写，会议继续显式使用 bot 身份。脚本只核对身份并首次创建 `~/.local/share/easyfleet/meeting-runtime/inbox.json`，不保存令牌。确认没有正在进行的会议和整理任务后再重启专家服务与工作台。未配置时助手关闭。
- 进入 `#roles/inbox` 开启。每轮查询个人私聊及群内直接 @ 自己的消息，首次从开启时刻开始，重叠 3 分钟，按消息 ID 去重，重启最多补最近 24 小时。`recent` 模式无需 `search:message`，读取最近活跃的前 100 个会话，在连续两个会话没有窗口内消息时停止。本地排除机器人、普通群消息和 @ 全体，单会话每轮最多读 250 条，高流量或长时间离线可能漏消息。每条候选从最新 30 条中复核，支持纯文本、富文本和飞书 CLI 返回的卡片可见文字。卡片和富文本在发送前还会核对原始版本。私聊合并最多 4 条连续纯文本来信，群聊仅在直接提及本人时拟稿。超过 6000 字、附件、已回复或已变化的消息留给人工查看。检索模式的结果取决于飞书索引时延及用户授权。
- 对外发送均需本人在 EasyFleet 或绑定的飞书私聊卡片点击确认。发送前复核账号和消息，按原消息 ID 回复。结果不明先在飞书核对，禁止自动重发。暂停会丢弃待处理草稿。活动配置的本地状态文件 `inbox-*.json` 包含原文和回复，权限 0600，服务运行时自动清除约 24 小时前的记录。解绑或切换配置时先暂停、停服，按数据保留要求处理原配置和状态文件，不要将其打入日志或安装包。
- 离线验证使用 `python3 tests/feishu_inbox_test.py` 和 `node tests/inbox.browser.cjs`。回退需一起恢复工作台和专家服务文件。

#### Alice 常驻模式

- 工作台和飞书授权入口留在 Mini。Mini 专家服务检测到运行目录的 `alice.key` 时通过 `deploy/inbox_peer.py` 启动连接服务，不启动本地巡检。私网网关的 17443 Multica 站点增加 `deploy/inbox-peer.nginx`，仅 Alice 可以通过已校验主机名的 HTTPS 连接，转给用户私有的 `~/easyfleet/socket/inbox-peer.sock`。不要把该路由加在默认或公网站点。认证失败、断线或不确定的回复都不能自动代发。
- Alice 上 `~/Library/LaunchAgents/asia.easyfleet.inbox.plist` 由 `deploy/inbox.plist` 替换 `__HOME__` 安装，登录后运行 `~/.local/share/easyfleet/feishu-assistant/inbox_peer.py`。同目录需有 `feishu_inbox.py`、非令牌绑定信息 `inbox.json` 和两端一致的随机 `alice.key`（32 字节转十六进制，权限 0600）。独立的 `candidate.key` 仅在 Mini 生成和保存，用于核实消息来源。飞书用户令牌和应用密钥不复制。Alice 通过当地的 `~/.local/bin/fleet-magpie` 使用已授权的 EasyCode 模型。待处理和处理记录在 Alice 上保留约 24 小时。
- 首次迁移应先用模拟材料验证，旧端停止巡检后再交接时间游标。若有待处理或结果不明的发送，先核对再切换。不要同时运行两个巡检进程。通过工作台核对 `node=alice-mbp`、两轮同步时间递增及错误账号被拒绝。Alice 需要保持供电、登录和私网连接。若回退，先卸载 Alice 的 LaunchAgent，核对最后已处理消息和发送结果，在 Mini 恢复之前的部署和网关配置，确认没有双端巡检后再开启。
- 升级时，先确认当前模式与配置，保留两端绑定。不要将临时密钥或收件箱内容提交到仓库。测试使用 `python3 -B tests/inbox_peer_test.py`、`python3 -B tests/feishu_inbox_test.py` 和 `node tests/inbox.browser.cjs`。

#### 会话记忆和业务分流

- 外层网关也需允许 `/inbox.js`。若网关保留旧静态资源白名单，发布时在临时目录将 `web/inbox.js`、`web/desk.js`、`web/steward.js`、`web/alerts.js` 和 `web/dispatch.js` 按顺序用换行和分号分隔，拼成单个 `dispatch.js`，并在发布版首页移除前四个独立脚本标签。保留源码的拆分结构。检查 HTTPS 首页引用的所有脚本和跨域桥接文件，仅检查本机套接字会漏掉外层 404。
- Mini 可从工作台服务的环境配置中只取 `FLEET_ROUTER_URL` 和 `FLEET_ROUTER_KEY_FILE` 两行，保存到权限 0600 的 `~/.config/easyfleet/inbox-router.env`。在用户单元 `easyfleet-meetings.service.d/30-inbox.conf` 的 `[Service]` 下指定 `EnvironmentFile=%h/.config/easyfleet/inbox-router.env`，重载单元并在空闲时重启。分类器在清理子进程环境前只保留这两个设置。修改工作台路由地址或密钥路径时同步更新该文件。

- Mini 和 Alice 两端都要把 `inbox_work.py`、`inbox_history.py` 与 `feishu_inbox.py` 放在同一目录。升级前先暂停并确认没有发送中的消息。先更新 Mini 的专家服务、工作台和网关，再更新 Alice。新版 Alice 使用 `brief` 取得同一会话的背景，旧 Mini 无法处理。回退也要成套进行。
- 打开飞书消息助手，在相应来信点「关联项目与记忆」。选择自己创建的私有项目、业务方向和群内联系人。长期约定与成员职责只在当前会话生效，原有「沟通规则」仍可跨会话设置称呼和风格。切换项目会清除该会话原绑定下的成员和事实。配置随私有收件箱保存至手动删除，独立于来信的 24 小时保留期。明确核实的事实超过 24 小时停止引用，编辑其他字段不能续期。项目摘录只用于本人核对。
- 询问进度、分工时，从原消息核验使用的最近 30 条中选取最多 6 条上文，仅供本轮拟稿。仅在明确业务词和会话绑定不足时尝试 Jev。要启用它，在 Mini 的会议服务环境配置与工作台相同的 `FLEET_ROUTER_URL` 和 `FLEET_ROUTER_KEY_FILE`。只会发送固定词表中选出的关键词。未配置、冲突、超时或置信度低于 85% 的疑难消息留待人工判断。
- 「交付巡检」的进度询问可以读取本机可信作业生成的快照。快照放在收件箱运行目录的 `delivery/<摘要>.json`，摘要为 UTF-8 编码的 `owner + NUL + project` 的 SHA-256 小写十六进制。由同一系统用户以 0600 权限原子替换，目录权限 0700。格式见下例，`at` 为真实检查时间的 Unix 秒，示例时间不可上线使用。

```json
{"owner":"owner-id","project":"project-id","at":0,"checks":{"balance":true,"freshness":true,"isolation":false},"passed":7}
```

- 三个布尔值对应余额、更新时效、权限隔离，`passed` 为 8 条交付要求中已通过的条数。只接受 1 小时内的完整结果。缺失、过期或无效会在卡片提示，确认时再次核对变化。只消费快照，不直接连接生产数据。历史记录和飞书卡片的保留时间独立于记忆删除。
- 业务卡片可按项目创建一对执行、验收专家。初始均使用 Mini 的默认对话模型，分别到专家中心选择不同模型。交接只预填提问，不自动发给专家或联系人。验收专家的输入可含草稿和检查结论，不带联系人备注。用 `python3 -B tests/inbox_work_test.py` 和 `node tests/inbox.browser.cjs` 做离线回归。

#### 飞书工作管家

- Mini 同步部署 `inbox_assistant.py` 和 `inbox_steward.py`。核对绑定账号后，在对应 bot 状态文件旁创建同名 `.steward` 配置（替换 .json，权限 0600），再重启服务。内容为 JSON 对象，允许用 aliases 数组注明 Meter 项目别名、background 字符串提供已确认的项目范围。配置不入库。没有该文件的账号保持原流程。撤销时移除开关并重启，保留私有跟进记录。
- 仅在本人私聊使用「管家帮助」「工作简报」「我的承诺」「等谁回复」「已完成」。用「记待办 明天核对预算」登记，回复「分析 #编号」「完成 #编号」「等回复 #编号」「恢复 #编号」操作。标记不更改草稿，不代表已经回复或实际完成验收。有疑问的送达记录须在飞书核实。
- 待确认和失败项直接读取 Alice 现有收件箱，跟随原来 24 小时保留期限。本人手动记录、主动跟进标记、已取得回执的本人账号回复中按规则识别的承诺和等待项，保存在 Mini 相同绑定的 .tasks 文件中，按最后更新保留 30 天。自动识别内容可能有误，不覆盖飞书客户端直接发出的消息，不根据来信自动判定工作完成。跟进日期按北京时间解析今天、明天等相对日期，不单独定时。
- 每天北京时间 09 点至 10 点之间首次成功检查时，有待办才通过绑定机器人私发本人。无待办则当天跳过，服务离线错过时段不补发。按绑定和日期预留发送记录，回执不明不重试。可用「关闭晨报」「开启晨报」控制。暂停助手同时停止主动简报。
- 本人私聊可在对应账号的 .steward 配置中显式设置 `jevFollowups` 为 true，空闲时重启 Mini 专家服务生效。默认关闭。最近十分钟单个专家回答后的模糊追问才走 Jev 上下文分类。允许传当前本人短文本（最多 80 字）和固定的专家、主题、资料类型。历史问答、来信、草稿、附件和文档正文不传入分类器。跳过引用、富文本、疑似敏感内容和明确的命令。多人会诊和任务卡不建立追问上下文。
- Jev 只能判断延续、追溯来源、切换话题或澄清。超时 1.2 秒、置信度低于 85% 或输出异常时先澄清。模型无法指定新专家、联系人、工具或授权操作。原有首次业务分类仍只传固定词表。回归还需运行 `python3 -B tests/meter_knowledge_test.py`。
- 本人首次提问按规则判断专家，歧义时可复用 Jev 业务分类，只传固定词表。售前、技能及普通交付使用内置分析职责。普通专家只读，Meter 私聊可单独启用下文的 Pi 查询工具。所有专家均不能对外发信。多专家选择卡仅当前服务内存有效，最多十张，每张十分钟，仅本人原卡可选一次。按选中专家分别生成意见后汇总。测试运行 `python3 -B tests/inbox_steward_test.py`。

#### 飞书本人私聊和确认卡片

- Mini 的专家服务同目录放置 `deploy/inbox_assistant.py`，在 meeting-runtime 建立权限 0600 的 `owner-chat.enabled` 后重启专家服务。先检查会议及发送队列空闲。移除该标志并重启即可关闭私聊和卡片，保留工作台功能。应用需开启机器人和长连接卡片回调 `card.action.trigger`。用 `lark-cli event status --profile easyfleet-meeting` 核对消费者。不要让第二个程序抢占同一应用回调。
- Mini 核对应用、绑定账号及机器人 open_id，通过最近会话找到本人和机器人的私聊，收到本人私聊事件立即检查，保留约 3 秒一次的轮询，重启最多补 15 分钟。只响应启用后的本人私聊。支持纯文本和富文本中的标题、文字段落、链接标签。图片、语音、文件和无法完整解析的混合消息会提示改用文字。问候、时间和待回复数量直接回答。Mini 读取 meeting-runtime 下的 `owner-timezone`（IANA 时区，默认 Asia/Shanghai），与北京时间不同时并列展示。待确认只统计 ready，结果不明单列核对。其他问题转给 Alice，使用最近 4 轮私聊和最多 12 条已收录记录的摘要。私聊历史只在内存保留，空闲超过 30 分钟后不再引用。聊天没有发送权限。卡片正文和私聊回复会出现在本人的飞书会话中，飞书的保存时间独立于本地收件箱。
- 长连接订阅 `im.message.receive_v1`，仅用于唤醒读取。核对原消息发送人和会话后，对两分钟内的本人私聊用机器人身份加 `Typing` 表情。需应用权限 `im:message.reactions:write_only` 或 `im:message`。收信和顺序答复独立进行，回答结束、暂停或等待超过三分钟后撤回表情，重启时清理遗留表情。表情失败不会阻断答复。
- Mini 最多复用 5 秒内 Alice 回传的启用状态，暂停或重新启用时失效。只在核对原会话后贴表情，答复前重新检查收件箱。日志中的 owner-dm 仅记录各阶段距消息创建的毫秒数，typing 指飞书接口返回成功，并不代表客户端已经显示。
- 如要启用本人私聊 Meter 路由，在 Mini 已核验的 bot 状态文件旁放同名 .meter 文件（将 .json 后缀替换成 .meter，权限 0600），内容为本人 Mini「Meter 项目专家」的角色 ID。移除该文件可解除绑定。每次读取该专家的职责、长期摘要和模型，模型留空时使用收件箱配置的模型。私聊只读，历史与专家中心分离，最多保留三轮、空闲十分钟失效。询问问题或进度时最多采用四条近一天、正文明确提到 Meter 的未处理来信作待核线索。没有实时巡检数据。专门的群历史、私信查询和草稿卡操作走原流程。
- Mini 的 `bot-*.json` 只记录绑定、游标、消息标识、临时表情标识和卡片版本状态，切勿上传。确认时核验本人、卡片 ID、草稿版本和当前状态，再共用工作台的单次授权与原会话复核。原卡片更新为核验中、已发送、失败、已失效或结果不确定。结果不明禁止自动重发。卡片接收异常时到工作台核对。离线回归使用 `python3 -B tests/inbox_assistant_test.py`，仅使用模拟联系人。

- 本人私聊的简短答复直接发文字，群历史、群摘要、待确认清单和较长答复使用只读飞书卡片。群历史显示本页最后四条摘录，较早记录折叠。群摘要仅为同群原消息生成跳转，待确认清单仅跳转收件箱。模型不能创建按钮，摘要卡不能确认发信。查看群历史后十分钟内可追问「那你觉得现在怎么样了啊」，询问当前进展会回到该群最新一页。发送回执不明时不重发。

- 在本人私聊点名询问来信或引用对应的个人草稿卡，按最近会话目录核对联系人，同名不猜测。只从该私聊最近 30 条里读取对方可见来信，跳过撤回和本人的回复。明确问卡片时定位最近一张，普通提问可关联一小时内最多三条后续补充。原文模式直接展示文字，评价请求交给现有模型。仅处理飞书返回的可见文字，卡内图片、按钮和链接不打开。读取不会恢复旧草稿或授权发送。

#### 群历史

- 在工作台选择「群历史」，或在群来信点「查看群历史」。飞书私聊支持「群历史 群名」「更早」「总结【群名】最近的讨论」「退出群历史」。可引用待确认群卡片追问上文。群名从最近活跃的至多 300 个群中匹配，多个结果按序号选择。工作台复用最近 100 个会话列表。每页读取 20 条，按飞书对本人开放的历史范围显示，跳过撤回与系统消息。翻页位置和群选择仅在内存中保留 10 分钟。
- 私聊可以直接问「某某项目群怎么分工」「某某群最近有什么进展」。同名或简称命中多个群时先选择，回复序号会接着回答原问题。明确说「大群」「小群」且匹配 2 到 5 个群时，只用群资料核对人数，极值与相邻人数至少相差一倍才自动区分。查不到人数或差距较小时先请本人选择。候选群不会合并读取。
- 分工问答从最新一页再向前查最多 10 页，每页 50 条，优先抽取任命、指派和交付记录，最多保留 26 条文字片段。询问全员分工且有多条明确指派时直接列出原话和发言日期，其他情况由已配置的助手模型整理。一般项目提问额外查最多 2 页，选取最多 24 条。卡片显示筛选后的检索数和参考数，超时回显相关原话。仅按需查询，群内附件和图片正文不参与分工汇总。普通翻页和引用图片仍走原有流程。
- 只读浏览不会生成待办。询问摘要或群内直接提及本人并引用上文时，Mini 从本群取有限上下文，按发送人和引用位置匹配图片。仅取一条匹配消息中最多两张、每张不超过 4 MB 的图片。Mini 使用临时目录，Alice 使用本机 Vision 识字，只有文字片段和问题进入已配置的拟稿模型。图片识字可能出错，附件和外链内容不会自动读取。查历史不改动待确认卡，仍需本人逐条确认发送。
- 两端均部署同版本的 inbox_history.py、inbox_peer.py、feishu_inbox.py，Mini 同步 inbox_assistant.py 和工作台 inbox.js。Mini 的 Python 需安装 Pillow 对较大图片生成识字预览。Alice 上在工作进程同目录执行 swiftc inbox_ocr.swift -o inbox-ocr。升级时先核实没有正在处理的发送和会议，保留卡片状态、收件箱和鉴权文件。用 python3 -B tests/inbox_history_test.py 验证隔离与只读行为。

#### 沟通规则和主动消息

- 在「飞书消息助手 → 沟通规则」中配置全局、联系人或群聊。按应用与授权用户隔离，联系人使用 open_id、群使用 chat_id。规则存放在 Alice 私有收件箱状态中，独立于 24 小时消息保留期，清除规则才会删除。可填写写作偏好和项目约定，不要填凭据。联系人的偏好同样用于群内直接 @ 的拟稿。只有命中规则的说明和本次要求随拟稿提交给配置的模型。优先级从高到低为本次、联系人、群聊、全局，空选项沿用上一级。修改草稿后，可检查并保存建议的措辞偏好。保存规则不会重写待确认的旧稿。
- 「新建消息」从最近 100 个会话中过滤掉机器人、自身和非普通会话。Mini 保存候选 15 分钟，创建草稿和发送前复核对象。可以按要点拟稿或直接预览原文。点「同步到确认卡」可把本地编辑和所选格式同步到本人飞书卡片，未同步时卡片仍对应上次保存的版本。改变版本会使旧确认失效。
- 默认本人纯文本。智能推荐按文本长度和行数选择格式。富文本和飞书卡片会把单独成行、不超过 48 字的首行作为标题。支持在本人确认卡上切换格式。选择机器人私聊会由机器人直接向对方发消息，群内需要该机器人有权限。权限或格式不支持时不自动更换身份或格式。机器人和个人真实送达需要分别验收。
- 配套升级 Mini 的三个 inbox Python 文件、Alice 的 feishu_inbox.py 和 inbox_peer.py 及工作台 inbox.js 和 dispatch.css。离线验证使用 `python3 -B tests/inbox_delivery_test.py`、`python3 -B tests/inbox_assistant_test.py` 和 `node tests/inbox.browser.cjs`。升级或回退前核实没有发送中任务，保留收件箱和授权文件。

### 飞书会议

- 会议记录和旧链接保留在 `#meetings`。从 Multica 同源桥接 POST 到 `/_fleet/dispatch/meetings`。工作台校验登录用户、来源和已配对执行端的所有者，再访问私有 Unix 套接字。仅使用独立的 `easyfleet-meeting` 飞书配置，核对应用 ID 后以 bot 身份调用，不切换默认应用。新机需通过 `lark-cli profile add` 的标准输入交付 App Secret，切勿把密钥放在命令行、仓库或聊天记录。
- 安装时将 `deploy/meeting_service.py`、`deploy/experts.py`、`deploy/fleet-meeting`、`agents/meeting/AGENTS.md` 连同工作台按原相对位置发布。Mini 的 `~/.local/share/easyfleet/meeting-runtime` 独立安装 `@earendil-works/pi-coding-agent@0.87.1`。其 `agent/models.json` 中的 magpie 提供方使用已有网关的 /v1 端点、openai-completions、环境变量引用 `$EA_API_KEY` 和模型 `ea-easycode/glm-5.3-flash`。确认个人服务已启用 linger，安装 `deploy/easyfleet-meetings.service` 至用户单元目录，执行 `systemctl --user daemon-reload` 和 `systemctl --user enable --now easyfleet-meetings`。工作台和会议服务需同用户运行。
- 飞书机器人接受 9 位会议号。可粘贴邀请正文、官方入会链接或包含入会链接的富文本。纯消息跳转链接和日历分享链接不能直接入会。多个候选号码需要先保留一个。
- **本机实时字幕**仅在听会时提供。开启飞书客户端字幕，点击「选择飞书窗口」，只选飞书会议。浏览器获取单个窗口的画面，页面裁切底部显示，可能包含邻近画面。用滑块调整距底部、高度和宽度。此预览不采集音频，不保存、不上传画面，不生成可搜索文字。停止预览、切换页面或检测到退会时释放画面。macOS 可能要求给浏览器屏幕录制权限。
- **飞书转写**由 Mini 读取事件，正常每约 3 秒启动一轮，连续失败时退避。前台详情页约每 1.5 秒再查一次。飞书可能延迟批量提供文本，发言时间不能用作页面收到字幕的时间。仅这一路用于检索和纪要。验证时分别记录发言结束、首次读到事件、落盘和页面显示时间。
- 单机器人同时仅参加一场。默认最长 120 分钟，可调整到 240 分钟。重启后按已经返回的会议实例恢复监听，不重发结果未知的入会请求。退会未确认时先在飞书核对，再从详情重试。停止服务前确认已退会。重启打断的模型任务可手动重试。
- 任务以随机 ID 分目录保存到运行目录的 jobs 下，包含时间、字幕、纪要和追问记录。当前保留在 Mini 本地，未配置自动过期。关闭自动整理后，只有手动整理或追问才会把字幕正文交给 Magpie。时间匹配检查不保证语义正确。工作台打开时提供站内完成提示。Quiet 归档需在线的目录助手和私有项目已关联的可写文档，先预览再确认。运行旧版目录助手的设备须同步升级 deploy/directories.py 以识别 meeting-preview。
- 验收时使用 `go test -race ./...`、`python3 -B -m unittest discover -s tests -p '*_test.py'`、`node tests/meeting.browser.cjs`。使用合成材料试跑模型，不复用历史会议号。回滚前先退会，停止并禁用会议单元，恢复工作台二进制、web 和目录助手备份，保留已有会议数据。

### 服务位置与独立任务

Quiet 维护一份单独的 Markdown 清单。发布时只导出四个基础字段和两个可选 HTTPS 模型入口，设备按 Multica daemon ID 绑定，禁止根据同名设备自动改绑。先确认目标是工作台登记的独立 Linux 主机。使用下列命令，参数分别为清单路径、已核对的设备 ID 和 Mini 的 SSH 目标。

```sh
deploy/publish-infrastructure.sh "$QUIET_INVENTORY" "$INFRA_DAEMON_ID" "$MINI_SSH"
```

清单每行按以下格式填写。地址须为工作台所在私网内已经验证的本机服务地址。示例地址只展示格式。

```md
- 基础设施主机 = Mini
- 承载服务 = Magpie, Multica, EasyFleet, Bield
- 模型列表入口 = http://127.0.0.1:13425/v1/models
- 调度入口 = http://127.0.0.1:17880
- 模型 API = https://magpie.hwj123hwj.asia/v1
- 绑定设备模型 API = https://magpie.hwj123hwj.asia:17443/v1
```

发布脚本原子替换工作台目录下的 infrastructure.json，原 Markdown 留在知识库。登录后的工作台在读取调度策略时取得清单，刷新即可生效。不要写入密钥、账号或私人台账。回退时还原原文件或移走该文件并刷新页面。服务位置面板应显示已核对的主机名，临时工作区查询网关状态时检查推荐设备，项目任务仍以绑定目录为准。

生产工作台在提交聊天消息时按会话的 Agent、运行端和设备重新读取部署清单，覆盖旧页面追加的环境说明。新版页面通过 routing 的 serverContext 标记停止重复追加，独立本地预览保留前端回退。普通消息、排队、补充、专家对话和交接都经过此入口。已经提交的排队消息保留提交时的配置，历史消息不回写。清单不可用时仅提示缺少配置，无法确认目标则暂停发送。环境资料随消息保存在 Multica，可在消息下展开。基础设施主机的本机入口只附加给该主机上的工具。独立任务打开独立草稿，用户发送后才新建临时会话，不复制项目、摘要和源文件。检查时分别从其他设备和服务主机发起仅回答服务归属的测试。

已登记的执行端按绑定状态接收应用入口。网关说明作为本轮环境上下文附在消息中，不更改原工具的系统指令。只在任务要求联调时使用。模型名、凭据、可用性不从工作台聊天状态推断。

### 个人模型授权

Mac、Alice 和 Mini 都在用户目录安装 `deploy/fleet-magpie`。在任意项目中运行 `~/.local/bin/fleet-magpie models` 查询模型 ID，或用合成数据验证向量调用。

```sh
printf '%s' '{"model":"ea-free/BAAI/bge-m3","input":"hello"}' | ~/.local/bin/fleet-magpie embeddings
```

`embeddings` 和 `chat/completions` 从标准输入读取非流式 JSON，后者支持 image_url。`audio/transcriptions` 读取 WAV 并使用 MAGPIE_ASR。仅发送合成或获准的数据。仅调用此客户端的程序使用个人授权，工具登录与 Multica 登录独立。禁止将客户端接入未鉴权演示站。

客户端优先使用显式 MAGPIE_API_KEY，否则使用当前用户的 `~/.config/easyfleet/personal/`（0700）内的 gateway.key（0600）和 port（Mac 与 Mini 为 443，Alice 为 17443）。不向全局 shell、项目、提示词或日志写入密钥。同一系统用户的进程可使用该授权。三台设备共用额度，付费模型会计费。轮换时在 Mini 运行实例的配置目录（HOME 指向 ~/.local/share/ea-magpie）管理 EasyFleet-Personal，关闭管理、签发、MCP 和记忆权限。撤销会同时影响三台设备。

客户端在进程内解析并校验 HTTPS 主机名，不修改系统 DNS。Alice 使用独立入口。将 deploy/magpie-peer.conf 置于 Mini 网关 http 块内原 Multica 监听之后，执行 nginx -t 并平滑重载。只允许指定设备访问四个模型接口。

### 对话附件

同步发布工作台二进制、deploy/bridge.js、web/connect.js、web/dispatch.js 和 web/mobile.css。上传采用 `multipart/form-data` 透传（大于 512 KiB 的文件自动按 512 KiB 分片顺序上传并支持单片重试、进度展示与取消，在纯 DERP 中继下也能稳定传完大视频），反代需要允许上传请求体并放宽 `/_fleet/` 读超时以覆盖最终保存。普通请求仍使用原上限。附件由 Multica 存储，执行设备需要能访问该工作区及下载附件。图片内容通过登录态按需加载，不写入离线缓存。

每条最多 6 个文件，图片单个不超过 8 MiB，视频与普通文档/归档单个不超过 50 MiB。支持 PNG、JPEG、GIF、WebP、MP4、MOV、WebM、M4V、MP3、WAV、M4A、OGG、PDF、Markdown、TXT、CSV、JSON、日志、Office 文档和 ZIP。未发送的附件只保留在当前页面内存，刷新会清除。带附件时可以排队，不支持立即补充、队列编辑和直接交接。已知不支持视觉的模型会提示，未提供能力信息时以实际执行结果为准。

验收时使用无敏感内容的测试图，在另一台设备上核对识图结果。检查刷新回看、放大、移除、队列和上传失败时的草稿保留。

### 原生图片输入

用 deploy/build_multica_peer.py 和同目录下的 multica 模板重新构建各平台执行端。补丁仅适用于指定上游版本的 EasyFleet 工作区聊天。确认对应设备没有运行或排队任务，备份原程序再替换，重启后核对在线状态。

执行端使用当前任务凭据向 Multica 读取本条图片，检查媒体类型与大小，将图片写入任务专属临时目录，以 localImage 传给 Codex。任务结束后由 Multica 清理该目录。原件仍随会话保留。下载失败时任务报错，不能静默丢图。此实现需要直接返回图片的鉴权下载接口，不跟随外部存储重定向。普通文档和未适配的工具仍使用原附件机制。

Claude Code 使用 stream-json 图片块，单图限制 5 MiB。Pi 和产品 Agent 使用 RPC images，图片任务的 Pi 子进程将回环地址加入直连列表。工具可接收图片不代表模型账号已登录或所选模型支持视觉。

EasyAgent 的 Pi 适配器需先更新。用 bash deploy/build_easyagent_images.sh ../easyagent /tmp/easyagent-fleet-images 从指定提交构建图片专用 CLI，交叉编译时设置 GOOS 和 GOARCH。将产物和 deploy/easyagent-multica 安装至执行用户的 ~/.local/bin，权限 0700。图片经标准输入传入，不放进命令参数。纯文字继续调用原 CLI。先备份旧适配器，回滚时先还原执行端，再恢复适配器。

页面按用户、会话、附件 ID 复用本页已发送的图片，最多 24 张、原始文件合计最多 48 MiB。刷新后按需鉴权加载。验收时发送随机字符测试图，检查回复与图片一致、无下载工具调用，并覆盖续聊、多图、队列及刷新回看。

### 私有项目知识库

在项目空间打开知识库，选择私有项目，点击「管理摘录」，从在线 Mac 的 Quiet 选择资料，核对内容后保存到 Mini。每个项目最多六份，长文仅截取文末 2400 字。来源更新后，使用「重新读取」核对并保存。取消勾选再保存可移除摘录，不修改 Quiet 原文。

Mini 在服务用户配置目录的 easyfleet/knowledge 下按用户和项目隔离保存 JSON 快照，文件权限 0600，未额外加密。仅限本人私有项目，每次读取和写入重新校验归属，版本冲突返回 409。不要发布密钥或敏感文件。备份时按私有资料管理。

对话框点「知识」搜索并选取资料。发送前重新校验快照版本，引用随本条消息进入所选模型和聊天记录。下次不会自动添加，历史消息和模型上下文中已有的引用不会随快照移除。来源设备离线时可继续引用已保存的资料。

所有来源 Mac 都需要运行包含 product_settings 的 deploy/directories.py，并安装已登录的 Quiet CLI。升级旧目录助手时，把原先允许的自建 Git 主机名逐行保留在 ~/.config/easyfleet/git-hosts，再重启 asia.easyfleet.directories。上线时逐台打开目录验证，不要用执行端在线状态代替 Quiet 检查。

### 对话语音输入

HTTPS 工作台需要浏览器麦克风权限。点击输入框右侧的麦克风开始录音，点击「转文字」或等待 60 秒自动转写。取消录音会在本地丢弃音频，转写开始后取消仅丢弃结果。识别结果追加到当前草稿，确认后手动发送或排队。

工作台通过 Multica 登录和配对设备所有者校验后，将单声道 16 kHz PCM 交给 Mini 上的工作台服务。服务以运行账号调用个人客户端的 SenseVoiceSmall 模型，音频经 Magpie 发至模型提供方。工作台不将音频写入会话或项目。代理需允许语音请求体至少 2.6 MB，超时需覆盖 38 秒的推理窗口。只在设备和网络允许的情况下录入适合发送给模型的内容。

### 开发设备入职时配置私网

新 Mac 加入已批准的 Tailscale 私网后，先启动一次 Clash Verge Rev。若使用其他客户端或系统，按下方域名清单核对分流，不运行这个 Mac 助手。接入目录助手和调度前，在当前登录用户下执行以下步骤。

1. 从「设备中心 → 新设备接入 · 私网直连」下载助手。尚不能进入工作台时，从已核验的 EasyFleet 代码目录直接运行 `python3 web/easyfleet-network.py --apply`。下载版命令为 `python3 ~/Downloads/easyfleet-network.py --apply`。不需要 sudo。
2. 助手给全局 Script.js 增加五个精确的 DOMAIN 直连规则，并在 Clash 内映射到 Mini 的 100.64.0.1。域名为 easyfleet、multica、magpie、easyagent、bield 加 .hwj123hwj.asia。仅将系统能正确解析到 Mini 的域名加入 Verge 的 system_proxy_bypass。保留其他例外、订阅和原代理开关。系统 DNS 不可用时，非代理程序还需要私网 DNS。
3. 应用时会短暂重启正在运行的 Clash，操作前结束重要下载。重新打开工作台，确认显示同步时间。去掉 --apply 可以检查生成配置的规则顺序。单独验证请求是否可达，模型 API 未登录返回 401 属正常现象。设备身份、模型授权和网关访问范围另行管理。
4. 需要回退时退出 Clash，从执行时打印的 before-easyfleet-* 备份目录将 Script.js 恢复到 profiles/，verge.yaml 恢复到上级配置目录，然后启动 Clash。若之后改过其他设置，应先比较差异。

设备遥测失败时只保留当前页面内存中的最后一次快照，刷新页面不会恢复历史缓存。页面每 15 秒重试，网络恢复事件也会触发刷新。

### Linux 服务器接入与访问调整

见 [Linux 服务器接入指南](linux-onboarding.md)。新服务器从设备中心添加。新开发机要访问已有服务器时，在目标服务器的「配置访问」中增加来源。先通过独立管理地址执行配置，再从开发机验证部署账号。

### Mac 开发机接入助手

在项目根目录执行 `python3 deploy/build_onboard.py` 生成 `web/easyfleet-mac.zip`，发布时带上工作台二进制、该文件、web/app.js、web/mobile.css 和 Mini 私有目录下的 `~/easyfleet/workbench/deploy/issue.py`。网关只增加精确的 ZIP 路径，不能发布签发脚本目录。安装包只包含三个启动器、安装程序、私网助手和模型客户端。未接入私网时可通过已有可信设备离线传递该包。

新机需有 Python 3、已获准的私网连接和正确的 Mini 域名解析。普通开发机需要访问 443，现有专用执行端采用 mini 配置和 17443。助手不会添加私网成员、开通服务端来源许可或开启 SSH。通过设备中心下载并解压，在新 Mac 上双击「开始接入.command」。macOS 如提示来源未知，请先核对来源和文件内容，按系统提示确认。仅检查可用「检查状态.command」。

- 如有 Clash Verge Rev，复用直连助手。专用执行端只验证原有入口，不改网络策略。
- 使用现有 Multica，缺失时安装校验过 SHA-256 的官方 v0.15.1 CLI。新机需同意注册执行工具并完成浏览器登录，首次配置启动守护进程并登记自启动。官方 CLI 与定制构建存在差异，原有定制客户端保留。专用网络端口和定制执行端的预配置需另行处理。
- Magpie 复用本机已有授权。新机在本机显示随机编号。在已有 Mini 管理权限的可信 Mac 解压同一包，运行「授权其他 Mac.command」，输入新机的 SSH 用户名和私网 IPv4，核对双方编号并确认。需要可信 Mac 已经能通过已验证主机的 SSH 非交互连接 Mini 和新机。新机无需 Mini 管理权限。每次签发独立的 EasyFleet-Mac-设备编号，支持付费模型，关闭管理、再签发、MCP 和记忆权限。交付失败或设备退役时在 Mini 的 Magpie 服务实例按授权名称单独撤销。老设备的共享授权保持不变。
- Quiet 缺失时从官方下载并校验签名，安装到用户应用目录。登录同一账号，在已有可信设备批准加密同步。明确确认后才向新目录下载加密 personal-vault。已有同名目录或冲突由本人在 Quiet 核对，不覆盖。安装过程不收集密码或恢复码。
- 批准完成后重新运行检查。检查覆盖私网入口、工作区和守护进程、模型目录、Quiet 服务与同步状态，不提交任务或发起付费推理。

### 项目移除与恢复

同步更新工作台服务（`cmd/preview`）、`web/dispatch.js` 和 `web/mobile.css`。私有项目创建者可以在「项目空间」重命名项目、移除项目，或在「设备目录」单独解除某个目录的关联。重命名只改变项目显示名称，解除关联只移除 Multica 的目录记录，两者都不改设备文件。

「移除项目」会在 Multica 归档项目，影响项目成员，保留对话和目录关联。相关对话可在「项目空间 → 已归档」查看。恢复项目后可以继续对话，归档时暂停的自动化需要在 Multica 手动恢复。归档或解除关联前，先结束自己的执行中和排队对话。启用了项目模型授权的创建者需先核对并撤销该项目授权。

用 `go test ./...` 和 `node tests/projects.browser.cjs` 验证权限、归档和恢复。浏览器测试使用模拟数据，不操作实际项目。

### 项目模型授权

在 Mini 的 easyfleet-workbench 用户服务设置 FLEET_MODEL_OWNERS（逗号分隔的 Multica 用户 ID，默认关闭）。仅允许名单中私有项目的创建者管理。更新 workbench、web/dispatch.js、web/dispatch.css、deploy/project_grants.py 和已登记 Mac 的 deploy/directories.py。Mini 使用 ~/.local/share/ea-magpie/bin/magpie 和该实例的 HOME。授权状态保存在 ~/.config/easyfleet/model-grants/，不放入版本库或网页。目录助手只允许在 HTTPS、固定设备来源限制和无浏览器 Origin 的专用通道使用。

在「项目空间 → 模型授权」选择一个允许的模型和每日 Tokens 上限。网关按当地日历日计算输入、输出及缓存读写，所有设备共用同一份额度。启用时同步到已关联、归本人所有且在线的执行设备。后续新增设备或离线设备恢复后单独点击同步。撤销先在网关生效，离线设备重新连接后可清除本地配置。调整模型或额度需撤销再启用，会开始一份新的用量记录。项目移交、归档、解绑设备前先撤销，保留的旧凭据不会随目录解绑自动失效。

服务启动脚本在自己的受控环境加载 ~/.config/easyfleet/project-models/<项目ID>.env，使用其中的 ENABLE_MAGPIE、MAGPIE_LLM、MAGPIE_BASE_URL 和 MAGPIE_API_KEY。不要在交互 shell、网页、聊天消息、调试输出或工作区文件中展开密钥。服务本身须实现访问控制。Mac 可在同目录 <项目ID>.launchagent 文件中登记已部署的本用户 LaunchAgent 标签，助手写入配置后重启该服务。未登记服务仅写配置，需由服务自行加载。设备状态仅核对文件版本，推理验收请从服务发起一条合成请求并核对用量。

回退前在工作台撤销不再需要的授权，恢复匹配的程序、助手和网页备份。停用工作台或移除白名单不会自动撤销已签发的网关授权。

## 跨设备交接预检

同步发布工作台、web/dispatch.js、web/dispatch.css、web/connect.js 和 deploy/bridge.js，并更新各设备的 deploy/directories.py，重启目录助手。仅在已授权的项目目录内检查。助手读取同级已登记的关联工作树，最多展示 12 个。近期回复中的提交号或目录名只作为匹配提示，不改项目绑定。独立执行工作树无法核实时暂停交接。

远程核对使用允许列表中的 HTTPS origin 同名分支。用户点击安全同步后重新检查目标提交、干净状态和快进关系，不执行推送、重置或暂存。远程不可达时保留未核实提示。环境检查覆盖目录写权限及已识别清单需要的命令，不保证依赖、凭据或业务服务可用。摘要默认不发送，受限设备只允许本地预览。

同一个工作台进程会串行核对相同用户、工作区、运行时、模型、思考强度和私有权限的配置。验收并发首次创建时确认只新增一个 Bot，不跨项目复用会话，不归档已有历史。

## 在原会话调整思考强度

设备、工具和模型不变时，工作台把思考强度随本轮消息提交给原会话，不改共享 Agent 预设。刷新时从当前会话最近一次常规发送恢复选择。「仅本条」的调整只影响当轮。旧版已经拆开的会话仍各自保留，切换强度不会跳回其他会话。

先用 `deploy/build_multica_peer.py` 和同目录的 `multica` 模板构建执行端。核对设备没有执行或排队任务后再替换并重启，确认运行时的 `metadata.capabilities` 包含 `easyfleet-chat-effort-v1`。同步更新工作台网关与 `web/dispatch.js`。网关通过 `/routing` 的 `turnEffort` 声明支持，提交时重新核对运行时、模型和能力。缺少支持时暂停调整并提示升级。回退前先在原会话切回预设强度，待队列清空后恢复对应版本的网关、页面和执行端。

Multica 0.15.1 没有逐条强度字段。网关将选择写入本轮设备说明的最后一行，执行端在模型能力校验前读取，仅覆盖本次启动参数。若执行端明确检测到原生会话恢复失败，会用当前任务的 CLI 查询同一会话最近 8 条记录，排除末尾未回答的问题，最多补入 6 条文字，每条最多保留首尾各 500 字。附件原件、环境说明和附加的项目资料不会随摘录重发。摘录不写回聊天记录。

验收时运行 `node tests/effort.browser.cjs`。再用测试对话给出一个代号，调高强度追问代号含义，刷新后切回。确认发送路径中的会话 ID 不变、没有新建 Agent 或交接记录，历史消息按当轮选择标注。用另一段共享预设的对话确认其强度未变。

## Mini 上的 Quiet 常驻来源

用途是让项目资料选择、专家引用和会议纪要归档不依赖 Mac 在线。此入口独立于目录浏览和模型授权。工作台仅对 `FLEET_QUIET_OWNER` 指定的单个 Multica 用户开启，读写还会核对私有项目的创建者。仅列出 `personal-vault` 下的文件夹和文档，专家按勾选范围引用。原有 Mac 配置独立保留，不会自动迁移文档或改变写入目标。

### 安装与授权

1. 安装经发布摘要校验的 Linux x86_64 Quiet CLI 到用户环境。目录助手和同步任务都使用 `~/.local/bin/quiet`。若桌面钥匙串无法在后台解锁，使用独立的 Quiet 数据目录，设置私有权限 0700 和 umask 077。当前部署用 CLI 包装脚本将 `QUIET_CLOUD_HOME` 指向 `~/.local/share/easyfleet-quiet`，为 CLI 单独设置其下的 client 作为 HOME，并隔离 XDG 配置、数据和缓存。不要设置会固定文件夹列表的 `QUIET_MD_HOME`。此模式使用本地文件保存登录和加密状态，同一系统用户能读取，勿共享给其他账号、项目或备份日志。
2. 在 Mini 登录，核对与可信设备的账号和云库 ID，发起 `quiet sync e2ee request`。只在可信端批准已核对的 Mini。用 `quiet sync list-remote` 核对唯一的加密库，使用 `quiet sync clone` 将现有库下载到私有目录下全新的 `libraries/personal-vault`。不要使用新建库、合并或恢复命令。
3. 用权限 0600 的 `~/.config/easyfleet/quiet.env` 保存 `QUIET_LIBRARY`，值为现有云库的 ID。将 `deploy/quiet_sync.py` 安装到工作台的 deploy 子目录，把两个 easyfleet-quiet 用户单元放入 `~/.config/systemd/user/`。确认用户支持退出后常驻。执行 `systemctl --user daemon-reload`、`systemctl --user enable --now easyfleet-quiet.timer` 和 `systemctl --user start easyfleet-quiet.service`。
4. 更新 workbench 和 web/dispatch.js。在工作台用户服务单独设置 `FLEET_QUIET_OWNER` 后重启。不要把知识库目录加入通用项目根目录。刷新网页，在专家中心或项目知识库选择 Mini。产品专家的来源偏好按浏览器、用户和项目保存。会议归档需先在产品专家项目配置中保存完整目标文档。

### 验收与回退

- 定时器在上次完成后约一分钟再次同步。核对 `~/.local/state/easyfleet/quiet.json` 的成功时间、冲突数和两轮更新时间。首次下载和实际写回都可能有延迟。同步失败、有冲突或成功记录已满五分钟时阻止资料操作。
- 检查私有项目能列出资料，选取一份文档核对预览。归档需要确认，预览五分钟有效，提交前复核原文版本。不要拿真实会议正文做自动写入测试。
- 停用时先取消引用并移除工作台的 Quiet 授权，重启工作台。核对无待同步更改后停止定时器和服务，在可信端撤销 Mini 的加密设备与登录授权。撤销不会删除已下载的文件。保留本地副本直到确认云端数据完整。

### 知识库阅读页

登录后打开 `#library`。工作台的 `POST /library` 复用调度桥、来源和 CSRF 检查，服务端再校验 Multica 登录身份与 `FLEET_QUIET_OWNER`。仅访问 Mini 同步的 personal-vault 内可用的 Markdown 和 Quiet 文档。同步异常、冲突或超过五分钟会暂停读取。目录、搜索和打开文档都走 Quiet CLI。正文只在打开后返回，文档大于 100 万字符时请用 Quiet。相对路径图片限本库中的 PNG、JPEG、GIF 和 WebP，每篇合计 3 MiB，外部 HTTPS 图片仅提供链接。

按账号和工作区在当前浏览器保存收藏、最近 40 条阅读记录及私有项目关联，只保存标识。项目关联用于筛选和预选新对话项目，不改变项目权限或自动注入资料。选中段落后点「引用到新对话」会将选段、标题和版本加入可编辑草稿。未选段时最多引用 2400 字的短文，超出需手动选段。发送前请检查内容和接收设备。项目空间原有的知识摘录独立保留。编辑原文仍使用 Quiet。

验收可运行 `node tests/library.browser.cjs`、`python3 -B -m unittest discover -s tests -p quiet_mini_test.py` 和 `go test -race ./cmd/preview`。

### Mini 私有语义搜索

工作台沿用 Quiet 所有者鉴权和同步健康检查。项目弹窗、知识库共用 /library。Mini 将 Quiet 全文命中、规范化标题、中文相邻字对与本地余弦相似度融合。只有当前目录中修改时间一致的条目参与向量排序。服务缺失或超时（800 ms）仍可搜关键词。

安装在运行 Quiet 的 Linux 用户下，需 Python 3、numpy、onnxruntime（已验证 1.24.4）。以下只下载模型、分词器和依赖。模型来自 [Xenova 的 BGE 中文小模型](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781)。

```bash
set -eu
umask 077
dir="$HOME/.local/share/easyfleet/bge"
mkdir -p "$dir" ~/.config/systemd/user
cp deploy/quiet-search.py "$dir/"
cp deploy/easyfleet-quiet-search.service ~/.config/systemd/user/
cd "$dir"
python3 -m pip install --only-binary=:all: --target lib --no-deps tokenizers==0.21.4
url=https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781
curl -fsSL "$url/tokenizer.json" -o tokenizer.json
test "$(git hash-object tokenizer.json)" = cdb3043fc938fc918c06e66cf704c2ba58f88747
curl -fsSL "$url/onnx/model_int8.onnx" -o model.onnx
echo 'b9837c19ce154ff0726d398ee77abbc03a7faf0476c6f93016c84e531be7ebb5  model.onnx' | sha256sum -c -
systemctl --user daemon-reload
systemctl --user enable --now easyfleet-quiet-search
journalctl --user -u easyfleet-quiet-search -n 5
```

服务仅允许 Unix 套接字。每轮完成后等 120 秒重查，增量索引 personal-vault 标题及正文前 3600 字，长文后续部分仍可走 Quiet 全文。缓存位于 ~/.local/state/easyfleet/bge-zh-v1.sqlite，仅存标识、修改时间及向量，按敏感数据保护。换模型或分块策略时先停服务并移走旧缓存再重建。回退可执行 `systemctl --user disable --now easyfleet-quiet-search`。

### 飞书私聊中的 Meter 共享资料

Mini 的部署目录需同时包含 `inbox_assistant.py`、`meter_knowledge.py` 和 `meter_pi.py`。确认私聊所属用户与已接入的个人 Quiet 库所有人一致，核实其专用 `.meter` 绑定后，把同一角色 ID 写入同名 `.meter-vault` 文件（权限 0600）。移走该文件可立即停止读取。仅在会议与发送队列空闲时重启服务。Alice 无需访问 Git 或更新进程。

只读取个人库 projects 下的「Meter 答疑要点」或「Meter 开发进度」Markdown。前者用于业务答疑，后者按顺序保留三个二级标题「核对时间」「已合入主线」「核对范围」，时间格式为 YYYY-MM-DD HH:mm 北京时间。改动按段书写，核对范围交代测试、发布、验收分别查到了哪一步。每篇限 1600 字，不包含外链、凭据、源码或聊天原文。只有重新核对主线后才更新时间。Quiet 同步不会自动查询 Git。

进度查询直接生成私聊卡片，咨询类问题将选定资料作为只读参考。同步占用时至多等 4 秒。仍在同步、上次同步距今超过五分钟、存在冲突或资料异常时，进度查询提示不可用，通用答疑仍可用原有专家记忆。用 `python3 -B tests/meter_knowledge_test.py` 验证。

### Meter 私聊 Pi 试点

Mini 需同时部署 `meter_tools.ts`、`meter_pi.py`、`meter_knowledge.py`、`inbox_assistant.py`、`inbox_steward.py`、`inbox_peer.py` 和 `meeting_service.py`。已验证 Pi 0.87.1，模型固定为 `magpie/ea-easycode/glm-5.3-flash`。完成共享库绑定后，在同一私聊的 `.steward` 中将 `meterPi` 设为对应角色 ID。保留原有 `jevFollowups` 设置。服务空闲时重启生效。移除该字段并重启即可退出试点。

简单进度和来源追问继续直接返回。单独咨询 Meter 时，开放式问题使用临时 Pi 会话。最多携带最近十分钟内本专家三轮问答，每轮问题和回答各限 800 字。Jev 仍只做原有分类。Pi 按需查询两份共享资料，相关问题还可查询近 24 小时内明确提到 Meter 的最多四条符合条件的收件摘要，每条最多 280 字。资料通过本轮私有连接按需提供。仅允许无参数的固定查询，各限一次，无通用文件、命令或消息操作。45 秒超时、缺少必查依据或调用越界时停止分析。回复卡显示本轮实际查过的资料，追问来源可查看核对时间。群聊和发送审批不开放工具。


### 专家中心与飞书共用设备选择

工作台和飞书管家共用专家配置里的 runtime 字段。Mini 的内置 Pi 使用 `mini`，已配对 Alice 的只读 Pi 使用 `alice-pi`。后者独立于 Multica 的设备终端，仅对配对所有者开放。未关联项目、没有额外资料的支持角色可以选择 Alice。工作台、私聊历史互相隔离，工作台按运行端另存对话。会议接入仍在 Mini，其他 Multica 运行端仅供工作台使用。

- Alice 在现有收件服务目录安装 Node 24 与 Pi 0.87.1。Node 路径为 `/usr/local/bin/node`，在该目录执行 `npm install --prefix ./pi-runtime --ignore-scripts --save-exact @earendil-works/pi-coding-agent@0.87.1`。同目录放置 `alice_pi.py`、`alice_gateway.cjs`、`meter_pi.py`、`meter_tools.ts` 和新版 `inbox_peer.py`。沿用本机个人授权和私网 TLS 网关，地址映射仅作用于该 Pi 子进程。收件和分析共用原有 LaunchAgent，无需新增定时任务。
- Mini 同步更新 `experts.py`、`inbox_peer.py`、`inbox_steward.py`、`inbox_assistant.py`、`meter_pi.py`、`meter_knowledge.py` 和工作台脚本。在无会议、无处理中的回复和分析时先更新 Alice，再更新 Mini。确认收件正常、专家列表中 alicePi.online 为真，通过专家中心保存配置并核对版本递增。回退时先将角色切回 Mini，再回退服务。
- Mini 保留管家、Jev、共享库读取和进度直答。Meter 分析由所选设备的 Pi 发起限定查询。每次查询绑定当前已领取的任务，仅准许本轮分配的资料类型，结束后即失效。超过 35 秒未收到 Alice 心跳，或分析未返回完整结果时，停止派单或提示失败。工作台不查询飞书收件箱。私聊发送审批独立于专家任务。
- 回归运行 `tests/experts_test.py`、`tests/inbox_peer_test.py`、`tests/meter_knowledge_test.py`、`tests/inbox_steward_test.py` 和 `node tests/experts.browser.cjs`。用模拟问题验证真实 Pi 工具调用和断开行为，保留原有收件服务的单实例保护。

### Meter 专家仅使用本机 MacBook Pro

`mac-pi` 仅供已绑定个人助手、共享库及 Meter 角色的用户使用。飞书和工作台沿用同一角色选择。Mini 负责路由和按需读取两份 Quiet 笔记，Alice 可继续收件。Mac 不可用时停止回答，不在其他节点执行。切换前须结束进行中的分析、会议及发送任务。切换后刷新工作台，分别验证飞书提问、工作台对话及断连提示。

- Mac 的 `asia.easyfleet.meter-mac` 登录服务从用户私有的 `~/.local/share/easyfleet/meter-mac` 启动 `meter_mac_worker.py`，同目录部署 `meter_mac.py`、`meter_pi.py`、`meter_tools.ts`、`alice_pi.py` 和 `alice_gateway.cjs`。后两者复用凭据读取函数与模型网关映射，凭据仍取本机个人配置。启动参数为 Mini 上 0700 的 `/home/q/.local/state/easyfleet/meter-mac`。通过已有 SSH 别名 `mini-via-seoul` 反向转发私有 Unix 套接字。Mini 端部署客户端 `meter_mac.py`，同时更新专家、管家、知识读取、问答及工作台脚本。
- 只发送本人当前问题、预设主题标签和所需工具清单，按需提供已批准的精简笔记。只读看板和管道仓库已获取的 `origin/main` 快照，提供版本和限定实现检查结果，不自动拉取，不开放任意路径、命令或收件箱。Pi 仍通过个人模型网关推理。
- 先验证同一版本的本机 Pi、只读检查和断网行为，再经专家中心切换。停用时保持离线提示，未经同意不切换执行设备。

### 三位业务专家与飞书私聊

本人管家的 `.steward` 通过 `businessRoles` 绑定专家中心的三个角色 ID。交付沿用 Meter，另外两位负责技能市场和售前。每位专家可在「专家中心 → 配置」选择自己的在线设备、Agent、模型和私有项目。原生执行端包括 Pi、Codex、Claude Code、ZCode、Antigravity 和 EasyAgent。选择运行时默认模型时由该工具决定实际模型。

- Mini 上的 `native_experts.py` 使用现有 `~/.multica/profiles/easyfleet/config.json` 访问本机回环地址的 Multica。运行服务的用户必须与该配置一致。每次请求核对工作区、本人身份、设备、私有执行预设和会话归属。设备离线时不自动换机。项目关联本地目录时，所选设备须有对应绑定。
- 迁移时先核对模型列表，再备份当前脚本、前端和私有 `profiles.json`。把原有角色的 `runtime` 改为已核实的运行时 UUID，填写该设备可用的模型 ID，递增 `rev`，保留角色 ID。同步 `native_experts.py`、`expert_bots.py`、`experts.py`、`inbox_steward.py`、`inbox_assistant.py` 及其依赖。确认会议、收件、发送和专家执行均空闲后重启会议服务，更新工作台。回退时一并恢复脚本、角色和网页。
- 用仅本人可读写的 `.expert-bots` 文件为每条线配置 `role`、`app` 和本人在该应用的 `self`（Open ID）。三个应用分别使用 `easyfleet-meter`、`easyfleet-skills` 和 `easyfleet-sales` 配置，均与原管家分开。启动时核对角色和应用，检查每个应用的 `im.message.receive_v1` 监听。监听在线与私聊收发测试分开记录。
- 专家机器人只接收绑定用户的私聊。工作台、管家和各个机器人分别开启会话，首轮附职责和偏好，后续发送用户原话。原生 Agent 负责工具调用和上下文管理。工作台勾选的 Quiet 摘录仅用于工作台。飞书私聊的会话和工具记录遵循 Multica 的保存策略，私聊入口本地只记会话定位信息。修改配置或发送 /clear 后开启新会话，旧记录保留。旧版只读对话不自动迁入。
- 管家自动拟稿不调用可执行工具的原生会话。同事来信不会自动交给这些会话。专家使用所选 Agent 现有权限，角色文字不能替代执行端的权限控制。旧版 Mini、Alice、Mac 只读路径和 `skill_repository.py` 仅用于兼容旧配置。
- 用模拟事件回归身份、去重、输入表情和卡片。用个人测试会话核对首轮、跨进程续聊、切换模型、工作目录和离线提示。检查工作台脚本、原管家与三位专家监听、Alice 收件连接。无需向真实联系人发送测试消息。

## 会话提醒与 Web Push

同步发布 workbench、首页及其脚本、dispatch.css 和 sw.js。使用合并脚本的网关按上文更新 dispatch.js 即可保留原首页。工作台需配置 HTTPS 的 ui-origin。沿用登录桥、账号和 CSRF 校验，保持用户服务配置目录可写。每个账号在用户配置目录的 easyfleet/alerts 下保留最近 150 个任务的状态、已读标记及浏览器订阅。首次开启系统通知时生成该账号的推送密钥。此目录含私密数据，不得发布或提交。

工作台跟踪成功提交的任务，也会在同步时补录可见的进行中任务。仅在任务离开执行和排队列表、找到同一任务的回复或失败记录后提醒。已有的历史结果不会批量推送。系统推送通过浏览器厂商的 HTTPS 服务传递加密的状态和标识符，正文和标题不进入推送。默认仅在工作台内查看。每台设备需单独开通，关闭时仅移除当前订阅。

开启系统通知后，服务在内存中沿用提交或同步时的登录会话，最多跟踪每个任务 24 小时。登录过期或服务重启后需重新打开工作台同步。推送服务不可用时可从站内列表查看结果。发布后按[手机端验收说明](ui/notifications/README.md)测试。回退时同步恢复服务与静态资源，保留私有状态目录。

## 项目管家

同步更新 workbench、app.js、pwa.js、dispatch.css、dispatch.js、steward.js 和首页。使用合并脚本的网关沿用上文顺序和原首页。飞书入口使用同机的 inbox_assistant.py 和 inbox_steward.py，确认会议与专家服务空闲后再重启。在已绑定且启用管家的本人私聊中发「项目管家 调研同类产品的新思路」，卡片打开工作台草稿。服务使用相同的用户配置目录，网页和飞书绑定账号必须一致。无需新增模型凭据或给其他设备开放服务。

- 默认选择本人创建或成员列表包含本人的未归档项目。成员、资源、设备、模型或会话校验未通过时跳过对应项目。只提供本人在线、无自定义指令、参数及环境的私有原生预设。关联本地目录时匹配目标设备。只有资料的项目支持调研。
- 先预览，确认一次才派发。每批最多 100 个项目，服务最多用三分钟提交各项，提交成功后的执行时间由各 Agent 管理。执行范围写入任务说明，底层工具权限仍由 Agent 和设备控制。需要限制写入权限时使用受限执行环境。
- 服务端按账号和工作区在用户配置目录 easyfleet/steward 下保存批次目标和会话定位信息，结果按需从原会话读取。飞书草稿 30 分钟后不可打开，下次生成草稿时清理过期文件。勿提交或公开此目录。批次提交中断时先核对原会话，结果未知的任务不会自动重发。客户端展示最近 30 批，项目组和选用的 Agent 按账号和工作区保存在本机浏览器。
- 回退时恢复二进制、静态资源及两个飞书模块，仍在运行的已派发任务独立于页面。见[项目管家验收记录](ui/steward/README.md)。
