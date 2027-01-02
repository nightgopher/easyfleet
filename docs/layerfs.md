# 在同一台设备上并行使用 LayerFS 和 Codex、Pi、Antigravity

**LayerFS 并行开发不需要 Git Worktree。** 在启用 LayerFS 的设备上，项目目录用于核对绑定。工作文件来自 LayerFS Store，挂载和导出都直接基于会话分支。没有 Git 仓库也可以从分叉走到试合并。

在工作台打开项目对话，点「分叉」并选一个已配置该项目的内置 Codex、Pi 或 Antigravity。执行方式默认选中「LayerFS · 独立分支」。可以同时选择已启用的多款工具，分别执行相同要求。只选一个工具时，填写第一项要求。点「追加任务」可再写三项。检查发送的背景后确认。工作台逐个创建新会话并提交，实际并发数受执行设备和 Agent 配额限制。创建中断时先检查已有对话，避免重复派发。

单个任务在「本条执行方式」选择 LayerFS，或输入 `/layerfs 修改要求`。同一项目、Agent、设备和对话使用稳定的分支名。工作台根据当前会话自己的用户消息恢复执行方式，刷新后普通消息和排队消息会自动带上 `/layerfs`。切回「自动判断」时会提醒可能写入原目录。选「只读提问」从临时目录读取原项目，下一轮恢复分支。已匹配的设备和项目不显示 Git 独立工作树选项。其他客户端仍须逐条加前缀，交接和临时委派不继承分支。

新对话从 LayerFS 的 main 开始，不继承父对话分支或本机未提交的改动。分叉时可以带上经确认的对话背景。

## 哪些任务走 LayerFS

| 入口 | 已配置项目和工具的直接对话 |
| --- | --- |
| 工作台分叉 | 每项要求新建一个会话分支，最多 4 项 |
| 工作台从 GitHub 或 GitLab 委派 Issue | 新建一个会话，在分支内复现、修复、测试。请把必要的 Issue 内容放进背景。默认不要求创建 PR/MR |
| `/layerfs`、兼容命令 `/isolated`、自动识别为需要隔离的发布、下载或验收请求 | 使用会话分支，跳过 Git 快照和工作树。按工具的网络策略执行，不会自动发布 |
| 项目原先绑定 `worktree` | 保留资源配置，普通写任务使用 LayerFS，不再创建 Git 工作树 |
| 项目绑定 `in_place` | 未选择隔离的普通对话仍按原目录规则执行。要保证沿用分支，请确认发送栏显示 LayerFS |
| `/ask` | 查看项目源目录。Codex 使用只读沙箱，Pi 仅启用读取和搜索工具，Antigravity 进入计划模式。后两者通过系统沙箱阻止写入项目 |

工作台委派 Issue 创建的是项目对话。Multica 原生 Issue 任务、自动化、其他工作区和未配置 LayerFS 的项目沿用原调度策略。设备与项目配置变更后需刷新运行时注册信息和工作台。显式 `/layerfs` 无法核对授权时停止执行。

## 模块和数据流

下列步骤描述工作台通道。[本机 EasyFleet Agent](easyfleet-agent.md) 可绕过工作台直接执行，两条通道共用工作空间代码。详见[执行架构](execution-architecture.md)。

1. `web/dispatch.js` 和 `web/desk.js` 根据设备上报的 `easyfleet-layerfs-v1` 显示入口。新执行端还通过 `easyfleet-layerfs-scoped-v1` 和项目 ID 的 SHA-256 前 12 字节匹配项目，不上报路径和 Store 名。项目标记只用于选择界面默认值。设备端始终校验项目 ID 和真实目录。请通过 HTTPS 或本机 localhost 使用工作台，以便浏览器使用 Web Crypto。为限制请求头大小，配置超过 64 个项目时沿用显式选择模式。只有旧版通用标记的设备也需手选 LayerFS。
2. `deploy/multica/schedule.go.tmpl` 在获取原目录锁之前确定执行方式。LayerFS 任务清除上次执行的工作目录、模型会话指针和检出提示。只使用 EasyFleet 项目直接对话，不接管 Issue、自动化或其他工作区。
3. `deploy/multica/layerfs.go.tmpl` 和 `internal/layerfs/workspace.go` 核对项目、设备真实路径和本地授权，从 main 分叉或复用会话分支。用独占目录 `run-<分支名>` 防止并发进入同一分支。同设备不同分支不等待原目录锁。
4. `internal/layerfs/mount.go` 调用 `workspace mount --host`，验证返回的分支、检查点和挂载路径，使用独立进程读写并移除一个临时文件。原生路径不导出项目，也不逐文件计算基线哈希。macOS 使用本机 NFS，首次可能要求允许 Multica 访问网络卷。Linux 使用 FUSE。挂载和探测共限 25 秒，其中读写最多 8 秒。
5. `deploy/build_multica_peer.py` 把独立目录交给 Multica，保留任务领取、取消与消息回传。Codex 使用 workspaceWrite，命令网络和提权关闭。Pi 和 Antigravity 使用进程级文件写入限制，仍需单独控制网络和外部工具。仅接入可信项目。
6. 进程结束且清理完运行文件后，原生模式用 `workspace status` 刷新写入，分页检查 `workspace changes`，用挂载时的版本执行 `workspace commit --expected`。再次核对分支头、挂载版本和未提交变更，确认干净后才卸载、释放独占目录。导出模式用 `file apply --expected` 提交差异，再导出检查点核对全树。两者都尝试保存失败和取消任务的部分进展。成功时回复附分支、检查点和实际模式。
7. 工作台从选中分支的最新答复提取检查点，生成试合并命令。设备上的 `deploy/layerfs_review.py` 使用同一份配置和 Store，创建单独的审查分支。工作台不会直接运行本机命令。

## 启用

默认关闭。先在执行设备准备独立的、只有执行用户可写的本地目录和 [LayerFS 2.0.2 官方 CLI](https://github.com/Ephemeral-AI-Lab/layerfs/releases/tag/v2.0.2)。下面用合成项目验证，不要将凭据、个人授权、运行文件或整个工作仓库直接导入。

```sh
umask 077
export LAYERFS_ROOT="$HOME/ef-layerfs" LAYERFS_CALLER=easyfleet
mkdir -p "$LAYERFS_ROOT" "$HOME/ef-sample"
printf 'demo\n' > "$HOME/ef-sample/demo.txt"
layerfs home init
layerfs store create fleet
layerfs project init fleet/demo "$HOME/ef-sample"
```

为执行端守护进程设置 `FLEET_LAYERFS_CONFIG`，指向项目目录以外的本地 JSON 文件，权限 0600。用实际绝对路径替换示例，root 和 path 必须是解析符号链接后的独立目录，path 与 Multica 该设备的原目录绑定一致。项目 ID 填 Multica 项目 UUID。每个项目使用独立的 LayerFS 项目，Store 仅限本机。

```json
{
  "mode": "auto",
  "binary": "/opt/layerfs/bin/layerfs",
  "root": "/Users/example/ef-layerfs",
  "projects": {
    "11111111-2222-3333-4444-555555555555": {
      "path": "/Users/example/ef-sample",
      "project": "fleet/demo"
    }
  }
}
```

### 为项目启用 Pi 和反重力

工作台默认只为已绑定的项目启用 Codex。使用新版定制执行端，在目标项目的 `path` 和 `project` 同级添加 `parallelHomes`，只填要启用的工具。下面是一条完整的项目绑定。

```json
{
  "path": "/Users/example/ef-sample",
  "project": "fleet/demo",
  "parallelHomes": {
    "pi": "/Users/example/ef-pi",
    "antigravity": "/Users/example/ef-antigravity"
  }
}
```

每个工具目录必须预先创建，权限 0700，使用真实绝对路径，放在项目和 Store 外。按[写入与权限](easyfleet-agent.md#写入与权限)准备工具及模型。执行端额外允许写入该次运行的 Pi 会话文件或 Antigravity 日志文件。工作台通道每轮清除旧工具会话指针，依靠对话背景和会话分支继续工作。本机 Agent 另行保存工具会话 ID。两条通道不共享会话。

重新注册后，执行端按项目标记追加 `-pi` 或 `-antigravity`，界面仅对相应内置工具开放并行。旧设备、自定义命令、其他项目不会继承该能力。移除某项配置即可停用相应入口，刷新前的显式请求也会重新校验。超过 64 个项目时，额外工具使用显式 `/layerfs` 命令并在设备端核验。

### 选择存储方式

| mode | 行为 |
| --- | --- |
| `auto`（已配置时的默认值） | 优先原生。明确不支持、不可用、容量不足或拒绝权限时可导出。探测失败需先确认卸载成功。 |
| `mount` | 只使用原生挂载，失败即停。需要完整安装包中的配套 daemon。 |
| `export` | 只使用目录导出，可保留第一版行为。 |

挂载超时、已有同名工作区、结果不确定、任务已开始或检查点冲突时均不切换后端。不会退回原目录。旧配置升级若要维持导出方式，请显式设置 `export`。

配置不随仓库发布。真实项目可从经审查的 Git 提交导出干净的代码快照，再单独初始化。确认导出内容没有敏感文件、符号链接或自动覆盖冲突的规则。原目录后续变更不会自动同步。使用导出或自动回退时，为每个并行任务预留一份导出目录和一份临时校验目录的空间。

### 构建与验收

按[设备构建说明](deployment.md#可选的私网构建与聊天资源)编译定制 daemon。`MULTICA_SERVER_DIR` 指向 Multica 提交 `ad2c3d2f2bed6d0e07b7bb53973fab090d00680e` 的 `server` 目录。`OUTPUT` 指向新的测试二进制路径，避免覆盖正在运行的程序。浏览器测试需要 Chrome 和 Playwright。下面的验证使用合成项目和模拟会话，不启动线上任务。

```sh
export FLEET_TEST_LAYERFS_BIN="$(command -v layerfs)"
python3 tests/layerfs_review_test.py
# 仅在需要实际挂载的测试设备设置 FLEET_TEST_LAYERFS_MOUNT=1
FLEET_TEST_LAYERFS_MOUNT=1 python3 deploy/build_multica_peer.py "$MULTICA_SERVER_DIR" "$OUTPUT"
node tests/desk.browser.cjs
DESK_PROVIDER=pi node tests/desk.browser.cjs
DESK_PROVIDER=antigravity node tests/desk.browser.cjs
node tests/directory.browser.cjs
```

### 上线与回退

先用合成项目验证一次完整流程。让两个会话分别写入不同的文件，检查两个分支名不同、原目录没有变化。再次打开其中一个会话，确认只能读到本分支的改动。试合并后检查文件清单，确认 LayerFS 的 `main` 仍停在原基线。未完成审核时不要运行发布命令。

在 macOS 上，首次读写本机 NFS 挂载可能触发网络卷授权。请在执行设备核对系统提示中的请求进程。终端下成功不代表由 Multica 启动的进程也已获准。若读写超时，先按[现场恢复步骤](#单分支审查与恢复)核对挂载和占用目录，再重试。不能使用网络卷的设备可将 `mode` 设为 `export`。

先升级空闲执行端，检查上报能力，再同步发布 `web/desk.js`、`web/dispatch.js`、`web/dispatch.css` 和 `web/mobile.css`。回退时先撤下入口，等队列和任务结束，确认现场已保存，移除配置并恢复原版执行端。保留 Store 以便审查。

## 多分支试合并

在父对话打开「汇总分支」并点击「刷新任务进度」，可查看排队、执行和失败状态，或已完成任务的实际模式、分支、检查点和本轮变更项数。一次最多查看 6 个会话。项数包含目录，不代表累计文件数。勾选同设备、同项目的已完成任务，点击「生成 LayerFS 试合并命令」。只审查一个任务时，在该会话的最新回复带有检查点后点「审查当前检查点」。核对来源和检查点后，在该设备的 EasyFleet 代码目录运行命令，需要设置与执行端一致的 `FLEET_LAYERFS_CONFIG`。

```sh
python3 deploy/layerfs_review.py "$PROJECT_ID" "$BRANCH_A@$CHECKPOINT_A" "$BRANCH_B@$CHECKPOINT_B"
```

工具检查每个分支是否仍在指定版本，从当前 LayerFS main 建立 `review-*` 分支，为每个检查点建立固定版本的临时分支，按界面列出的顺序试合并。发生冲突、自动覆盖或版本不符时停止，不发布。保留审查分支及其 `-source-*` 分支供排查和复核，按设备保留策略清理。成功后输出文件清单、检查差异的 `inspect` 命令和单独的 `publish_after_review` 命令。后者仅供审核与测试通过后手动执行，锁定审查检查点并核对 main 基线。发布只改变 LayerFS main，之后新建的会话才从它开始，原会话分支继续沿用自己的进度。

## 单分支审查与恢复

在相同的 LAYERFS_ROOT 和 LAYERFS_CALLER 下，使用回复中的分支名和检查点核对结果。以下命令只读分支，在新目录导出指定版本。

```sh
layerfs branch list fleet/demo
layerfs commit diff fleet/demo "$BRANCH" --from main --with patch
layerfs project export fleet/demo "$REVIEW_DIR" --branch "$BRANCH" --at "$CHECKPOINT"
```

按需把审核过的文件单独纳入 Git 分支并测试。执行端不自动发布 LayerFS main、不修改 Git 引用、不向原目录写回。LayerFS 检查点和 Git 提交各自维护。

导出模式仅支持普通文件与目录，最多 100000 个条目，单次新增和修改文件总量上限 32 MiB。符号链接、特殊文件、`.git`、`.multica`、`.agent_context` 会阻止保存。请在结束前清理生成的临时依赖和构建产物。时间戳、扩展属性及硬链接关系不作为差异保存。

原生模式按变更路径检查，最多 100000 条，拒绝包含 `.git`、`.multica`、`.agent_context` 的变更。原始快照应排除这些文件。请在任务结束前关闭写入进程。

若执行中断、版本冲突或清理失败，先检查 `layerfs workspace list --sandbox host --detail` 和配置根目录的 `run-<分支名>`。原生模式下该目录仅作占用标记，实际改动在 `host:<分支名>`。用 `layerfs workspace status "host:$BRANCH" --detail` 检查现场，未提交的挂载数据可能随 daemon 退出丢失，2.0.2 的 `workspace unmount` 会丢弃未提交内容，保存前勿卸载或重启。导出模式下文件就在占用目录中。先确认任务和子进程已退出，私下备份现场，检查运行辅助文件及凭据，再导出当前分支对比差异。写入后校验失败时分支可能已前进。人工保留所需修改并移走现场后才能重试，不要强制覆盖或直接删除。历史分支由设备管理员按保留策略管理。
