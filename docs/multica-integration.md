# EasyFleet 如何复用 Multica 的调度能力

2026-12-14 · 接入前的源码评估。现行方案见[执行架构](execution-architecture.md)和[部署与回滚](deployment.md)。基线为 [Multica v0.15.1](https://github.com/multica-ai/multica/tree/v0.15.1)，提交 ad2c3d2f2bed6d0e07b7bb53973fab090d00680e。

## 建议

保留部署中的 Multica 服务、PostgreSQL 和每台机器上的 daemon。EasyFleet 独立编写聊天界面，在现有 Go 服务中增加一个小型客户端。第一版只开放一台指定设备的 Codex。原生 Multica 页面用于配置机器、诊断、处理复杂任务。运行中的 Multica 已经通过原生网页完成过远端只读派单，本次另用 CLI 查到了在线 Codex 和绑定的智能体。自定义客户端调用链、切换配置和项目目录仍需联调。

用户看到的默认界面只要「设备 · 工具 · 项目」和输入框。首行显示实际目标和当前模型，只有一项可用时无需选择。模型和思考强度放进展开菜单。每个会话显示实际执行设备、工作目录来源和状态，支持停止。多轮对话沿用同一目标。

## 一条消息怎么走

1. EasyFleet 把用户选择映射到已批准的 Multica 智能体。设备对应 daemon 注册，一个运行时对应机器上的某种工具，一个智能体绑定运行时及模型等配置。同名设备不能靠名称自动配对，保存 Bield 设备 ID 到 daemon ID 的显式映射，重新注册时重新确认。
2. Go 服务以用户身份创建会话并发消息。Multica 在后台创建任务，返回消息和任务标识。普通聊天无需先建看板工单，也无需中央模型再做一次委派。
3. daemon 优先通过 WebSocket 领任务，另有 HTTP 领取路径。数据库按运行时、状态和优先级选择任务，并发领取使用行锁。领取时组装智能体配置，在远端调用本机工具。断线恢复、进程管理、输出回传保留在上游。
4. EasyFleet 保存本地会话、远端会话、提交、消息及任务 ID 的关联。只同步自己创建且当前用户有权访问的会话。首版按需轮询，页面恢复后重新查询。以消息和任务终态共同判断结果，不能把队列为空当作成功。

对应源码：[路由](https://github.com/multica-ai/multica/blob/v0.15.1/server/cmd/server/router.go#L2955)、[聊天处理](https://github.com/multica-ai/multica/blob/v0.15.1/server/internal/handler/chat.go#L943)、[受理结果](https://github.com/multica-ai/multica/blob/v0.15.1/server/internal/service/chat_submission.go#L24)、[领取 SQL](https://github.com/multica-ai/multica/blob/v0.15.1/server/pkg/db/queries/agent.sql#L854)、[daemon 客户端](https://github.com/multica-ai/multica/blob/v0.15.1/server/internal/daemon/wsrpc.go#L374)、[运行参数](https://github.com/multica-ai/multica/blob/v0.15.1/server/internal/handler/daemon.go#L3447)。

## Go 客户端需要的接口

这些是 v0.15.1 自带客户端所用的 REST 接口。按版本锁定，用契约测试防止升级后静默出错。不要直接读写 Multica 数据库，也不要在 EasyFleet 实现 daemon 通信协议。

| 操作 | 上游路径 | 注意事项 |
| --- | --- | --- |
| 发现可用目标 | GET /api/runtimes 和 /api/agents | 在服务端按已批准的设备、工具、智能体过滤 |
| 发现模型 | POST /api/runtimes/{runtimeId}/models | 可能命中缓存，未完成时 GET 同路径加 /{requestId}。列表可见不保证账号能调用 |
| 选择项目 | GET /api/projects/{id}/resources | 核对项目、daemon 与目录的绑定 |
| 建会话 | POST /api/chat/sessions | agent_id、title、可选 project_id。超时先核对，不盲目重建 |
| 发消息 | POST /api/chat/sessions/{id}/messages | content、submission_id、steer。生成 UUID 并先保存，同一次重试复用。首版显式设 steer=false，上一轮未结束时禁用重复提交 |
| 恢复与进度 | GET /api/chat/sessions/{id}/messages/page 和 /pending-task（同一会话下） | 按消息 ID 去重，区分排队、执行、失败和连接中断 |
| 执行记录 | GET /api/tasks/{taskId}/messages | 仅在展开详情时读取，按需显示摘要 |
| 停止 | POST /api/tasks/{taskId}/cancel | 先校验任务归属，确认取消结果后再显示已停止。取消不会撤回已经写入的文件 |

鉴权参考 [Auth](https://github.com/multica-ai/multica/blob/v0.15.1/server/internal/middleware/auth.go#L192) 和 [工作区解析](https://github.com/multica-ai/multica/blob/v0.15.1/server/internal/middleware/workspace.go)。候选方案为 Go 服务使用单独签发且允许 REST 的个人令牌与 X-Workspace-Slug。需先验证账号和会话归属，受限令牌可能被拒。服务端通过密钥库注入，禁止把令牌下发浏览器、写入仓库或复用设备登录信息。现有 EasyFleet 多客户端共享历史，执行入口应单独授权，先只允许本人指定的客户端。只暴露必要操作，禁止通用 API 转发。

## 三个限制

- **模型切换**。建会话和发消息的请求都没有逐条 model 或 thinking_level。少数常用组合可以预设不同智能体，前端只展示可用组合，切换时显式新开会话。不要在每次发送前临时 PATCH 同一个智能体，另一会话或排队中的任务可能读到修改后的设置。若必须原会话逐条切换，再评估从请求、持久化、任务领取到模型会话恢复的全链路改造。
- **工作目录**。使用 [项目本地目录资源](https://github.com/multica-ai/multica/blob/v0.15.1/server/internal/handler/project_resource.go#L125) 关联 daemon_id 和 local_path。无项目显示「独立工作区」。in_place 会影响真实目录，worktree 需要合适的 Git 仓库。聊天存在[跳过路径互斥的路径](https://github.com/multica-ai/multica/blob/v0.15.1/server/internal/daemon/daemon.go#L7010)，不能承诺并发写入安全。先用测试项目验证实际 pwd 和写入边界。
- **自动分配**。领取查询已有指定运行时。跨设备选择放在创建会话之前，先按项目是否可用、工具、模型、权限和在线状态过滤，再按队列和负载排序。现阶段仅一个目标，不需要调度算法。指定设备离线时明确提示，不擅自切换机器或重复执行。

## 对 EasyFleet 的改动边界

- [main.go](../main.go) 的 start → run → ask 是监控问答，依赖 Bield 快照并调用中央模型。保持 POST /api/jobs 现状。新增独立的执行路由和 Go 适配器，确保监控临时故障不会阻止指定机器执行。运行状态以 Multica 为准，不能用现有本地 goroutine 是否结束推断远端完成。
- [web/app.js](../web/app.js) 的 composer 新增明确的「设备问答 / 远程执行」选择。默认保留只读语义，禁用把「全部设备」解释成批量执行。切换目标提示是否新开会话。
- 第一轮验收用指定设备执行只读主机名和工作目录查询。核对进程和回传结果，再测页面刷新、重复提交、取消、设备离线、未授权客户端、配置切换互不影响。若失败，关闭执行入口即可，原网页与监控功能继续工作。

## 复用与发布

优先复用运行中的服务。单独抽走领取逻辑仍依赖 PostgreSQL 查询、身份与项目校验、运行时协议、任务状态和恢复机制。值得独立实现的是目标映射、模型预设、界面和自动选择规则。

本方案的远程执行能力基于 [Multica](https://github.com/multica-ai/multica)。其 [v0.15.1 许可](https://github.com/multica-ai/multica/blob/v0.15.1/LICENSE) 含附加条件。独立编写界面，保留上游声明与 [NOTICE](https://github.com/multica-ai/multica/blob/v0.15.1/NOTICE)，上线时在用户文档中注明依赖并链接上游。发布自写客户端源码与向第三方托管服务是不同情形。若分发上游或衍生代码，需核对完整许可与声明要求，排除单独许可的 ee 目录。面向第三方提供托管服务或商业嵌入前另行核对商业授权。

## 只读验证记录

通过同一工作区官方 CLI 的 runtime list 和 agent list JSON 输出做内存匹配。现场有 4 个运行时和 1 个智能体，唯一匹配的 Codex 在线，模型为 gpt-6-luna，思考强度为 low。device_info 是显示文本，不能当结构化设备标识使用。

试验先以人工确认的智能体建立预期绑定，再核对 workspace_id、daemon_id、runtime_id、智能体 ID、provider、model 和 thinking_level，同时检查在线、已绑定、未归档且唯一。只在内存中模拟离线、daemon 更换、工具变化、工作区不符、模型变化、归档、解绑和重复匹配，8 种情况均拒绝选择。未改动线上设备或发起任务。这验证了选择逻辑的可行性，未验证 Bield 映射、独立客户端的鉴权或完整收发链路。

## Fork 实验计划

[个人 Fork](https://github.com/nightgopher/multica) 保留官方主线。实验分支 experiment/personal-workspace 从 v0.15.1 开始，和现有部署对齐。先对比改造原生聊天页与独立接入两种方案，沿用同一组验收条件。第一轮只做指定设备，不必搭建第二套调度服务。

| 场景 | 操作与通过条件 | 当前证据 |
|---|---|---|
| 指定设备 | 从首页选定目标，在独立目录查询主机名和当前路径。核对执行机器和实际进程目录，原网页收到结果 | 原生任务页已通过，个人模式待测 |
| 选择模型 | 在同一台机器上准备两组账号可用的配置，交替发送只读请求。核对执行记录中的实际模型和思考强度，检查原会话配置没有改变 | 待测，不能只问模型自报身份 |
| 指定项目 | 在两台机器上准备同名测试项目，各放不同标记，读取标记并核对目录。没有绑定时提示选择项目 | 待测 |
| 断线与重连 | 用独立测试节点断网后派单，观察能否明确提示离线。重连和刷新后核对任务没有重复执行或换机 | 离线筛选仅内存模拟通过 |
| 自动选择 | 只有同时满足项目、工具、模型和权限的节点才可入选。显示实际机器，后续对话沿用它 | 至少两台可用执行设备后再测 |

每轮记录从首页到发出任务的点击数、首次反馈与完成耗时、审批次数、实际执行位置和失败提示。对比时使用相同设备、模型和任务，避免把网络和模型差异归因于界面。公开记录使用示例名称，去掉真实路径、域名、设备和会话标识。
