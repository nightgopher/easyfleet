# Linux 服务器接入 EasyFleet

## 首次接入

1. 在 **设备中心 → 新设备接入** 选择「复制仅监控命令」或「选择接入能力」。可选择多台 SSH 来源设备，也可单独选择 Magpie 或 Multica。
2. 在可信管理机终端运行复制的命令。输入已验证的 SSH 目标和唯一设备名。设备名使用 1 至 63 位小写字母、数字或中划线，首尾不能是中划线。
3. 等待助手安装 Tailscale、注册节点并启动采样。若选择了额外访问，核对终端显示的方向和服务，输入目标私网 IP 确认。取消这一步会保留已经完成的监控接入。
4. 回到设备中心查看在线状态和采样时间。按下表分别验证需要的能力。

| 要验证的能力 | 成功标准 |
| --- | --- |
| 基础监控 | 采样每约 30 秒更新，历史曲线出现新点 |
| 开发机向服务器部署 | 从每台获准设备用自己的部署账号登录，在约定目录内上传并运行临时脚本，完成后删除测试文件 |
| 服务器调用 Magpie | 使用已授权的模型完成一次合成请求。未带凭据返回 401 只说明到达鉴权入口 |
| 服务器调用 Multica | 独立登录后验证目标工作区。若需接收任务，按 [Multica 集成指南](multica-integration.md) 注册并验证运行端 |

## 准备条件

支持 Ubuntu 22.04 / 24.04、Debian 12 / 13。管理机需能直连 EasyFleet，具备 Python 3、curl、shasum、已核验的目标 SSH 主机密钥及 Headscale 管理连接 `seoul-tunnel`。配置额外访问还需要 `mini-via-seoul`。目标机需要 systemd、/dev/net/tun、Python 3、curl、gpg、apt，以及 root 或非交互 sudo。

也可下载 Linux 接入助手，保留原文件名。以下命令只接入监控。

```sh
python3 ~/Downloads/easyfleet-linux.py user@host example-node
```

如果发现已有 Tailscale 或同名节点会停止。对助手创建的节点，使用原来的名称和 SSH 目标可重试。一次性授权由管理机通过 SSH 申请，五分钟过期，直接通过标准输入交给目标机，不写入下载文件。注册后节点保持有效，退役时要在 Headscale 单独移除。不要把管理权限、模型凭据或 Bield 管理令牌发给被监控服务器。

## 为已有服务器调整访问

**勾选结果会替换整套访问规则。** 给第二台开发机授权时，保留原开发机和仍需使用的服务，新增勾选第二台设备。无需重复注册服务器。全部取消后再应用可恢复仅监控。

每台开发机应使用独立 SSH 密钥，私钥保留在本机。服务器管理员只登记公钥，按来源限制登录，并给部署账号分配必要目录的写入权限。助手不会创建部署账号、分发私钥或授予 sudo。撤销开发机时，同时清理其公钥和服务凭据。



打开服务器详情的「配置访问」。复制命令并在管理机执行，使用独立于 Tailscale 的 SSH 管理地址，核对设备 ID、来源和服务后输入目标私网 IP。已接入设备可先只读预演。将下面的变量替换为实际节点 ID 和管理机上的 SSH 别名。

```sh
python3 ~/Downloads/easyfleet-linux.py --preview --peer "$SERVER_ID" --ssh-from "$MAC_ID" --ssh-from "$SECOND_MAC_ID" --service magpie "$SSH_TARGET"
```

- SSH 按来源设备放行私网 TCP 22。任务和部署共用此通道，账号、密钥与文件权限由服务器管理。不会修改公网 SSH 规则。
- Magpie 使用 https://magpie.hwj123hwj.asia:17443/v1，需另行配置模型授权。Multica 使用 https://multica.hwj123hwj.asia:17443，允许 API、认证和 WebSocket，仍需独立登录或运行端注册。均不开放目录代理。助手在服务器 /etc/hosts 管理所选域名到 Mini 的记录。
- 页面显示 Mini 保存的上一次应用记录，不代表持续连通。规则依赖私网 IP，在目标或来源设备退役、重新分配地址前先撤销相关访问，并核对网关和 Headscale。若管理连接中断，按终端输出检查各处备份并重新核对，避免直接覆盖后续修改。

## 管理端部署

- 静态站点发布 web/app.js。主服务编译时嵌入 web/easyfleet-linux.py，私网网关的默认站点路径转发至主服务。保持仅允许已有管理设备访问。
- Headscale 的 tagOwners 中声明 tag:easyfleet-monitor，所有者列表为空，使用管理员签发的带标签单次预授权。仅新增该标签到 Mini 100.64.0.1 TCP 14701 的规则。先备份和校验策略，重载后检查旧设备连通性。
- easyfleet.service 中 FLEET_PEER_SAMPLES 指向专用私有绝对目录。未设置时禁用。Mini 通过 Tailscale 本地 WhoIs 验证对端标签和稳定设备 ID，只接受该身份自己的汇总采样。使用私网隧道，禁止公网转发此端口。
- Bield 提供在线设备清单。EasyFleet 在没有原生采集端时补充 CPU、内存、根盘、负载与开机时长。界面保留一小时历史，超过两分钟不显示当前值。不接入 Multica、项目目录、模型或会话。

## 验收与退役

检查设备中心在线状态、连续两次更新时间以及历史曲线。只有在线状态时，在目标机查看 systemctl status easyfleet-monitor.timer 和 journalctl -u easyfleet-monitor.service，检查 Mini 服务、标签及网络。不要重复注册设备。

退役时先在目标机执行 systemctl disable --now easyfleet-monitor.timer，停止 easyfleet-monitor.service。核对确由此助手新建的私网节点后执行 tailscale logout，在 Headscale 核对设备 ID 并移除。按需移除对应 unit、/var/lib/easyfleet-linux、助手安装的软件源和签名文件，执行 systemctl daemon-reload。若另有用途需保留 Tailscale。Mini 上按稳定 ID 清理对应的 .json 采样及 .access 配置记录。不要移除其他设备仍在使用的组策略。

## 发布与兼容性

设备中心的「复制仅监控命令」会在可信管理机下载助手，先用 shasum 验证 SHA-256，再运行 Python。修改 web/easyfleet-linux.py 后同步更新 web/app.js 中的 linuxDigest，运行 node tests/network.browser.cjs 校验两者一致，再一并发布监控服务和工作台 app.js。管理机需能直连 EasyFleet HTTPS 入口。

Ubuntu 22.04 x86_64 已实测。客户端新装采用验证过的 Tailscale 1.104.5，不锁定后续系统升级。升级前验证与现有中继和 Mini 的数据连接。为兼容云 DNS 使用 100.64.0.0/10 的情况，助手使用 --netfilter-mode=off，保留主机现有防火墙，默认关闭私网入站连接、DNS 和子网路由。按需允许指定来源访问 SSH，不用于出口节点或子网路由器。上线前复核厂商 DNS、私网和现有业务对网络的要求。
