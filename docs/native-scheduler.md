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

同一台设备上，同一个项目、工具和会话名沿用同一分支及工具会话。选「继续会话」再提交一轮，或用「新任务」生成不同的会话名以并行执行。切换工具会建立独立的工作分支。工作台显示最近 100 项，命令行可按提交编号读取更早的记录。连接标记只说明控制台能访问服务，模型和设备是否可用以实际任务为准。

## 分开运行服务和执行器

适用于多个项目或单独设置工具路径、模型和超时。与单机模式二选一。不要让两个控制器使用同一个目录。仅支持同一信任范围的私有 Unix 套接字，没有面向公网的任务 API。以下示例在同一台主机上运行，分开启动服务、执行器和临时工作台。

创建私有的 `routes.json`。同一个项目 ID 可以同时登记在多台设备上，每台设备单独配置可用工具和并发额度。设备上的所有工具共用 1 到 4 个名额。空对象 `{}` 让队列待命，仅开放私有控制套接字。下面是合成示例，工具清单只表示允许的范围，不代表已上线。

```json
{
  "mini": {
    "slots": 2,
    "projects": {"11111111-2222-3333-4444-555555555555": ["codex", "antigravity"]}
  },
  "alice": {
    "slots": 1,
    "projects": {"11111111-2222-3333-4444-555555555555": ["codex"]}
  },
  "mac": {
    "slots": 2,
    "projects": {
      "11111111-2222-3333-4444-555555555555": ["pi", "codex"]
    }
  }
}
```

独立工作台先选项目，再选执行设备和工具。多台设备可选时需要明确指定。下列命令只启动示例中的 `mac` 执行器。其他设备需独立接入并完成验收，登记路由不会创建目录、同步仓库或启动远程进程。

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
printf '{"id":"demo-001","device":"mac","project":"%s","provider":"pi","session":"review-a","prompt":"创建一个示例文件，写入 hello"}\n' "$PROJECT_ID" |
  ./easyfleet-server -dir "$STATE" submit
./easyfleet-server -dir "$STATE" tasks
./easyfleet-server -dir "$STATE" tasks demo-001
./easyfleet-server -dir "$STATE" -after 0 events demo-001
./easyfleet-server -dir "$STATE" cancel demo-001
```

- 命令行的 `device` 指定执行设备。旧客户端省略时，仅在项目和工具恰好匹配一台设备且没有切换原会话设备的风险时接受。不同设备上的同名会话彼此独立。设备断线不会自动改派。
- 提交编号由客户端生成。同编号、同内容重试返回原记录。同编号、不同内容会被拒绝。下一轮请换编号，保留会话名。
- 事件按 `cursor` 递增。将最后收到的值传入 `-after` 补读，每页最多 200 条。服务重启后仍可查询。确认收尾时同时检查状态和检查点，失败和取消也可能保存有效改动。
- 排队中的任务可以直接取消。执行中的任务由设备在下一次心跳或进度回报时收到取消请求。若执行先完成，保留实际结果。
- 超过 30 秒没有回报会标记为 `uncertain`，保留名额和会话顺序。原设备可在重新连接后继续上报。心跳持续失败约 20 秒后执行器会尝试停止本轮，单条事件的发送重试上限为 45 秒。未得到服务确认的事件可能丢失。切勿自动重发任务。
- 先核对设备进程和[现场恢复步骤](layerfs.md#单分支审查与恢复)。仅在确认执行器已退出且文件已保存后，运行 `./easyfleet-server -dir "$STATE" resolve demo-001`，把待核对任务标记为 `abandoned` 并释放名额。该命令不清理文件或重跑任务。
- 队列数据保存在私有目录内的 SQLite 数据库，包含任务正文和回复。停服后备份整个目录中的数据库及 WAL 文件，另行保留 LayerFS Store 和工具会话。恢复后不可在两台设备同时启动同一队列副本。

## 原看板切换与回退

在个人私网工作台使用。原网址和布局不变。Multica 继续提供登录、项目权限、设备与模型预设、历史聊天。新会话的创建、消息、排队、进度和取消走 EasyFleet。新会话 ID 以 `efc-` 开头，任务 ID 以 `eft-` 开头。选中项目的旧会话切为只读，原生任务不会自动转发到 Multica。未选中的项目保留原路径。

### 首批范围

- 只选择当前账号拥有且未归档的私有项目。工作台和队列通过私有控制套接字通信。每台执行设备使用专属的设备套接字，执行器在项目所在机器上运行。跨机使用前需独立授权和建立私有连接，只让对应执行器访问自己的设备套接字。没有完成各目标设备的接入和验收前，保留项目原调度。
- 支持内置 Pi、Codex、Antigravity 的文本任务。使用私有预设、固定模型和默认思考强度。新任务使用 LayerFS。同一项目可配置多个设备。每轮由服务端核对私有预设、设备 ID 和当前项目的本地目录绑定。原生会话固定在创建时选定的设备，换设备请新建会话。队列不会迁移工具历史、未提交改动或分支。附件、临时调整思考强度、只读提问、插队和中途补充尚不支持。首次使用反重力需在目标机验证真实账号。
- 原生调度仅覆盖看板聊天入口。Multica 客户端、Issue、自动化、管家、专家等其他入口要分别处理，避免同一工作被重复提交。切换不迁移历史上下文。保持 Multica 运行。

### Mini 上的用户服务

先按[发布步骤](deployment.md#发布)备份工作台二进制、静态资源、网桥、用户单元及工作台配置，保留其他服务。升级工作台、`web/dispatch.js`、`easyfleet-server` 和 `easyfleet-agent` 至同一版本，二进制放在 `~/easyfleet/workbench/`。先不改工作台开关。

1. 核对项目资源、授权目录、分支和设备 ID。先用合成项目完成并行、续聊和取消。确认 Linux 上可运行 LayerFS，Pi 和反重力还需可用的 `/usr/bin/bwrap`。为每款工具准备专用目录和已批准的模型配置，禁止复制个人凭据。
2. 将两个 `deploy/easyfleet-native*.service` 安装到 `~/.config/systemd/user/`。在 `~/.config/easyfleet/routes.json` 设置设备、项目、工具、模型。示例中的设备键替换为原看板执行端的真实 daemon ID，项目键替换为获准项目 ID。模型名必须与看板私有预设和 Agent 的 `-model` 完全相同。键缺失会拒绝创建原生会话。示例中的值仅作示意。

```json
{
  "device-id": {
    "slots": 2,
    "projects": {"project-id": ["pi"]},
    "models": {"pi": "provider/model"}
  }
}
```

3. 每个项目和工具组合使用一个独立的实例文件。例如 `~/.config/easyfleet/workers/demo-pi.env`，权限 0600。使用真实绝对路径，确保 PATH 能找到所选工具和依赖。

```ini
DEVICE=device-id
PROJECT=project-id
PROVIDER=pi
PROVIDER_HOME=/home/example/ef-pi
MODEL=provider/model
SLOTS=2
FLEET_LAYERFS_CONFIG=/home/example/ef-device.json
PATH=/home/example/.local/bin:/usr/local/bin:/usr/bin:/bin
```

4. 启动私有服务。检查日志确认执行器没有重复重启、模型不匹配或目录错误。用合成项目通过本机控制台提交任务，确认真实结果及检查点。设备注册在线并不能证明 Agent 正在领取任务。

```sh
systemctl --user daemon-reload
systemctl --user enable --now easyfleet-native.service easyfleet-native-agent@demo-pi.service
systemctl --user is-active easyfleet-native.service easyfleet-native-agent@demo-pi.service
```

5. 核对旧队列、运行任务、自动化和所有直接入口，暂停新提交。仅对完成验收的项目，在 `~/easyfleet/workbench.env` 配置以下三项。每台设备分别使用真实的 daemon ID，不能用显示名代替。所有者为登录用户 ID，套接字为同一用户的绝对路径。项目 ID 以逗号分隔。只设置项目列表会进入停收模式，旧入口拒绝写入。

```ini
FLEET_NATIVE_OWNER=user-id
FLEET_NATIVE_SOCKET=/home/example/.ef-queue/control.sock
FLEET_NATIVE_PROJECTS=project-id
```

6. 在空闲窗口执行 `systemctl --user restart easyfleet-workbench`，刷新原网址。检查旧历史、未切换项目和监控，再从已切换项目新建对话。验证消息仅入原生队列一次，设备和模型正确，刷新后可续聊和取消。不要将控制套接字、工具目录或模型凭据暴露到网站。

### 回退

暂停发送，核对已领取、排队和待核对任务。让运行中的任务完成，逐项确认取消和检查点。清空 `FLEET_NATIVE_PROJECTS`，保留所有者、套接字及队列服务并重启工作台。新任务恢复原路径，既有原生会话只读。若网关本身异常，恢复成套工作台备份和原配置。保留队列数据库、LayerFS Store 及工具会话，不要重发结果不明的任务。

## 回归验收

以下测试使用合成项目。Pi 与 Codex 使用真实 CLI 和本机模拟模型，Antigravity 使用模拟 CLI。浏览器测试需要 Chrome 与 Playwright。

```sh
go test -race ./...
export FLEET_TEST_LAYERFS_BIN="$(command -v layerfs)"
export FLEET_TEST_CODEX_BIN="$(command -v codex)"
export FLEET_TEST_PI_BIN="$(command -v pi)"
export FLEET_TEST_SERVER_BIN="$PWD/easyfleet-server"
export FLEET_TEST_GATEWAY_BIN="$PWD/workbench"
export FLEET_TEST_AGENT_BIN="$PWD/easyfleet-agent"
go build -o "$FLEET_TEST_GATEWAY_BIN" ./cmd/preview
python3 tests/native_agent_test.py -v
node tests/native-workbench.browser.cjs
node tests/native-queue.browser.cjs
FLEET_TEST_LOCAL=1 node tests/native-queue.browser.cjs
```
