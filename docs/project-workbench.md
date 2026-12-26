# 项目工作台

在自己创建的私有项目中打开任一对话。桌面端点击右上角侧栏按钮，手机端打开右侧抽屉。临时会话默认收起执行信息。

## 从待办到验收

1. 在「任务 → 设置仓库」保存 HTTPS 仓库地址。支持 GitHub、GitLab.com 和管理员指定的一个自建 GitLab 域名，可填多层群组。标题、编号和负责人筛选仅作用于当前页。点刷新重新读取。
2. 打开 Issue 原文确认范围，再点「委派 Agent」。核对目标设备、模型、实际仓库和发送内容。默认请求独立工作树，也可选 Codex 只读分析。执行方式只用于首轮，继续时核对当前工作目录。首次委派生成独立会话，同一项目和仓库的同一编号只能保留一个关联。解除关联会保留对话。
3. 在「变更」查询开放的 PR/MR 和 CI，在「关联委派」中选任务。也可从任务直接填变更编号。GitHub 展示检查运行，GitLab 展示最新流水线，实际合并条件请在仓库核对。人工验收仅改变 EasyFleet 记录。本机归档可以取消勾选，归档后可从侧栏「归档」恢复。撤销验收不会重置本机归档。
4. 「定时巡检」预填只读任务。选择执行配置、时间和时区，预览后才创建。另有按 agent-ready 标签处理至草稿 PR 的可选指令模板。模板是给 Agent 的指令，无法替代仓库权限或运行隔离。请使用低权限账号及独立工作树。未验证可信维护者、已有处理或仓库归属时只报告。工作台不自动合并或部署。

公开仓库按需匿名读取，可能限流。服务端可用 FLEET_GITLAB_HOST 指定自建域名。私有访问须同时指定 FLEET_FORGE_OWNER（用户 ID）、FLEET_FORGE_REPO（完整仓库地址）和 FLEET_FORGE_TOKEN（只读 Bearer 令牌），一组配置只授权一个用户的一座仓库。令牌由部署环境提供，不要放在仓库地址里。工作台只保存个人绑定和关联信息，不保存仓库内容。

## 从消息分叉

点消息下方「分叉」。检查可编辑的上下文，默认取截至该消息的正文末尾 12000 字，不复制附件、工具调用、原会话的模型状态或未提交的文件。选择目标设备和模型，输入新要求。并行任务最多四个，只能用只读分析或独立工作树。分支可在侧栏展开，主线的「汇总」会将选中分支的最后回复摘录到输入框，最多六条，每条 1800 字。发送前可以编辑。

## Quiet 与消息

- 「资料」填写 Quiet 显示的相对路径，例如 `knowledge-base/示例项目`。选择有权访问该库的设备。Mini 的内置来源只开放 personal-vault。绑定不会授予权限，也不会自动移动仓库文件。
- 可预览项目资料、引用到草稿。助手回复和 Markdown 附件可经「存入 Quiet」预览后新建。检查来源、目录和正文，单次正文上限 13500 字节，同名即停止。原附件是历史快照，后续编辑在 Quiet 完成。写入已开启云同步的库会受该库现有同步策略影响。
- 「资料 → 微信与飞书」只取选定群的消息。飞书复用已有授权。微信需在工作台绑定的目录服务 Mac 上安装 wx4-mcp 并已有可读快照。由设备所有者为已授权的私有项目设置 `~/.config/easyfleet/product/<项目UUID>.groups.json`，格式为 `{"示例群":"123@chatroom"}`，仅本人可读。缺少映射时不读取。只调用 wechat_history，最近七天最多二十条文字，不操作微信。勾选或点击摘录后核对脱敏，整理为需求草稿，再自行确认是否发送给 Agent。将私有材料发到公开 Issue 前应单独审阅。

## 本地映射与局域网同步

「资料 → 本机映射与同步」下载 project_knowledge.py。以下命令从 EasyFleet 源码根目录演示，也可以换成下载的脚本路径。需要 Python 3.9 以上。映射需 Git 和 Quiet CLI，局域网同步需 Syncthing 2.x。两项可以单独使用。

```sh
python3 deploy/project_knowledge.py map --project "$HOME/Projects/example" --folder 'knowledge-base/示例项目'
```

确认目标后加 `--apply`。脚本在项目根目录创建 knowledge 软链接，并加入本地 Git 排除规则。仓库中已有同名文件时停止。映射让获准读取该目录的工具接触文档，不能用 Git 忽略规则做权限隔离。解除时只移除软链接，并核对本地 info/exclude。

**局域网同步只用全新、未接入云盘的空目录**。每台设备各自初始化，在可信渠道核对彼此的设备 ID。以下为示例，第二台电脑需对调 IP 并换成第一台的 ID。

```sh
profile="$HOME/.local/share/example-private-sync"
mkdir -m 700 "$HOME/ExampleShare"
python3 deploy/project_knowledge.py init --home "$profile"
python3 deploy/project_knowledge.py pair --home "$profile" --folder "$HOME/ExampleShare" \
  --id example --listen 192.168.1.10:26000 --peer '对端设备ID=192.168.1.11:26000'
```

预览后在 pair 命令末尾加 `--apply`。两端配置完毕后分别运行下面的命令，按 Ctrl+C 停止。先用无敏感内容的示例确认。不要同时启用云同步或加入软链接。仅分享顶层小写扩展名 md、png、jpg、jpeg 和 pdf。修改与删除会双向传播，独立备份仍然必要。此工具不复制 Quiet 数据库、账号或授权文件。需要在 Quiet 中使用时单独接入专用目录。

```sh
python3 deploy/project_knowledge.py serve --home "$profile"
```

配置使用固定私网地址，关闭发现、中继、NAT、GUI 和自动升级。请根据网络要求设置主机出站限制。选项说明见 [Syncthing 配置参考](https://docs.syncthing.net/users/config.html)。

## 管理 Mac 与发布

在有权限的 Mac 上打开「设备中心 → Linux 设备 → 接入调度 · 管理 Mac」。先核对目标 SSH 主机密钥和非 root 账号，按检测、注册、状态检查的顺序复制命令到管理 Mac 终端执行。目标需要已入网，私网 SSH、Python 3、Tailscale 和 Multica 服务访问均须就绪。需要交互登录时由设备所有者完成。刷新后确认设备和工具在线再选择。向导不会自动放开网络或传递本机凭据。

发布时同步更新 cmd/preview、前端和获准使用的目录服务 deploy/directories.py。外层网关若只放行 dispatch.js，按 inbox.js、desk.js、dispatch.js 的顺序用换行和分号拼接，发布版首页只加载合并后的 dispatch.js 一次。保留原二进制和静态文件作回退。通过工作台公开入口校验部署文件，使用合成数据验证交互。
