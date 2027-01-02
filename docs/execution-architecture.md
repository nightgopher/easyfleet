# EasyFleet 执行架构

私网工作台默认通过 Multica 调度任务。启用 LayerFS 后，Codex、Pi 和 Antigravity 的多个会话可以在同一设备上共享项目基线，各自在独立分支中工作。设备端仍由定制的 Multica daemon 启动对应工具。[本机 EasyFleet Agent](easyfleet-agent.md) 也可从命令行直接启动三种工具，独立运行一批任务。

要发起任务，请看[项目工作台](project-workbench.md#从消息分叉)。要配置执行设备，请看[LayerFS 使用与运维](layerfs.md#启用)。

## 独立任务工作台

[独立调度服务](native-scheduler.md)自带本机控制台，持久保存提交、执行状态和按序事件。同一项目可登记多台设备。任务固定交给所选设备，通过各自的私有套接字领取，设备间并发额度相互独立。原看板可按项目[接入原生队列](native-scheduler.md#原看板切换与回退)，继续通过 Multica 验证身份与项目权限。

```mermaid
flowchart LR
    UI[本机任务工作台或命令行] --> S[EasyFleet Server]
    W[原看板网关] -->|已切换项目新对话| S
    W -->|身份、项目、历史和未切换项目| M[Multica]
    S <--> DB[(SQLite 队列和事件)]
    A[EasyFleet Agent] -->|领取、心跳、进度和结果| S
    S -->|任务或取消请求| A
    A --> P[Pi / Codex / Antigravity]
    P --> L[LayerFS 会话分支和检查点]
```

## 现有私网工作台

下图以工作台一次分叉两个任务为例。工作台依次提交两条请求，设备配额决定两个任务能否同时运行。

```mermaid
flowchart TD
    UI[EasyFleet 工作台] --> Gateway[EasyFleet Go 网关]
    Gateway --> Server[Multica 会话与任务队列]
    Server --> Device[设备上的定制 Multica daemon]
    Device --> Plan[校验项目绑定与执行方式]
    Plan --> Store[本机 LayerFS Store]
    Store --> A[会话 A 的独立分支]
    Store --> B[会话 B 的独立分支]
    A --> C[Codex 修改前端]
    B --> D[Codex 补测试]
    C --> E[检查点 A]
    D --> F[检查点 B]
    E --> Review[设备端试合并]
    F --> Review
    Review --> Check[审查差异并运行测试]
    Check -->|人工确认| Main[更新 LayerFS main]
```

| 组件 | 负责的工作 | 代码入口 |
| --- | --- | --- |
| 工作台 | 选择设备和执行方式、建立分叉关系、显示检查点、生成审查命令 | [dispatch.js](../web/dispatch.js)、[desk.js](../web/desk.js) |
| 工作台网关 | 转发获准的会话操作，处理项目和会话上下文 | [cmd/preview](../cmd/preview/) |
| Multica 服务与执行端 | 调度、领取、取消、进程管理、回传消息和任务状态 | [定制执行端构建脚本](../deploy/build_multica_peer.py) |
| EasyFleet 调度逻辑 | 在申请目录锁前选择执行方式，清除不适用的旧工作目录和检出提示 | [schedule.go.tmpl](../deploy/multica/schedule.go.tmpl) |
| LayerFS 工作空间 | 校验本机配置、占用会话分支、挂载或导出、保存和校验检查点 | [workspace.go](../internal/layerfs/workspace.go)、[mount.go](../internal/layerfs/mount.go) |
| 本机 Agent | 读取任务、恢复对话、调用对应工具、回传事件 | [命令入口](../cmd/easyfleet-agent/)、[执行器](../internal/agent/) |
| 审查工具 | 核实检查点版本，建立独立审查分支，遇到冲突停止 | [layerfs_review.py](../deploy/layerfs_review.py) |

### 三种容易混淆的操作

- **对话分叉**会复制经过确认的背景。新会话的文件从 LayerFS 的 `main` 创建，不会继承父会话尚未发布的改动。
- **保存检查点**只更新该会话的分支。一个分支同时只允许一个任务写入。取消或失败后也可能保存部分进展，需单独核对任务状态。
- **发布审查结果**会更新 LayerFS 的 `main`，影响此后新建的分支。要把改动交付到 Git 仓库，还需导出审核过的文件，在 Git 中测试并提交。工作台当前只生成试合并命令，运行和发布由操作者在执行设备上完成。

LayerFS 负责文件隔离。原生挂载和目录导出都无需 Git Worktree。进程权限由执行器和系统沙箱限制。其他项目和任务的目录选择见[执行方式对照表](layerfs.md#哪些任务走-layerfs)。

## 独立执行端迁移计划

目标是让新任务可以由 EasyFleet 独立执行，同时保留 Multica 兼容通道。前两阶段已提供本机实现和[集成测试](../tests/native_agent_test.py)。第三阶段已有静态设备授权和任务历史，第五阶段已有按项目停收旧消息的开关。多用户身份、设备注册、原有历史迁移和独立工作台内的合并审查尚未完成。

| 阶段 | 能力 | 验收条件 |
| --- | --- | --- |
| 1. 本机 EasyFleet Agent | 从定制 daemon 中提取工作空间逻辑，直接驱动 Codex App Server、Pi 和 Antigravity CLI | 不连接 Multica，在合成项目上运行两个任务，分别回传输出、保存检查点，能按会话继续工作 |
| 2. 队列与恢复 | 由 EasyFleet Server 记录任务归属、并发额度、事件顺序和取消请求 | 重复提交只执行一次，设备断线后可补读事件，取消后能定位已保存的改动或待恢复现场 |
| 3. 设备和会话 | 管理设备注册、项目授权、会话归属和历史记录 | 未授权设备无法领取任务，撤销授权后不能继续访问项目，切换设备不会自动复制文件 |
| 4. 协作审查 | 在工作台查看文件差异、处理冲突、确认发布和恢复 | 版本发生变化时要求重新审查，冲突时保留源分支，未经确认不更新基线 |
| 5. 分批迁移 | 按项目切换新任务的执行通道，保留历史记录和回退入口 | 每个任务只有一个执行端领取，切回原通道时不会重跑已完成任务 |

迁移时先为单个项目启用新通道。已领取的任务由原执行端收尾。结果不确定时先核对任务记录和分支状态，再决定是否重新提交。历史方案可查阅 [Multica 接入评估](multica-integration.md)。
