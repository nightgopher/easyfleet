# 本机 EasyFleet Agent

`easyfleet-agent` 在 macOS 或 Linux 上直接启动 Codex App Server、Pi 或 Antigravity（反重力）。每批选择一种工具，一次接收 1 到 4 个会话，每个会话独占一个 LayerFS 分支。进度写入标准输出，批次结束后进程退出。它不监听端口，也不向 Multica 创建任务。使用 `-queue` 可持续领取[独立调度服务](native-scheduler.md)的任务。私网工作台默认走[现有调度通道](execution-architecture.md)，也可[按项目接入原生队列](native-scheduler.md#原看板切换与回退)。

## 先用合成项目试跑

在仓库根目录准备 Go 1.24 或更高版本、LayerFS 2.0.2 和所选工具。本机集成测试使用过 Codex CLI 0.177.3 和 Pi 0.87.1。

```sh
go test ./...
FLEET_TEST_LAYERFS_BIN="$(command -v layerfs)" \
FLEET_TEST_PI_BIN="$(command -v pi)" \
FLEET_TEST_CODEX_BIN="$(command -v codex)" \
python3 tests/native_agent_test.py -v
```

未指定可执行文件的用例会跳过。测试在临时目录创建独立 Store 和工具配置，使用目录导出模式。回环地址上的模拟模型等待两个请求同时到达，再分别要求真实 Pi 和 Codex CLI 修改同名文件。测试从检查点导出并核对两个版本，重启 Agent 后验证会话历史和追加内容，并模拟写入后模型报错。Antigravity 使用模拟 CLI 验证参数、事件、分支、续跑和写入限制，未验证真实账号推理。整个流程无需个人模型凭据。

## 选择工具

| `-provider` | 可执行文件 | 续跑机制 |
| --- | --- | --- |
| `codex`（默认） | `-codex codex` | App Server 的 `thread/resume`，兼容原有分支和 `-codex-home` |
| `pi` | `-pi pi` | JSON 事件流，按分支分开保存会话，恢复指定的 `--session` |
| `antigravity` | `-agy agy` | 独立进程输出 `stream-json`，恢复指定的 `--conversation` |

相同会话名在三款工具中分别拥有独立分支。更换工具会启动该工具自己的会话。不要用“最近一次会话”代替指定的 ID。

## 在本机运行

1. 按 [LayerFS 启用步骤](layerfs.md#启用)准备合成项目和设备配置。先选 `export`。在本机命令行模式下，项目 ID 取配置中 `projects` 的键，无需在 Multica 注册。
2. 为每种工具和信任范围准备独立的 `-home` 目录，权限 0700，与项目、Store 互不包含。在该目录配置获准使用的模型提供方，关闭不需要的插件和 MCP 服务。不要复制个人授权文件。Agent 将子进程的 `HOME` 设为该目录，Codex 同时设置 `CODEX_HOME`，不转发调用方的密钥或代理变量。模型提供方仍会接收任务内容。
3. 修改下面的配置文件路径和项目 ID。示例使用 Pi，切换工具时同时更换 `PROVIDER` 和对应目录。在同一终端执行。

```sh
umask 077
export FLEET_LAYERFS_CONFIG="$HOME/ef-device.json"
export PROJECT_ID="11111111-2222-3333-4444-555555555555"
export PROVIDER=pi
export EF_HOME="$HOME/ef-$PROVIDER"
mkdir -p -m 700 "$EF_HOME"
go build -o ./easyfleet-agent ./cmd/easyfleet-agent

./easyfleet-agent -project "$PROJECT_ID" -provider "$PROVIDER" -home "$EF_HOME" <<'JSON'
[
  {"session":"a","prompt":"创建 a.txt，写入 alpha。"},
  {"session":"b","prompt":"创建 b.txt，写入 beta。"}
]
JSON
```

保留设备配置、专用目录和会话名，下一次启动时即可继续 A 的工作。

```sh
printf '%s\n' '[{"session":"a","prompt":"读 a.txt，在末尾追加一行 again。"}]' |
  ./easyfleet-agent -project "$PROJECT_ID" -provider "$PROVIDER" -home "$EF_HOME"
```

标准输入限 1 MiB 的 UTF-8 JSON 数组，每条只含 `session` 和 `prompt`。会话名和项目 ID 以英文字母或数字开头，可包含 `_`、`-` 和 `.`，最多 128 个字符。同一批不能重名，单条提示最多 64 KiB。设备操作者可指定工具路径、`-model` 和 `-timeout`。默认每项 30 分钟，进程清理和检查点保存另计。

### 写入与权限

Pi 和 Antigravity 通过 macOS 的 `/usr/bin/sandbox-exec` 或 Linux 的 `/usr/bin/bwrap` 限制进程树的文件写入。缺少工具或沙箱无法启动时任务失败。除工作分支外，CLI 还需写入自己的会话和配置目录。Pi 使用 `$EF_HOME/.pi/agent`，关闭项目自动批准和扩展自动发现。Antigravity 使用 `$EF_HOME/.gemini/antigravity-cli`，启用 `--sandbox` 和 `accept-edits`，不跳过审批。它通过命令行参数接收提示，注意本机进程列表的可见性。

两款工具的文件写入限制不限制文件读取和网络连接。只在可信设备上运行获准的任务，按需要另外限制网络和模型访问。首次使用前用对应工具的方式在专用目录配置获准使用的模型。

## 消费事件与恢复

标准输出每行一个 JSON 对象，按 `provider`、`session` 分组。不同会话的事件会交错，正文可能含项目内容。标准错误只用于诊断。任一任务失败或取消时批次返回非零退出码，其他任务仍可完成。

| 事件 | 如何处理 |
| --- | --- |
| `preparing`、`ready` | 记录 `branch` 和实际工作方式 `backend` |
| `thread` | `resumed: true` 表示已恢复之前的工具对话，否则为新对话 |
| `item/started`、`item/completed` | `item` 标识命令执行、文件编辑或其他工具活动 |
| `delta`、`message` | 前者是增量文本，后者是整条消息，显示时避免重复拼接 |
| `saving` | 正在收尾，等待终态 |
| `completed`、`failed`、`cancelled` | 按终态判定结果。保存成功时附带 `checkpoint` 和本轮变更路径数 `changes`，失败时查看 `error` |

- 分支由专用目录、项目绑定、Store 和会话名共同确定，与 Multica 会话分开。首次成功执行后，Agent 在专用目录中保存 `easyfleet-<分支名>.thread`。恢复失败时先检查原目录中的对话记录。丢失指针会让后续调用在已有分支上开启新对话。
- 按 Ctrl+C 可取消当前批次。即使失败也可能已保存部分文件，先按[单分支恢复流程](layerfs.md#单分支审查与恢复)核对现场。无法确认进程退出或保存结果时会保留占用目录。不要直接删除。
- 使用终态中的分支和检查点按[试合并说明](layerfs.md#多分支试合并)审查。Agent 不自动发布、写回原目录或提交 Git。停用时等任务收尾，保留专用目录和 Store 即可。
- 仅运行可信项目和任务。Agent 请求 Codex 限制命令写入工作目录、关闭命令网络并拒绝额外审批。文件读取、外部工具和模型调用需要单独评估。不要把命令直接暴露给网页或多租户服务。持久队列和事件补读见[独立调度指南](native-scheduler.md)。
