# AnY 2.8.81 / CLI 2.8.71 架构加固与演进决策

产品源码为 [f4e1381](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/f4e138115f08e5697bdfccd415ca12b9885a2e3c)。[第一阶段记录](ARCHITECTURE_PHASE1_2026-12-15.md) 对应发布前的本地验证。最终发行状态和下载哈希见 [交接摘要](HANDOFF.md)。

## 改动与验收边界

| 文件 | 实现 | 影响与验证 |
| --- | --- | --- |
| bridge/room.py、bridge/detached_jobs.py | 请求持有房间引用，LRU 跳过使用中、恢复中和操作中的房间。驱逐时锁内标记关闭，清理在锁外完成。恢复任务、创建子进程、Git 存档与清理引用移出共享锁。单房间串行记录、预览和撤回，重试时复核授权 | 桌面、便携、浏览器、CLI 与外部设备共用。test_multiroom、test_context_and_rooms、test_workdir、test_devices、test_detached_jobs |
| bridge/room.py、bridge/detached_jobs.py | 已落盘的后台回复用独立命名空间保存任务回执，带回执的 JSONL 追加后执行 fsync。步骤保存 job_id，重放可补录缺失的步骤，已有步骤返回原序号 | 模拟日志已落盘、任务尚未删除后重新加载，消息仅一条。重复记录只建一次 Git 引用。此机制不提供跨文件事务，单独的白板命令、附件副作用、后续派发和 Markdown 导出仍有中断窗口 |
| bridge/workspace.py、bridge/members.py | 快照锁按规范化真实仓库路径共享，空闲锁可回收。联系人密钥版本由路径、文件标识、修改时间、状态变化时间及大小确定，轮询只在变化时重新解析。失效或删除后拒绝旧密钥 | Windows、macOS、Linux，同目录别名和不同目录分别测试。同长度原子轮换与删除后验证 |
| bridge/common.py、registry.py、room.py、members.py、guard.py、http_server.py | AppContext 管理数据根目录、工作目录、成员列表、注册表、房间、房间密钥、Broker 与护栏。HTTP 请求绑定服务创建时的上下文，房间与后台任务线程显式继承 | 同进程嵌套两套临时目录并恢复，真实 HTTP 工作线程读取创建服务时的数据。原协议和 fail-open 行为保持 |
| bridge/access.py、agents.py、cloud_account.py、conn_settings.py、connections.py、devices.py、discovery.py、doctor.py、invites.py、network_settings.py、projects.py、web.py 等 | 文件访问时解析路径，旧模块导入入口返回字符串。Codex 与通用 CLI 读写流在使用结束时关闭 | 现有用户目录结构保持不变。显式 use_context 支持测试隔离，运行中的服务仍以单用户进程为边界，旧测试中的全局环境变量、日志处理器与猴子补丁仍须按文件隔离 |
| bridge/http_server.py、web.py | 独立管理 HTTP 线程池、TLS 和页面策略。首页及两张接入页禁止被嵌入和 MIME 嗅探，脚本限同源与模板内联脚本 SHA-256，保留现有内联样式、媒体预览与云端 WebSocket | test_context_and_rooms 实测响应头。Linux 临时目录中的 Chromium 和 Electron 45.5.0 BrowserWindow 均通过创建无成员房间、发送含 HTML 字符的纯文本、刷新、侧栏切换、邀请访客、访客回帖、设备恢复页加载、以转发请求模拟远程设备配对并进入工作区，未观察到 CSP 违规。未连接真实云账号或手机 |
| bridge/room_history.py、terminal_filter.py、terminal.py、static/app-core.js、app-meeting.js | 分离目录与历史索引、终端查询解析与过滤。AnyDOM 封装转义及文本节点写入，标题与工作目录使用文本节点，保留经典脚本的 esc 入口 | 前端逐步迁移，现有脚本加载顺序保持。尚存依赖全局变量的代码与受信模板，未全面切换 ES modules。test_frontend_runtime、test_cli、test_multiroom |
| bridge/updater.py、tests/test_runtime_hardening.py | 首次 Windows CI 发现 PowerShell 缺少 Get-FileHash。改为 .NET SHA256 对锁定流计算摘要，同样验证复制结果 | Windows CI 和 Linux PowerShell 的模拟部分复制失败均恢复旧 EXE。保持 HTTPS 与 SHA-256 |
| tests/run_all.py、test_agents_registry.py、test_claude_mod.py、test_cli.py、test_guard_mcp.py、test_rt.py | 恢复 ResourceWarning，打印通过模块的告警，关闭测试文件、服务器、临时目录与进程流 | 最终本机全套没有 ResourceWarning。告警可见，未将告警改为异常 |
| bridge/version.py、pyproject.toml、desktop_electron/package*.json、desktop_tauri/src-tauri/{Cargo.toml,Cargo.lock,tauri.conf.json}、packaging/any*.iss | 桌面 2.8.81、CLI 2.8.71，API 3 和 ABI 1 不变 | 安装包与热更、成员端、Tauri 兼容元数据同步 |
| .github/workflows/pages.yml、publish-companion.yml | 固定按发布标签构建业务包，核验主页和下载页链接、MCP 和 Python 实下载。独立配套包工作流只接受目标匹配的空预发行草稿，逐项核对上传字节和哈希 | 解决工作树领先同版本清单时的重建漂移。保留拒绝覆盖和正式签名流程的门禁 |

## 桌面入口

Electron 是正式发行的桌面壳。Windows 的构建和覆盖安装验证走 release-windows.yml、publish-windows-preview.yml，macOS 双架构安装和窗口验证走 build-macos.yml。Linux 继续通过现有 CLI 和浏览器形态使用。desktop_tauri 仍由 build_desktop.ps1 引用，desktop_native 是 Windows 独立预览工程，均不进入正式桌面分发。两者保留作历史兼容和对照，暂不删除。desktop_launcher.py、desktop_shell 仍是 macOS Python 包、源码本地构建和 Intel 交叉构建备用路径的依赖，保留这些文件。只有在替换脚本及两种 Mac 原生启动验收后才适合移除。

## 存储评估

在 Linux x86_64 的临时目录中用 Python sqlite3 和 SQLite 3.53.1 验证 WAL、synchronous=FULL。样本包含 10,000 条带中文和表情的模拟消息与任务、100 个步骤和 500 个撤回标记。两次导入后行数稳定，逐条还原一致，原始日志的 SHA-256 未变。独立进程同时插入消息与任务，提交前通过 os._exit(9) 退出，重新打开后两行均不存在，完整性检查通过。唯一约束拒绝另一条同任务 ID 的回复。

11 次读取的中位耗时分别为全量 JSONL 解析后取末尾 50 条 28.294 ms，索引反查 50 条并解析 0.132 ms。JSONL 为 2,315,557 字节，含任务表和索引的数据库主文件为 3,715,072 字节。两者读取量和内容不同，不能外推为完整应用的性能增益。

本版继续使用现有文件。建议迁移顺序如下。

1. 只读扫描老数据，保留原始目录与异常行位置。在本机私有目录建影子库，按房间和原始消息序号建立主键，任务 ID 在房间内唯一。对已有附件只保留原相对路径。
2. 同一事务写消息、步骤、撤回、任务收取和待导出记录。提交后从同一快照生成 log.md，临时文件落盘后原子替换。由可恢复的导出序号处理异常退出。
3. 逐房比对消息顺序、撤回可见性、附件、模型上下文和任务，确认降级导出可由旧版读取后切换。网络共享目录不默认启用 WAL。磁盘满、损坏行、历史版本回滚和真实跨平台迁移仍需独立验收。

## 实时通道评估

在未修改生产路由的情况下，使用真实 ExclusiveServer 和本地临时事件流处理器验证连接占用。48 个持续连接时普通请求成功，64 个连接时第 65 个请求被拒绝，释放连接后普通请求恢复。当前同步线程池不适合直接承载长期 SSE。

保留 static/app-runtime.js 的 1.5 秒消息轮询、3 秒房间轮询及隐藏页面暂停。若后续采用 SSE，建议给推送独立连接预算，只发送房间变动序号，沿用现有接口拉取授权后的增量。重连使用 Last-Event-ID，断流、代理缓冲或连接超限时恢复轮询。撤销设备、离开房间或权限变化要主动断流。接入密钥不进入 URL。应额外验证跨设备、代理和待命时普通请求的时延。

## 验证命令

```sh
python tests/run_all.py
ANY_TEST_GUEST_DOCKER=1 python tests/test_guest_container.py
python tests/test_context_and_rooms.py
ruff check
mypy bridge bridge_boot.py
mypy --platform win32 bridge bridge_boot.py
mypy --platform darwin bridge bridge_boot.py
python packaging/check_versions.py
python packaging/check_runtime_abi.py
for file in static/*.js desktop_electron/*.cjs website/*.js; do node --check "$file"; done
node desktop_electron/tests/bundle-hot-restart.cjs
python packaging/smoke_cli_install.py
python packaging/build_app_bundle.py --source-ref f4e1381 --output-dir /tmp/any281
python packaging/build_macos_python.py --source-ref f4e1381 --output-dir /tmp/any281/out
python packaging/build_mcp.py --output-dir /tmp/any281/out
```

Linux 70 个文件共 846 项、4 项跳过、0 个失败模块。Docker 来宾隔离测试另行启用通过。Windows CI 846 项、3 项跳过、0 个失败模块。两个测试总数各自包含跳过项。临时端口下 stop、exit、SIGINT 均正常退出。Linux x86_64 全新托管 Python 安装 CLI 后 any --help 通过。热更包与 macOS Python 包分别有 141 和 157 个条目，内嵌成员包均有 83 个条目，逐文件内容相同，ZIP 元数据和压缩结果有别。解压版启动核心配合 MCP zipapp 完成 initialize、ping、tools/list，成员连接端 --help 通过。

## 发布前复核与补充（2026-12-16）

2.8.81 和 CLI 2.8.71 是中间版本。首次校验已生成公开附件，保留原始标签和文件。官网从 2.8.80 / 2.8.70 升至 2.8.82 / 2.8.72。最终发布范围以 [交接摘要](HANDOFF.md) 为准。

| 位置 | 复核结果与修正 | 验证 |
| --- | --- | --- |
| static/app-core.js、app-chat.js、agent-settings.js、workspace.js、connections.js | 复核发现 13 处内联事件属性仍会被 CSP 拦截。对弹窗使用 data-modal-close 和统一事件委托，退出页用 JS 注册关闭事件，保留拖动和遮罩取消语义 | tests/test_frontend_runtime.py 检查页面和动态模板、关闭和拖动。Chromium 和 Linux Electron 隔离配置复测附件名带 HTML 字符、关闭附件预览、关闭模拟扫描失败弹窗、访客回帖和设备配对。无 CSP 报错 |
| bridge/common.py、http_server.py、members.py、mcp.py | 每个监听器给成员接收、待命和 MCP 等消息共用最多 48 个等待名额。饱和时照常鉴权并检查一次任务和消息，返回原协议的即时结果。单调时钟计算余量，异常时释放名额 | tests/test_runtime_hardening.py 覆盖接收、MCP、线程复用和异常释放。另以真实 HTTP 监听器和临时测试路由发起 64 个请求，48 个保持等待、16 个立即返回，第 65 个普通请求成功，释放后可重新等待。该限制只针对长轮询，未启用 SSE |
| bridge/member_package.py、packaging/build_mcp.py | 成员压缩包按与业务包相同的顺序、固定时间及压缩级别写入，MCP 内外两层均固定时间和权限。原包的文件内容一致，但顺序与时间戳影响外层哈希 | tests/test_app_bundle_build.py 对比不同源目录、嵌套成员包及 ZIP 时间戳。发布时另以实际下载的字节为准 |

复核执行了前述静态检查、按文件隔离的全套测试、单独启用 Docker 的客体测试、三个退出入口和两种界面冒烟。单项可用以下命令重跑。

```sh
python tests/test_frontend_runtime.py
python tests/test_runtime_hardening.py
python tests/test_app_bundle_build.py
```
