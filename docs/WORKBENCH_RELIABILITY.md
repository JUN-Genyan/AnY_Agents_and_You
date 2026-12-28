# 全端交互与运行可靠性 · 执行清单与证据台账

基线为 2026-12-27 获取的 `JUN-Genyan/AnY_Agents_and_You` 主分支 `d8d375ebc8bdb45ff53a938a0857a10a21c65a55`。本地 work、远端 HEAD 与 main 一致，初始工作区干净。AnY 和 CLI 均为 2.10.4，运行时 ABI 9。仅在云端使用独立目录、端口和测试身份，无真实账号变更或付费调用。

## 核对表

编号对应本次需求章节。基线分类以运行和代码证据为准，完整解决或有等效方案的项只回归。结果栏区分实测、自动化、静态与剩余阻塞。截图和原始测试日志不入库。

| 编号 | 范围 | 基线 | 结果或下一步 |
| --- | --- | --- | --- |
| 1 | 执行前置要求 | 已完整解决 | git fetch、ls-remote、status、版本、工作区规则已核对 |
| 2.1 | 清理用户界面中的官方中继信息 | 已部分解决 | R1 浏览器受控七状态、重连、设备入口、无地址 DOM 实测通过。CLI 状态与旧核心响应投影自动化通过 |
| 2.2 | 重构官方云中继设置卡片 | 已部分解决 | R1 浏览器受控七状态、重连、设备入口、无地址 DOM 实测通过。CLI 状态与旧核心响应投影自动化通过 |
| 2.3 | 区分官方中继与用户自建服务 | 已由其他更合理方案解决 | R1 自定义根地址保存、设备码和旧链接回归通过，保留私有网络选项 |
| 2.4 | 检查数据接口 | 尚未解决 | R1 状态和发现只给展示字段，连接时按当前账号解析，真实双核心目录回归通过 |
| 2.5 | 检查邀请链接和二维码 | 已部分解决 | R1 托管链接使用独立网关，未配置返回 R402。一次性兑换、明确时效、撤销和旧链接转发通过。公网网关须另部署，成员配置继续在 8 和 18 验收 |
| 2.6 | 诊断与日志脱敏 | 已部分解决 | R1 核心日志、诊断复制、CLI、远程请求收窄。日志用例通过，桌面壳实机待测 |
| 3.1 | 排查会话切换状态竞争 | 已部分解决 | S1 切换用主机、账号范围、房间和导航序号，终止旧读取和 SSE，恢复独立草稿与阅读位置。实测同编号不串台 |
| 3.2 | 建立统一的会话切换事务 | 已部分解决 | S1 切换用主机、账号范围、房间和导航序号，终止旧读取和 SSE，恢复独立草稿与阅读位置。实测同编号不串台 |
| 3.3 | 输入框安全处理 | 已部分解决 | S1 等状态和消息均确认后才启用，上传、快捷键、发言预览和模式更新按当前目标复核。服务端核对房间、模式、调度权和成员 |
| 3.4 | 验收 | 已部分解决 | S1 真实 Chromium 操作与核心，受控同号远端。42 次快速切换、旧 JSON 延迟、切换中输入与拖放、其他会话新消息、离线、重试、撤权、刷新和恢复通过。真实双核心的远程 UI 与 AI 在第 13 项续验 |
| 4.1 | 排查创建流程 | 已部分解决 | C1 检查必要目录、模式和权限，已配置工作区跳过 Git 枚举，表单异步补全目录。离线成员可随房间入库。联系人新会话原子写入成员与权限 |
| 4.2 | 创建进度反馈 | 已部分解决 | C1 禁重复提交，3 秒显示等待主机、10 秒显示用时及核对入口、30 秒主动查收据。停止等待不会声称取消主机创建 |
| 4.3 | 幂等与恢复 | 尚未解决 | C1 主机按操作人与请求编号核对配置，SQL 同事务保存。断线、并发、重启和回收站恢复通过。仅保留未确认的会话表单，不存审批密钥 |
| 4.4 | 验收 | 尚未解决 | C1 创建、失联、重试、恢复、停止等待、真实 30 秒延迟、表单草稿和搜索、双主机权限与模拟远程应答丢失通过。多成员真实调度在 17 继续验收 |
| 5.1 | 排查真实触发原因 | 已部分解决 | K1 网页固定启动令牌，旧令牌在同端口重启后反复 403。桌面心跳多次失败会重新加载启动页。云端请求慢和单个接口失败没有复现核心退出 |
| 5.2 | 分离连接状态 | 已部分解决 | K1 独立鉴权健康检查不查设备、账号、项目和成员。消息通道回落轮询，云接口 503、504 和桌面三次心跳失败均保留设置与本机操作 |
| 5.3 | 重连体验 | 已部分解决 | K1 双入口保留页面，轻提示含重试、脱敏诊断和故障号。单次身份核对仅限原本机工作区，桌面沿用租约及版本和数据目录校验 |
| 5.4 | 恢复内容 | 已部分解决 | K1 真实停启核心两次，旧令牌续认、消息补读去重、草稿、阅读位置与原页面通过。同端口不同工作区拒绝恢复。Linux Electron 真窗口和 Chromium 均通过，未模拟物理休眠 |
| 6.1 | 重构任务状态表达 | 已部分解决 | T1 任务进入启动、等待、执行、授权、收尾、停止阶段，保留最近活动与时长。离线和未确认状态分别处理，终态拒收迟到更新 |
| 6.2 | 运行中反馈 | 已部分解决 | T1 任务进入启动、等待、执行、授权、收尾、停止阶段，保留最近活动与时长。离线和未确认状态分别处理，终态拒收迟到更新 |
| 6.3 | 文件已生成但任务仍在运行 | 已部分解决 | T1 Chromium 受控 CLI 真进程。工作目录观察到顶层新增文件时执行端仍在运行。记录和 Git 步骤分开，未核验归属或内容。不遍历子目录，不向配对设备返回观察项 |
| 6.4 | 停止操作 | 已部分解决 | T1 按会话和轮次停止，进程退出、连接端停止回执、仅拒收分开。防误停、清队列、成员租约校验、停止保留产出均通过。无回执的第三方仍可能运行 |
| 6.5 | 迟到结果与重启恢复 | 已部分解决 | T1 迟到结果拒收，重载时区分中断与可接回的后台任务。分文件回归通过。未连接正式付费 Harness |
| 7.1 | 解决远程设备区域挤占本机会话空间 | 已部分解决 | N1 单滚动树、按展开项读取授权目录、设备局部重试、备注、同名消歧、搜索范围与主机归属。Chromium 验证 0/1/2 同名离线/5/20、30 项目 100 会话受控数据。刷新保持 260 px。服务端同名拒绝 409。 |
| 7.2 | 统一为一个会话导航树 | 已部分解决 | N1 单滚动树、按展开项读取授权目录、设备局部重试、备注、同名消歧、搜索范围与主机归属。Chromium 验证 0/1/2 同名离线/5/20、30 项目 100 会话受控数据。刷新保持 260 px。服务端同名拒绝 409。 |
| 7.3 | 设备交互 | 已部分解决 | N1 单滚动树、按展开项读取授权目录、设备局部重试、备注、同名消歧、搜索范围与主机归属。Chromium 验证 0/1/2 同名离线/5/20、30 项目 100 会话受控数据。刷新保持 260 px。服务端同名拒绝 409。 |
| 7.4 | 全局搜索 | 已部分解决 | N1 单滚动树、按展开项读取授权目录、设备局部重试、备注、同名消歧、搜索范围与主机归属。Chromium 验证 0/1/2 同名离线/5/20、30 项目 100 会话受控数据。刷新保持 260 px。服务端同名拒绝 409。 |
| 7.5 | 验收 | 已部分解决 | N1 单滚动树、按展开项读取授权目录、设备局部重试、备注、同名消歧、搜索范围与主机归属。Chromium 验证 0/1/2 同名离线/5/20、30 项目 100 会话受控数据。刷新保持 260 px。服务端同名拒绝 409。 |
| 8.1 | 联系人导航 | 已部分解决 | N1 按真人、本机、远程、检测分组，搜索独立，更多菜单确认删除。添加分目的，账号申请保留在好友窗口。Chromium 切页、搜索、添加本机 AI 和中途关闭，修复扫描迟到重开。 |
| 8.2 | 联系人分组 | 已部分解决 | N1 按真人、本机、远程、检测分组，搜索独立，更多菜单确认删除。添加分目的，账号申请保留在好友窗口。Chromium 切页、搜索、添加本机 AI 和中途关闭，修复扫描迟到重开。 |
| 8.3 | 分离不同目的的操作 | 已部分解决 | N1 按真人、本机、远程、检测分组，搜索独立，更多菜单确认删除。添加分目的，账号申请保留在好友窗口。Chromium 切页、搜索、添加本机 AI 和中途关闭，修复扫描迟到重开。 |
| 8.4 | 验证功能闭环 | 已部分解决 | N1 test_social_and_external_agent 两项，受控云定向邀请、访客隔离及外部执行端握手、探测、撤销。真实账号及跨公网成员未验。 |
| 9.1 | 清理重复信息 | 已部分解决 | L1 取消重复上下文板块，成员卡保留权限与实测来源，参考比例标估算。详情更多含改名、整理、导出及手机端设置。Chromium 双成员与英文窄屏通过。 |
| 9.2 | 收纳顶部操作 | 已部分解决 | L1 取消重复上下文板块，成员卡保留权限与实测来源，参考比例标估算。详情更多含改名、整理、导出及手机端设置。Chromium 双成员与英文窄屏通过。 |
| 9.3 | 看板与论道 | 已部分解决 | L1 历史和本次按 phase_start_round 分列。有效轮次超过阈值改用最低目标，不截断。保留总结跳转、断点和重试。test_meeting_navigation 10 项通过。 |
| 10.1 | 顶部栏 | 已部分解决 | L1 移除常驻重复模式，移动端 @ 展开点名，表格与代码块内部滚动。Chromium 交互、草稿和模式保留通过。阅读位置与断线补读见 S1、核心重启。 |
| 10.2 | 输入区域 | 已部分解决 | L1 移除常驻重复模式，移动端 @ 展开点名，表格与代码块内部滚动。Chromium 交互、草稿和模式保留通过。阅读位置与断线补读见 S1、核心重启。 |
| 10.3 | 消息阅读 | 已部分解决 | L1 移除常驻重复模式，移动端 @ 展开点名，表格与代码块内部滚动。Chromium 交互、草稿和模式保留通过。阅读位置与断线补读见 S1、核心重启。 |
| 11 | 十种尺寸、125% / 150% 与横屏 | 已部分解决 | L1 10 个指定视口和 844×390、1093×614、911×512，Chromium 页面缩放 125%/150%。320 标题 204 px，390 阅读区 619/844，输入 110 px，附件与发送各 44。英文深色设备页和详情回复入口点击通过。无 Windows 系统缩放、实机键盘验证。 |
| 11.1 | 手机端顶部栏 | 已部分解决 | L1 10 个指定视口和 844×390、1093×614、911×512，Chromium 页面缩放 125%/150%。320 标题 204 px，390 阅读区 619/844，输入 110 px，附件与发送各 44。英文深色设备页和详情回复入口点击通过。无 Windows 系统缩放、实机键盘验证。 |
| 11.2 | 手机端输入框 | 已部分解决 | L1 10 个指定视口和 844×390、1093×614、911×512，Chromium 页面缩放 125%/150%。320 标题 204 px，390 阅读区 619/844，输入 110 px，附件与发送各 44。英文深色设备页和详情回复入口点击通过。无 Windows 系统缩放、实机键盘验证。 |
| 11.3 | 手机端设置 | 已部分解决 | L1 10 个指定视口和 844×390、1093×614、911×512，Chromium 页面缩放 125%/150%。320 标题 204 px，390 阅读区 619/844，输入 110 px，附件与发送各 44。英文深色设备页和详情回复入口点击通过。无 Windows 系统缩放、实机键盘验证。 |
| 11.4 | 响应式切换 | 已部分解决 | L1 10 个指定视口和 844×390、1093×614、911×512，Chromium 页面缩放 125%/150%。320 标题 204 px，390 阅读区 619/844，输入 110 px，附件与发送各 44。英文深色设备页和详情回复入口点击通过。无 Windows 系统缩放、实机键盘验证。 |
| 12.1 | 重新检查信息架构 | 已部分解决 | N1 设备中心依身份分登录与访问，保留主机连接页。设备由稳定键区分，不按昵称合并。本机授权和待审批先于折叠式扫码。Chromium 本机限制、受控局域网二维码入口和设备菜单跳转通过。 |
| 12.2 | 以设备为中心组织信息 | 已部分解决 | N1 设备中心依身份分登录与访问，保留主机连接页。设备由稳定键区分，不按昵称合并。本机授权和待审批先于折叠式扫码。Chromium 本机限制、受控局域网二维码入口和设备菜单跳转通过。 |
| 12.3 | 设备管理页面布局 | 已部分解决 | N1 设备中心依身份分登录与访问，保留主机连接页。设备由稳定键区分，不按昵称合并。本机授权和待审批先于折叠式扫码。Chromium 本机限制、受控局域网二维码入口和设备菜单跳转通过。 |
| 12.4 | 登录设备下线与授权撤销 | 已部分解决 | N1 下线确认补账号、最近活动与独立授权影响，保留服务端 10 分钟再验证。cloud-e2e6 隔离账号通过 |
| 13 | 双端发现、读写、离线恢复与撤权 | 已部分解决 | N1 双真实核心和受控账号目录。设备 A 公开项目和私有会话，B 经邮箱信任，历史读写、人工回信、刷新、A 进程重启、补读去重、改为只读使旧租约失效、重新进入、关闭共享后读写 403。无离线云同步承诺。 |
| 14.1 | 首次使用页面 | 尚未解决 | G1 Chromium 空环境首次对话、仅讨论、试填未发送、手动发送、受控 CLI 回复、暂停重开、切换与完成，导览中途退出恢复、跳过均通过 |
| 14.2 | 引导真实操作 | 尚未解决 | G1 Chromium 空环境首次对话、仅讨论、试填未发送、手动发送、受控 CLI 回复、暂停重开、切换与完成，导览中途退出恢复、跳过均通过 |
| 14.3 | 教学完成状态 | 已部分解决 | G1 Chromium 空环境首次对话、仅讨论、试填未发送、手动发送、受控 CLI 回复、暂停重开、切换与完成，导览中途退出恢复、跳过均通过 |
| 14.4 | 术语说明 | 已部分解决 | G1 术语说明和检索扩充。test_guide_center 7 项、浏览器搜索“论坛”通过，未遍历全部翻译 |
| 14.5 | 搜索同义词 | 已部分解决 | G1 术语说明和检索扩充。test_guide_center 7 项、浏览器搜索“论坛”通过，未遍历全部翻译 |
| 15.1 | 附件状态 | 已部分解决 | F1 已选、实际传输字节、逐项取消、重试、上传完成待发送、发送失败保留通过。失败不随切换静默重传。执行端未报告读取结果时不标记已读 |
| 15.2 | 附件操作 | 已部分解决 | F1 已选、实际传输字节、逐项取消、重试、上传完成待发送、发送失败保留通过。失败不随切换静默重传。执行端未报告读取结果时不标记已读 |
| 15.3 | AI 回复中的文件链接 | 已部分解决 | F1 仅链接消息已授权附件。无权本机读取的远程附件显示文件名、大小、类型与主机，既无本机链接也无读取入口。两真实后台复测通过 |
| 15.4 | 验收 | 已部分解决 | F1 文字、中文空格与特殊字符、多文件、重试、取消、发送失败、预览、受控读取和回复、403、删除、跨机拒绝通过。Electron 同步验证上传、预览及重启保留。未用真实手机或模型 |
| 16.1 | 首次进入非 Git 目录 | 已部分解决 | F1 Chromium 两次创建互异空目录，改为干活后提示风险、帮助、继续使用，通过。仅本机主控允许，未初始化 Git。临时目录可能被系统清理，桌面打开目录分支静态 |
| 16.2 | 安全测试目录 | 尚未解决 | F1 Chromium 两次创建互异空目录，改为干活后提示风险、帮助、继续使用，通过。仅本机主控允许，未初始化 Git。临时目录可能被系统清理，桌面打开目录分支静态 |
| 16.3 | 改动与产出 | 已部分解决 | T1 顶层stat有限观察，保留执行端事件和 Git 记录。已验证新增文件。无递归或默认读内容，未覆盖全部嵌套文件 |
| 17 | 多 AI 论道从创建到总结、失败与恢复 | 已部分解决 | D1 ui-debate-5 通过。新建两成员独立讨论、不填目录、两轮、指定主持、检查两边实际输入的首轮隔离和二轮共享、总结、记录跳转、刷新恢复且仅一份。真实进程使用受控 app-server 与 stream-json，离线保留首轮见 ui-files-2 |
| 18 | CLI 与成员连接端同步核查 | 已部分解决 | Q1 官方中继与自建分流。实际 CLI 登录、双主机读写和拒绝，成员包真实子进程执行、复用会话、停止及新任务通过 |
| 18.1 | 无桌面环境登录 | 已部分解决 | Q1 无 GUI 的 CLI 设备码、手机授权页确认、CLI 收到登录结果和会话，账号列表、改名、配对、退出测试账号通过。test_cli_account 邮箱隐藏输入通过 |
| 18.2 | CLI 设备与联系人 | 已部分解决 | Q1 dual-cli-1 未信任不可见，验证后列表读写去重、撤权阻断。Textual 60×22 的 /login、/device、/connect、/contact、/join、/network、/settings、/perm 键盘开关实测，无误发 |
| 19 | 弹窗、表单、主题、键盘与控件一致性 | 已部分解决 | L1 共用弹窗操作栏、触控、危险操作、焦点和长文本样式。中英文工作台、设置和详情实测，其他桌面原生对话框未验。 |
| 20.1 | 测试环境 | 已部分解决 | 已启动 Linux 分文件回归和 Chromium，保留独立测试数据及证据 |
| 20.2 | 自动化测试 | 已部分解决 | 已启动 Linux 分文件回归和 Chromium，保留独立测试数据及证据 |
| 20.3 | 真实 UI 测试 | 已部分解决 | 已启动 Linux 分文件回归和 Chromium，保留独立测试数据及证据 |
| 21 | 实施顺序 | 待执行 | 分阶段补充证据、平台边界和交接 |
| 22 | 交付要求 | 待执行 | 分阶段补充证据、平台边界和交接 |

## 阶段记录

- B0 · 起点 `d8d375e`。执行 `python packaging/tidy_workspace.py` 未发现散落文件。核对 AGENTS、HANDOFF、WORKSPACE_LAYOUT、RELEASE_WORKFLOW。下一步为逐项核对现有实现和实际入口，随后依次执行 P0、导航与设备、布局、上手与执行、跨端回归。
- B1 · 核心以 python -m bridge 启动，Chromium 实际新建、切换、联系人、详情、设置、调整窗口、结束并重启核心。远程目录、消息与中继状态使用受控响应。验证文件 ui-b0-2.txt 与 baseline 系列截图在独立测试区。下一步按 2 至 6 顺序修复。
- R1 · 清单提交 c2e726b。修改范围为 bridge 网络、设备、账号、远程目录、CLI 与诊断，static 接入和设置，website 手机配对，cloud/relay，supabase 云函数，桌面壳和启动器，ABI 10 锁与回归用例。版本仍为 2.10.4。Linux 分文件 test_relay_privacy 5、test_cloud_relay 5、test_devices 46、test_cli 24、test_cli_account 7、test_workspace_directory 2、test_host_switch 4、test_terminal_keyboard 4、test_connections 16、test_harness_ui 11、test_social_and_external_agent 2、test_agent_shares_and_permissions 3、test_desktop_shell 3、test_logging_and_errors 8 均单独通过。Node relay 4 项通过，ruff、mypy、ABI 和版本通过。首次总跑器超时和两处失败已单独复测，最终还需完整跑一遍。
- R1 · 浏览器证据 P0-relay.png 和 relay-ui.txt。真实 HTTP 内核和受控租约，非生产 TLS。使用独立通配产品域名、证书、反向代理和节点端同名 ANY_RELAY_GATEWAY_DOMAIN，部署 Edge Function 后才能发托管分享。旧书签和直连客户端仍能在网络层看到旧端点。普通数据导出包含用户主动保存的消息与文件，需继续按私密资料保管。
- R2 · 2026-12-27 21:55 UTC 额度恢复，原工作区与日志完整，重新 fetch 确认 main 仍为 d8d375e。cloud-e2e.txt 已通过账号、配对、OAuth、主机恢复，CLI 授权网页确认按钮不可见。下一步修复该链路，再进入 3 至 6。
- R3 · 1f3c414 已保存中继整改。修正 tests/cloud_account_integration.mjs 的本地 Edge 测试页 CSP、语言脚本和通过真实同步选定的界面语言。cloud-e2e3.txt 已跑完隔离 PostgreSQL、Deno、两台核心、Chromium 和无桌面 CLI，包含授权、配对、邮箱、设备下线、历史访问与访客隔离。未访问生产账号。下一步处理 3.1 至 3.4。
- S1 · 上一断点 ddbe432。修改 static/app-runtime、app-chat、app-meeting、app/workspace-directory、workspace、harness-ui、布局，index.html、website/pair-device、bridge 的 room_runner、routes 和 workspace_*。tests/workbench_browser.py 执行 Workbench.test_navigation 通过，证据 ui-nav-4.txt、switch-pending.png。修复单页断线补偿、读取游标、远端 409 错误误判和账号作用域。测试 test_workspace_directory 2、test_workspace_access 4、test_devices 46、test_frontend_runtime 46、test_group_dispatch 28、test_relay_privacy 5、test_meeting_navigation 10、test_harness_ui 11、test_ui_ux_batch1 13、test_ui_ux_batch2 9、test_simplified_frontend 3、test_connections 16 分文件通过。cloud-e2e4.txt 再次通过。访客链接由后端生成，前端验证成品，原本机链接断言补入服务端实测。下一步为 4.1 至 4.4。
- C1 · 上一断点 1dddd24。bridge 的 room_store、room_history、projects、routes、workspace_*、cli 和 terminal_*，static 的 workspace、connections、app-core、app/host-connections 和 app/workspace-directory，及 tests/test_multiroom、test_workspace_directory、workbench_browser。Chromium ui-create-1.txt、creation-wait.png 和 ui-remotecreate-1.txt 通过，test_multiroom 23、test_workspace_directory 3、test_cli 24、test_connections 16、test_social_and_external_agent 2、test_frontend_runtime 46、test_ui_ux_batch1 13 均分文件通过。ruff 和 mypy 通过。下一步处理 5.1 至 5.4，实测核心重启和令牌更新。
- K1 · 上一断点 a9d3dea。修改 bridge/routes/system 与路由表、index、static/app-core、app-runtime、app/workspace-directory、workspace、desktop_electron/main、preload、tests/smoke 与 ABI 锁，补 test_devices、workbench_browser。ui-restart-1、ui-restart-2、core-interrupted.png、core-recovered.png 通过，设备 47、前端运行时 46、生命周期 12、服务运行时 10、桌面壳 3 和 Node bundle-hot-restart 通过。Electron 45.5.0 无界面后端创建窗口前失败，使用已核验的 Debian Xvfb 和项目 Electron 真实冒烟通过，见 electron-smoke-3.txt。未操作用户桌面。下一步为 6.1 至 6.5。

## 恢复摘要 · K1 后

- 已再次 fetch。正式 main 为 d8d375e，云端 work 为 b0fdd2f，2.10.4，ABI 10。此断点没有未提交源码或远端推送。逐文件变更可按下列提交用 git show --stat 追溯。
- 已验证 1 至 5 的本地链路。1f3c414 和 ddbe432 涵盖中继分层及隔离云测试，cloud-e2e4 通过。1dddd24 完成跨主机导航，a9d3dea 完成建房恢复，b0fdd2f 完成原页重连。ui-create-1、ui-restart-2 和 electron-smoke-3 均通过。原始证据只存云端 _local/reports。
- 下一步为 6。stop-baseline 显示测试文件已写，界面只有工作中。停止后结果已拒收，但没有确认执行端退出。先核实子进程和远程执行端回执，再补文件状态和竞态回归。
- 余项依次为 7、8、12、13 的导航联系人与设备闭环，9 至 11 及 19 的布局，14 至 18 的新手、附件、非 Git、论道、终端和成员端，20 至 22 的全量分文件回归、截图检查、验收矩阵、HANDOFF 与安全推送。逐项见上表。
- 未验证生产网关、真实付费模型、Windows 和两种 Mac 实机。仅在云端继续。此摘要记录仓库进度。
- T1 · 上一断点 84b9b57。bridge/room_runner、room_store、room_view、group_dispatch、detached_jobs、agents、acp、members、workspace 和 routes/rooms，static/app-meeting、app、inspector-tabs、index 及 tests/test_members、test_stop_quote。stop-verify-3.txt 和 task-running、task-stopped、non-git-output 截图来自真实 Chromium、真实后台进程和受控 CLI。停止后 Linux 子进程状态为 Z，已退出未回收，无迟到写入。第一次测试成员只有讨论权限，第二次明确授权干活后验证文件。test_stop_quote 6、test_members 24、test_detached_jobs 8、test_wrapup 8、test_group_dispatch 28、test_group_v2 11、test_multiroom 23、test_room_work_feedback 1、test_room_sqlite 13、test_debate 26、test_execution 15、test_devices 47、test_acp 15、test_frontend_runtime 46 分文件通过。test_workdir 首次临时文件夹位于项目 Git 内，改用独立 /tmp 后 15 项通过。下一步 7、8、12、13。
- N1 · 上一断点 758718e，正式 main 已核对。改动 bridge/workspace_directory、routes/workspace，index、static/workspace、studio、app-runtime、cloud-account、app 下 contacts、theme-i18n、workspace-directory、settings-center 和对应 tests。ui-tree-1 至 4 逐步定位刷新时账号事件使目录无效、关闭扫描仍重开、降权时旧租约应失效。ui-tree-5、ui-nav-final 四项通过。分文件 workspace_directory 4（同名测试须注册第二安装）、workspace_access 4、connections 16、social_and_external_agent 2、agent_parity_and_sidebar 14、ui_ux_batch1/2 通过。mypy 111 通过。截图 two-offline、many-online、many-projects、contacts、device-management、remote-session。下一步 9–11、19，ui-layout-1 复现 320 标题 34 px、发送 32 px、工具折行。
- L1 · 正式 main 3857cee。index，static/app-chat、app-meeting、app 下 composer-bar、devices.css、inspector-tabs、workspace-directory，tests/test_meeting_navigation、test_frontend_runtime、workbench_browser。ui-layout-1 至 5 测试修正了空对话覆盖层测量，加入真实消息、表格和长代码。最后一次通过。layout-files3 的 46、11、10、14 项均通过。截图 member-detail、session-320/390、mobile-composer、mobile-settings。接续 14–18、跨端回归与交付。
- G1 · 42202e8 已上 main。继续时快进至 c5eb612（2.10.6，含 2b1c232 停止测试修订）。index、static/app 下 devices.css、guide-content、settings-center，guide-center.js/css、harness-ui、workspace、tests/test_guide_center 与 workbench_browser。ui-practice-2 误把 plugin list 探测当执行，改按 CLI 执行参数和 POST /send 双重检查，ui-practice-4 通过，empty 截图。接续 15–18。
- F1 · 7388c48 已推。未提交 bridge/routes 下项目目录、附件响应，static/app-chat、workspace、app 下 devices.css、inspector-tabs、workbench.css，tests/workbench_browser、test_workspace_directory。before-files 复现，ui-files-2 体验目录通过且删除后命中旧缓存，ui-files-3 附件全程通过。files-group 独立 46、13、8、16、47、13、18 项，最后一组缺 PowerShell 跳过 1 项。D1 测试断点和 Q1 双机实测见上。接续论道总结、手机重进、CLI 终端截图、回归和交接。
- D1 · ui-files-3 校验出夹具未回显实际 resume ID，修正后 ui-debate-4 在主机繁忙时等待总结超时。ui-debate-5 在 65.663 秒走完创建至重开，受控测试验证主持 3 次、同伴 2 次执行。未请求付费服务。下一步云账号复跑、CLI、版本构建、证据汇编。
- Q1 · e192edf 已核对正式 main。cloud-e2e5 手机返回目标工作台超时，cloud-e2e6 保留原断言并加失败诊断，全部 6 段通过。cli-login、cli-device 是真实命令输出脱敏后在隔离 Xfce Terminal 中回放的截图。tests/test_tui_interactive_modals 新增窄屏键盘测试通过。检查远程附件时 ui-dual-file-before 缺提示，已改 static/app/workspace-directory、devices.css、tests/workbench_browser，ui-dual-file-after 提示无本机读取入口，后续离线重连等待超时，待完整复测。回归进行中，首轮限时项目单独复跑。
- F2 · ui-dual-file-final 两核心实测通过，远程附件截图 remote-session。electron-smoke-4 在 Linux 隔离 Xvfb 运行桌面入口，文件选择、预览、核心进程关闭、原地恢复和附件草稿均通过。静态检查 ruff、mypy 111 文件、ABI、版本、静态 JS、热更新脚本通过。下一步便携资源包、分文件结果汇总、交接。
