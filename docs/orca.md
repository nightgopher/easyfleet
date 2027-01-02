# 用 Orca 运行项目会话

EasyFleet 看板保留原有登录和项目入口。工作台通过 Multica 核对身份、私有预设和设备目录，EasyFleet Server 负责排队和取消。Orca 在执行设备上为每个新会话创建 Git 工作树，每轮启动独立终端。Codex、Pi 或 Antigravity CLI 在终端中运行，后续对话复用工具自己的会话 ID。

## 使用

1. 在已接入的私有项目里新建对话，手动选择已启用的设备、工具和模型。保留默认思考强度。
2. 发送普通文字。执行中和回复的工具名称旁会出现 **Orca**。首次发送附件、目录指令、专家上下文或使用自动选择会沿用原有分流逻辑。旧会话保持原执行路径。
3. 在原会话继续提问，或同时新建两个会话处理不同任务。同一会话按顺序执行。设备的总并发额度和各工具的执行器额度同时生效。
4. Orca 会话不能中途加附件、改变思考强度或切换目录模式。需要这些功能时新建相应会话。设备离线时先核对任务状态，避免在其他设备重复执行。

## 启用一个设备

先按[独立调度](native-scheduler.md)启动私有队列，配置设备、项目、工具和模型。为工作台设置 `FLEET_NATIVE_OWNER` 和 `FLEET_NATIVE_SOCKET`，后者指向控制套接字。执行设备只接入本设备的 Unix 套接字。不要把控制套接字、Orca 服务或模型授权暴露给浏览器。

在工作台服务上设置 `FLEET_ORCA_ROUTES`，值为私有 JSON 文件的绝对路径。以下示例只选择一个预设。每个项目与预设组合只配一条记录。路径必须等于该项目在执行设备上唯一登记的本地仓库根目录。仅做定向切换时，保持该项目在 `FLEET_NATIVE_PROJECTS` 列表之外。

```json
[
  {
    "project": "demo",
    "agent": "private-pi-preset",
    "device": "mac",
    "provider": "pi",
    "model": "fixture/sample",
    "path": "/Users/demo/Projects/example"
  }
]
```

将示例值换为实际 ID、模型和规范化路径。在执行设备上安装 Orca CLI，启动仅监听回环地址的专用实例，登记本地 Git 仓库。确认对应工具已获准在本机账号下使用。执行器与 Orca 服务使用同一专用运行目录。示例的两个命令分别由服务管理器托管。

```sh
umask 077
export ORCA_USER_DATA_PATH="$HOME/.local/share/easyfleet-orca/runtime"
export ORCA_SERVE_RUNTIME=orcad
"$ORCA_CLI" serve --bind 127.0.0.1 --refuse-public --no-pairing

./easyfleet-agent -queue "$DEVICE_SOCKET" -project demo -provider pi \
  -model fixture/sample -slots 2 -home "$HOME/.local/share/easyfleet-orca/sessions" \
  -orca "$ORCA_CLI" -orca-repo /Users/demo/Projects/example -orca-base origin/main
```

`ORCA_CLI` 和 `DEVICE_SOCKET` 需为绝对路径。Orca 模式下 `-home` 指向仓库外、权限为 0700 的会话状态目录，工具使用本机用户环境。只接入信任的项目和账号，Git 工作树不提供系统级权限隔离。不同工具分别启动执行器，匹配队列模型。每组设备、项目、工具和模型只启用一种执行后端，避免其他执行器领取同一组任务。

## 验收与恢复

- 检查本地基准引用，例如 `git rev-parse --verify origin/main`。工作树从该引用创建，执行器不会自动拉取远端或带入原目录未提交的改动。
- 用合成数据验证两个并发会话能在各自目录写入同名文件，续聊能分别读回。再取消含延迟写入的任务，等到计划写入时间之后确认没有新文件。
- 本地分支为 `ef-<摘要>`。每轮在确认进程停止后尝试用临时索引保存 Git 树。可用 `git for-each-ref refs/easyfleet/` 列出检查点，用 `git diff HEAD <树对象ID>` 在相应工作树审阅。检查点不收录未跟踪且被忽略的文件，也不会自动提交、推送或合并。避免向工作树写入凭据。
- 若停止未确认或检查点保存失败，执行器可能留下 `.json.busy` 目录。先核实队列、Orca 终端、进程和工作树，保留现场并备份改动。只有确认该轮已停止且绑定正确后才可解除对应锁，禁止批量清锁或直接重放。
- 回退时原子替换路由文件为 `[]`，或仅移除目标条目。新会话沿用之前的分流，已撤回的 Orca 会话保留为只读。等任务结束或确认取消后再停止执行器、设备通道与 Orca 服务。保留队列数据库、会话状态和工作树。重新启用时先核对原设备、模型和目录绑定。
