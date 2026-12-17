# 私网设备接入

## 使用

先加入已批准的 Tailscale 网络，启用组网 DNS。EasyFleet 和 Multica 域名都应由系统解析到 Mini 的私网地址。未使用组网 DNS 的新 Mac 可先从可信设备接收离线包，助手会在更改 DNS 前询问。

- 在已登录的工作台打开「设备 → 邀请与审批」，选择用途、填写名称，把邀请链接发给目标设备。在目标设备上确认一次。请勿在代收消息的手机上确认电脑邀请。
- 没有邀请时，在目标设备打开 [接入页](https://easyfleet.hwj123hwj.asia/join) 提交申请。管理员刷新列表，核对私网 IP 和设备后批准或拒绝。申请和邀请均为 15 分钟有效，邀请使用一次即失效。
- 工作台登录由设备使用者本人完成。要在 Mac 执行任务，还需 Python 3，解压接入助手，运行「开始接入.command」并确认注册。退出后可重复运行。个人模型、知识库、资源监控均需另行确认。手机使用网页，Linux 监控仍走管理机配置。
- 管理员可以撤销新增设备的入口权限。撤销仅阻止后续网关请求，既有长连接、本地数据和其他独立授权需另行处理。原有固定放行设备仍由网关管理。

## 发布

1. 将 Multica CLI v0.15.1 的两个 macOS 归档按架构命名为 `multica-arm64.tar.gz` 和 `multica-amd64.tar.gz`，核对 `deploy/onboard.py` 中的 SHA-256。执行 `EASYFLEET_MAC_ARCHIVES=/path/to/archives python3 -B deploy/build_onboard.py` 生成包含客户端的 ZIP。不设置变量时生成的小包需要新机能访问 GitHub。不要在包里加入用户配置。
2. 备份现有服务、网页、网关和策略。发布工作台二进制、网页和安装包。为单实例工作台配置 `FLEET_ENROLLMENTS`（私有、可写、持久的 JSON 文件路径），`FLEET_MONITOR_SOCKET`（监控服务的 web.sock）和 `FLEET_PEER_SAMPLES`（与监控服务共用的采样目录）。服务用户需要能执行 `tailscale whois`。请保留接入记录，更新程序时不要覆盖。
3. 初装时用 `deploy/enrollment_gateway.py` 从原有 nginx.conf 生成候选文件。核对可信来源地址、域名及现有固定设备，检查配置后重新加载。仅网关可访问工作台 Unix socket。新设备按来源地址和未打标签的节点 StableID 联合校验。确认敏感接口已关闭匿名访问，再由组网管理员核对并发布 `deploy/enrollment_policy.py` 的成员到 Mini TCP 443 规则。该脚本接收变更前的策略 SHA-256。
4. 从未授权节点验证根页面转向接入页，申请后等待审批。批准后核对工作台和完整 ZIP 的哈希，并验证已登录管理员的设备页。测试撤销后新请求被拒绝。回退时先恢复私网策略，再恢复网关及工作台，检查配置后重载。保留接入记录和备份。
