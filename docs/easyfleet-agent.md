# 本机 EasyFleet Agent

`easyfleet-agent` 在 macOS 或 Linux 上直接启动 Codex App Server。一次接收 1 到 4 个会话，每个会话独占一个 LayerFS 分支。进度写入标准输出，批次结束后进程退出。它不监听端口，也不向 Multica 创建任务。私网工作台仍走[现有调度通道](execution-architecture.md)。

## 先用合成项目试跑

在仓库根目录准备 Go 1.24 或更高版本、LayerFS 2.0.2 和提供 `app-server --stdio` 的 Codex CLI。本机集成测试使用过 Codex CLI 0.177.3。

```sh
go test ./...
FLEET_TEST_LAYERFS_BIN="$(command -v layerfs)" \
FLEET_TEST_CODEX_BIN="$(command -v codex)" \
python3 tests/native_agent_test.py -v
```

请确认结果为 `OK` 且没有跳过用例。测试在临时目录创建独立 Store 和 Codex 配置，使用目录导出模式。回环地址上的模拟模型等待两个请求同时到达，再分别要求 Codex 修改同名文件。测试从检查点导出并核对两个版本，重启 Agent 后验证会话历史和追加内容，并模拟写入后模型报错。整个流程无需个人模型凭据。

## 在本机运行

1. 按 [LayerFS 启用步骤](layerfs.md#启用)准备合成项目和设备配置。先选 `export`。在本机命令行模式下，项目 ID 取配置中 `projects` 的键，无需在 Multica 注册。
2. 为同一信任范围的任务准备独立的 Codex 目录，权限 0700，与项目、Store 互不包含。在该目录配置获准使用的模型提供方，关闭不需要的插件和 MCP 服务。不要复制个人授权文件。Agent 将子进程的 `HOME` 与 `CODEX_HOME` 都设为该目录，不转发调用方的密钥或代理变量。模型提供方仍会接收任务内容。
3. 修改下面的配置文件路径和项目 ID。在同一终端执行。

```sh
umask 077
export FLEET_LAYERFS_CONFIG="$HOME/ef-device.json"
export PROJECT_ID="11111111-2222-3333-4444-555555555555"
export EF_CODEX_HOME="$HOME/ef-codex"
mkdir -p -m 700 "$EF_CODEX_HOME"
go build -o ./easyfleet-agent ./cmd/easyfleet-agent

./easyfleet-agent -project "$PROJECT_ID" -codex-home "$EF_CODEX_HOME" <<'JSON'
[
  {"session":"a","prompt":"创建 a.txt，写入 alpha。"},
  {"session":"b","prompt":"创建 b.txt，写入 beta。"}
]
JSON
```

保留设备配置、专用目录和会话名，下一次启动时即可继续 A 的工作。

```sh
printf '%s\n' '[{"session":"a","prompt":"读 a.txt，在末尾追加一行 again。"}]' |
  ./easyfleet-agent -project "$PROJECT_ID" -codex-home "$EF_CODEX_HOME"
```

标准输入限 1 MiB 的 UTF-8 JSON 数组，每条只含 `session` 和 `prompt`。会话名和项目 ID 以英文字母或数字开头，可包含 `_`、`-` 和 `.`，最多 128 个字符。同一批不能重名，单条提示最多 64 KiB。设备操作者可指定 `-codex`、`-model` 和 `-timeout`。默认每项 30 分钟，进程清理和检查点保存另计。

## 消费事件与恢复

标准输出每行一个 JSON 对象，按 `session` 分组。不同会话的事件会交错，正文可能含项目内容。标准错误只用于诊断。任一任务失败或取消时批次返回非零退出码，其他任务仍可完成。

| 事件 | 如何处理 |
| --- | --- |
| `preparing`、`ready` | 记录 `branch` 和实际工作方式 `backend` |
| `thread` | `resumed: true` 表示已恢复之前的 Codex 对话，否则为新对话 |
| `item/started`、`item/completed` | `item` 标识命令执行或文件编辑 |
| `delta`、`message` | 前者是增量文本，后者是整条消息，显示时避免重复拼接 |
| `saving` | 正在收尾，等待终态 |
| `completed`、`failed`、`cancelled` | 按终态判定结果。保存成功时附带 `checkpoint` 和本轮变更路径数 `changes`，失败时查看 `error` |

- 分支由专用目录、项目绑定、Store 和会话名共同确定，与 Multica 会话分开。首次成功执行后，Agent 在专用目录中保存 `easyfleet-<分支名>.thread`。恢复失败时先检查原目录中的对话记录。丢失指针会让后续调用在已有分支上开启新对话。
- 按 Ctrl+C 可取消当前批次。即使失败也可能已保存部分文件，先按[单分支恢复流程](layerfs.md#单分支审查与恢复)核对现场。无法确认进程退出或保存结果时会保留占用目录。不要直接删除。
- 使用终态中的分支和检查点按[试合并说明](layerfs.md#多分支试合并)审查。Agent 不自动发布、写回原目录或提交 Git。停用时等任务收尾，保留专用目录和 Store 即可。
- 仅运行可信项目和任务。Agent 请求 Codex 限制命令写入工作目录、关闭命令网络并拒绝额外审批。文件读取、外部工具和模型调用需要单独评估。不要把命令直接暴露给网页或多租户服务。跨设备调度、持久队列和事件重放见[迁移计划](execution-architecture.md#独立执行端迁移计划)。
