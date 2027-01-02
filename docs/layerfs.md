# 在同一台设备上并行使用 LayerFS 和 Codex

在工作台打开项目对话，选择「分叉 → LayerFS · 独立分支」，选一个内置 Codex，填写第一项要求。点「追加任务」可再写三项。检查发送的背景后确认。工作台逐个创建新会话并提交，实际并发数受执行设备和 Agent 配额限制。创建中断时先检查已有对话，避免重复派发。

单个任务在「本条执行方式」选择 LayerFS，或输入 `/layerfs 修改要求`。同一对话、项目、Agent 和设备配置再次选择 LayerFS 时继续原分支。**每轮都要选择**，普通消息沿用原有调度规则，可能写入原目录。新对话从 LayerFS 的 main 开始，不继承父对话分支或本机未提交的改动。分叉时可以带上经确认的对话背景。

## 模块和数据流

1. `web/dispatch.js` 和 `web/desk.js` 根据设备上报的 `easyfleet-layerfs-v1` 显示入口。设备能力仅代表已配置，具体项目授权在设备执行时核对。旧设备不要直接发送该命令。
2. `deploy/multica/schedule.go.tmpl` 在获取原目录锁之前确定执行方式。LayerFS 任务清除上次执行的工作目录、模型会话指针和检出提示。只使用 EasyFleet 项目直接对话，不接管 Issue、自动化或其他工作区。
3. `deploy/multica/layerfs.go.tmpl` 检查项目 ID、设备目录真实路径和设备端映射。为工作区、项目、Agent、对话的组合生成确定的分支名，使用 LayerFS 2.0.2 的 `branch fork` 和 `project export`。同名运行目录已存在就停止。整个流程不需要 NFS、FUSE 或跨设备复制。
4. `deploy/build_multica_peer.py` 把导出目录交给 Multica 的执行环境，保留正常的任务领取、取消与消息回传。Codex 每轮使用 workspaceWrite，命令网络和提权关闭。这个设置只约束 Codex 沙箱，外部工具仍需独立授权。请只接入可信项目。
5. 进程退出后先清理运行文件，再计算目录、文件内容和权限差异。使用带 `--expected` 的 `file apply` 一次提交到会话分支。再次导出该检查点，核对全树内容和权限，再检查本地目录没有变化才清理。无变化时复用原检查点。正常完成时回传分支和检查点。任务失败或取消时也会尝试保留部分进展。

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

配置不随仓库发布。真实项目可从经审查的 Git 提交导出干净的代码快照，再单独初始化。确认导出内容没有敏感文件、符号链接或自动覆盖冲突的规则。原目录后续变更不会自动同步。为每个并行任务预留一份导出目录和一份临时校验目录的空间。

按[设备构建说明](deployment.md)编译定制 daemon。下面的验证会在临时目录初始化合成 Store，不启动线上任务。

```sh
FLEET_TEST_LAYERFS_BIN="$(command -v layerfs)" python3 deploy/build_multica_peer.py "$MULTICA_SERVER_DIR" "$OUTPUT"
node tests/desk.browser.cjs
node tests/directory.browser.cjs
```

先升级空闲执行端，检查上报能力，再同步发布 `web/desk.js`、`web/dispatch.js` 和 `web/dispatch.css`。回退时先撤下入口，等队列和任务结束，确认现场已保存，移除配置并恢复原版执行端。保留 Store 以便审查。

## 审查与恢复

在相同的 LAYERFS_ROOT 和 LAYERFS_CALLER 下，使用回复中的分支名和检查点核对结果。以下命令只读分支，在新目录导出指定版本。

```sh
layerfs branch list fleet/demo
layerfs commit diff fleet/demo "$BRANCH" --from main --with patch
layerfs project export fleet/demo "$REVIEW_DIR" --branch "$BRANCH" --at "$CHECKPOINT"
```

按需把审核过的文件单独纳入 Git 分支并测试。执行端不自动发布 LayerFS main、不修改 Git 引用、不向原目录写回。LayerFS 检查点和 Git 提交各自维护。

仅支持普通文件与目录，最多 100000 个条目，单次新增和修改文件总量上限 32 MiB。符号链接、特殊文件、`.git`、`.multica`、`.agent_context` 会阻止保存。请在结束前清理生成的临时依赖和构建产物。时间戳、扩展属性及硬链接关系不作为差异保存。

若执行中断、版本冲突或清理失败，检查配置根目录下的 `run-<分支名>`。先确认任务和子进程已退出，私下备份现场，检查运行辅助文件及凭据，再导出当前分支对比差异。写入后校验失败时分支可能已前进。人工保留所需修改并移走现场后才能重试，不要强制覆盖或直接删除。历史分支由设备管理员按保留策略管理。
