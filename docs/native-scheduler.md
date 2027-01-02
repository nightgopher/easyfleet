# EasyFleet 独立任务调度

适用于一位设备所有者。独立工作台直接查询 EasyFleet Server，Agent 从 EasyFleet 领取任务。提交、查看进度、取消、保存检查点和续跑均无需登录 Multica。独立工作台只显示新队列中的记录。历史对话、团队权限、附件、Issue 和自动化仍由旧系统维护。

## 本机启动

使用 macOS 或 Linux，按 [LayerFS 启用步骤](layerfs.md#启用)准备经审查的项目快照、Store 和项目绑定。按 [Agent 权限说明](easyfleet-agent.md#写入与权限)为每款工具准备独立的 0700 目录和已批准的模型配置。配置目录不能和 Store、项目或队列数据目录重叠。不要复制个人授权文件。不要把模型授权或代理凭据提供给浏览器。

源码构建需要 Go 1.24 或更高版本。使用发布压缩包时，在解压目录运行，跳过构建命令。

```sh
umask 077
go build -o ./easyfleet-server ./cmd/easyfleet-server
go build -o ./easyfleet-agent ./cmd/easyfleet-agent

export FLEET_LAYERFS_CONFIG="$HOME/ef-device.json"
export STATE="$HOME/.ef-queue"
export PROJECT_ID="11111111-2222-3333-4444-555555555555"
./easyfleet-server -dir "$STATE" -project "$PROJECT_ID" -slots 2 \
  -pi-home "$HOME/ef-pi" -codex-home "$HOME/ef-codex" local
```

将项目 ID 替换为设备配置中已批准的键。只提供要启动的工具目录。首批可只提供 `-pi-home`。Antigravity 使用 `-antigravity-home`，启用前请在目标设备验收真实账号。工具路径取自当前终端的 PATH。单机模式每项任务限时 30 分钟，进程清理和保存另计。

在本机浏览器打开终端生成的临时链接。地址只绑定 127.0.0.1，每次启动都会更换端口和访问凭证。终端输出含临时凭证，勿转发、截屏或写入共享日志。工作台通过本机控制套接字访问队列。关闭标签页不影响任务。退出前先等任务收尾，Ctrl+C 会取消仍在执行的任务。重新使用原参数启动可查看历史和排队任务。

同一个项目、工具和会话名沿用同一分支及工具会话。选「继续会话」再提交一轮，或用「新任务」生成不同的会话名以并行执行。切换工具会建立独立的工作分支。工作台显示最近 100 项，命令行可按提交编号读取更早的记录。连接标记只说明控制台能访问服务，模型和设备是否可用以实际任务为准。

## 分开运行服务和执行器

适用于多个项目或单独设置工具路径、模型和超时。与单机模式二选一。不要让两个控制器使用同一个目录。仅支持同一信任范围的私有 Unix 套接字，没有面向公网的任务 API。以下示例在同一台主机上运行，分开启动服务、执行器和临时工作台。

创建私有的 `routes.json`，每个项目只允许绑定到一个设备。设备名称只决定领取套接字和并发配额。每台设备同时可运行 1 到 4 项任务，所有工具共享额度。

```json
{
  "mac": {
    "slots": 2,
    "projects": {
      "11111111-2222-3333-4444-555555555555": ["pi", "codex"]
    }
  }
}
```

在不同终端中设置相同的 `STATE`、`PROJECT_ID` 和 `FLEET_LAYERFS_CONFIG`，分别执行以下命令。

```sh
./easyfleet-server -dir "$STATE" -config "$HOME/routes.json" serve
./easyfleet-agent -queue "$STATE/device-mac.sock" -project "$PROJECT_ID" -provider pi -home "$HOME/ef-pi" -slots 2
./easyfleet-agent -queue "$STATE/device-mac.sock" -project "$PROJECT_ID" -provider codex -home "$HOME/ef-codex"
./easyfleet-server -dir "$STATE" console
```

执行器既受服务端项目及工具清单约束，也会在本机重新核对 LayerFS 配置。只启动已批准的执行器。配置变更需重启相应进程。设备离线或缺少对应执行器时任务留在队列。不要把 `control.sock`、任何设备套接字或临时工作台暴露给其他用户。控制器假定同一系统账号下的进程均可信。只处理获准的数据和项目。

## 提交、跟踪和恢复

```sh
printf '{"id":"demo-001","project":"%s","provider":"pi","session":"review-a","prompt":"创建一个示例文件，写入 hello"}\n' "$PROJECT_ID" |
  ./easyfleet-server -dir "$STATE" submit
./easyfleet-server -dir "$STATE" tasks
./easyfleet-server -dir "$STATE" tasks demo-001
./easyfleet-server -dir "$STATE" -after 0 events demo-001
./easyfleet-server -dir "$STATE" cancel demo-001
```

- 提交编号由客户端生成。同编号、同内容重试返回原记录。同编号、不同内容会被拒绝。下一轮请换编号，保留会话名。
- 事件按 `cursor` 递增。将最后收到的值传入 `-after` 补读，每页最多 200 条。服务重启后仍可查询。确认收尾时同时检查状态和检查点，失败和取消也可能保存有效改动。
- 排队中的任务可以直接取消。执行中的任务由设备在下一次心跳或进度回报时收到取消请求。若执行先完成，保留实际结果。
- 超过 30 秒没有回报会标记为 `uncertain`，保留名额和会话顺序。原设备可在重新连接后继续上报。心跳持续失败约 20 秒后执行器会尝试停止本轮，单条事件的发送重试上限为 45 秒。未得到服务确认的事件可能丢失。切勿自动重发任务。
- 先核对设备进程和[现场恢复步骤](layerfs.md#单分支审查与恢复)。仅在确认执行器已退出且文件已保存后，运行 `./easyfleet-server -dir "$STATE" resolve demo-001`，把待核对任务标记为 `abandoned` 并释放名额。该命令不清理文件或重跑任务。
- 队列数据保存在私有目录内的 SQLite 数据库，包含任务正文和回复。停服后备份整个目录中的数据库及 WAL 文件，另行保留 LayerFS Store 和工具会话。恢复后不可在两台设备同时启动同一队列副本。

## 按项目切换和回退

1. 先以合成项目核验两个并发任务、一次续跑和取消。确认分支互不影响，原目录及 LayerFS main 未变。真实项目需单独授权工具、目录和模型。
2. 对首批项目暂停旧入口提交，确认旧队列、运行任务和自动化的状态。将项目 ID 以逗号分隔写入旧 EasyFleet 工作台网关环境变量 `FLEET_NATIVE_PROJECTS`，重启更新后的网关。该开关默认关闭。验证指定项目新建会话和追加消息返回 409，历史记录、取消和其他项目仍可用。
3. 为同一项目启动独立服务和执行器，在新工作台提交新任务。旧工作台不会代为转发或自动回落。开关只控制 EasyFleet 网关，不能阻止 Multica 原生客户端、Issue、自动化或其他直接入口。切换前需另行处理这些来源。没有自动迁移旧会话，也不会跨机复制项目。
4. 回退时先停止独立入口的新提交，核对所有已领取、排队和待核对任务，停用对应执行器并保留数据。再从旧网关移除该项目 ID，重启网关。不要在另一条通道重发结果不明的任务。

## 回归验收

以下测试使用合成项目。Pi 与 Codex 使用真实 CLI 和本机模拟模型，Antigravity 使用模拟 CLI。浏览器测试需要 Chrome 与 Playwright。

```sh
go test -race ./...
export FLEET_TEST_LAYERFS_BIN="$(command -v layerfs)"
export FLEET_TEST_CODEX_BIN="$(command -v codex)"
export FLEET_TEST_PI_BIN="$(command -v pi)"
export FLEET_TEST_SERVER_BIN="$PWD/easyfleet-server"
export FLEET_TEST_AGENT_BIN="$PWD/easyfleet-agent"
python3 tests/native_agent_test.py -v
node tests/native-queue.browser.cjs
FLEET_TEST_LOCAL=1 node tests/native-queue.browser.cjs
```
