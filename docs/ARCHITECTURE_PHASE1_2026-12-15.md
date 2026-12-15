# AnY 架构加固第一阶段交接

基线为 GitHub main 的 f39246a，源码提交为 e6806ca。云端工作区从 2.8.79 快进到附件指定的桌面端 2.8.80、CLI 2.8.70。远端有 v2.8.80 标签，未找到 v2.2.80。API_REVISION 仍是 3，RUNTIME_ABI 仍是 1。保留 HTTPS 和 SHA-256 更新机制，未调整文件护栏的默认放行行为。没有读取或迁移用户会议数据。未执行推送、打标签、上传附件或部署官网。

## 实现和验证范围

下表中的 Python 测试均由 `python tests/run_all.py` 逐文件启动独立解释器。新增的 `tests/test_runtime_hardening.py` 也单独执行过。运行环境是 Linux x86_64、Python 3.12 和 Node 24，平台模拟项另列。

| 文件 | 变更与渠道 | 验证 |
| --- | --- | --- |
| bridge/detached_jobs.py、bridge/room.py | 桌面、便携、CLI 后端在启动前只写一次任务，父进程通过 .pid、.cancel 记录控制信息。兼容旧版内嵌字段。子进程串行写进度和结果，父进程回收已退出进程。收取失败保留结果，成功后删除任务。启动和打开房间时清理旧的已收取记录及进程已退出的取消记录 | test_detached_jobs、test_runtime_hardening 验证抢先完成、迟到写入、按消息撤回、异常重试、重复收取和重启恢复 |
| bridge/web.py、bridge/server_runtime.py | 各监听器按需复用至多 64 个守护线程，达到上限关闭新连接。普通套接字空闲超时 15 秒，上传 120 秒，长轮询读取请求体后 70 秒。保留忙碌拒停，统一退出清理，恢复默认保留后台任务的约定。修复局部 agents 遮蔽，独立清理 Codex 和 ACP | test_server_runtime、test_connections、test_lan、test_members、test_standby_and_stdio、test_runtime_hardening。另用独立临时目录分别启动三次 python roundtable.py，调用 /api/server/stop、/api/server/exit 或发送 SIGINT，均在 5 秒内退出，返回码 0 |
| bridge/common.py、bridge_boot.py、bridge/room.py、bridge/workspace.py | 全端 JSON、热更状态和最后房间标记在替换前刷新并同步到磁盘，重试短暂占用。保护实时消息、撤回和权限状态读取。会议日志和 Git 信息缓存分别限制为 512 条 | test_atomic_json、test_contacts_access、test_live_gen、test_multiroom、test_workdir、test_runtime_hardening |
| bridge/pal/__init__.py、_win32.py、_posix.py、bridge/agents.py、bridge/acp.py、bridge/common.py、bridge/cli_autostart.py | 集中处理 PID 存活、Win32 句柄和进程枚举签名。普通 CLI、Codex、ACP 单独建组，后台任务内的子进程留在已有任务组。补充 macOS GUI 搜索路径。成员连接端使用相同 PAL | test_pal、test_acp、test_members、test_runtime_hardening。Linux 真进程验证孙进程管道关闭，模拟 64 位句柄、无效快照和 macOS 路径 |
| packaging/build_macos_python.py、packaging/smoke_cli_install.py、pyproject.toml、.github/workflows/pages.yml、desktop_shell/main.py | macOS 源文件清单、归档写入清单以及 CLI 分发源和 Python 模块都包含 bridge_boot.py。无 Windows 注册表时桌面主题可回退 | test_macos_distribution、test_desktop_shell、test_cli_installer_and_website、实际 ZIP 和 Linux CLI 安装 |
| bridge/updater.py | 分片每次写入后即更新续传位置，致命错误通知同组分片停止。默认把 Windows 安装包放到应用数据目录的 updates 下。PowerShell 等进程退出后持有只读文件句柄校验 SHA-256，便携版复制失败或校验不符时恢复 .old | test_updater、test_runtime_hardening 覆盖中途读取异常、分片取消、私有路径和传入摘要。Linux PowerShell 7.7.1 实际执行便携助手，模拟部分复制后报错，验证原文件内容恢复 |
| bridge_boot.py、desktop_electron/core.cjs、desktop_electron/tests/bundle-hot-restart.cjs | Python 和 Electron 均拒绝未登记文件及链接，Python 激活真实热更路径后禁止新增字节码缓存，避免下次启动误拒 | test_bundle_boot 和 node desktop_electron/tests/bundle-hot-restart.cjs 检查嵌套多余文件、校验失败回退和热重启 |
| website/install-cli.sh | macOS 双架构、Linux x64 与 arm64 的 glibc 和 musl 共六种目标固定 uv 0.13.9 哈希。仅在没有可用 uv 且需安装 Python 时下载 | bash -n website/install-cli.sh，通过 GitHub 官方发布元数据逐一核对六个哈希。用受限 PATH 在 Linux x64 实际下载校验、安装独立 Python 并运行 any --help |
| bridge/registry.py、bridge/drivers.py | 所有端注册和发起 HTTP 请求时限制为 HTTP(S)，按协议、主机和有效端口拒绝跨来源重定向，保护认证头及请求体中的密钥 | test_agents_registry、test_agent_parity_and_sidebar、test_runtime_hardening |
| .github/workflows/ci.yml、release.yml、packaging/check_versions.py、desktop_tauri/src-tauri/Cargo.toml 和 Cargo.lock | PR 和 main 推送配置 Windows、Ubuntu、macOS 15 Apple Silicon 和 Intel。排除 unsigned-windows 预览标签。修正 Tauri 从 2.8.55 漂移的两个版本字段。常规门禁核对源码，另提供 --published 在发布后核对桌面、便携、CLI 和热更元数据，允许各原生包独立发布 | actionlint 1.7.12 通过 ci.yml、pages.yml、release.yml，版本脚本两种模式均通过 |
| pyproject.toml、bridge/debate.py、cli_remote.py、extensions.py、mcp.py、member.py、members.py、terminal_brand.py、tests/run_all.py 及相关测试、examples 和 design Python 脚本 | 移除 drivers 的静态检查豁免，启用 Ruff B。把盲评线程移入单轮函数作用域，绑定循环变量，明确异常链和 zip 长度要求。清理未使用导入。测试运行器提供临时 Claude 和 Codex 命令占位文件，各模块使用独立数据路径 | 全仓 Ruff 和 64 个源码文件的 mypy 检查通过。测试不依赖真实厂商登录，不能代替真实模型端到端测试 |

## 可复现检查

```bash
ruff check
mypy bridge bridge_boot.py
mypy --platform win32 bridge bridge_boot.py
mypy --platform darwin bridge bridge_boot.py
python packaging/check_runtime_abi.py
python packaging/check_versions.py
python packaging/check_versions.py --published
for file in static/*.js desktop_electron/*.cjs website/*.js; do node --check "$file" || exit 1; done
node desktop_electron/tests/bundle-hot-restart.cjs
bash -n website/install-cli.sh
python tests/run_all.py
ANY_TEST_GUEST_DOCKER=1 python tests/test_guest_container.py
python packaging/smoke_cli_install.py
python packaging/build_macos_python.py --source-ref e6806ca --output-dir /tmp/any-qa
python packaging/build_app_bundle.py --source-ref e6806ca --output-dir /tmp/any-qa
```

最终运行 69 个测试文件共 839 项，835 项通过，4 项跳过，0 个失败模块。跳过项中的 Docker 隔离测试单独启用后通过，合计 836 项通过。其余 3 项需要 Windows 环境变量、cmd.exe 和 DWM。test_members 在 Linux 通过，不能据此判断已知 Windows 本机问题已经修复。

静态检查、ABI、版本、23 个 JS/CJS 入口、Electron 热重启、Linux CLI 安装和独立 Docker 客体隔离冒烟均通过。mypy 的平台参数只切换类型检查目标。

## 本地试构建与限制

仅用于离线检查，不覆盖同版本发布附件。macOS Python ZIP 有 154 个条目，热更 ZIP 有 138 个条目。两个 ZIP 校验通过，内嵌的成员连接端各有 80 个条目，核验了 PAL、member.py 和 common.py 与源码一致。热更包经实际解压和校验，识别版本 2.8.80、API 3、ABI 1。

| 文件 | SHA-256 |
| --- | --- |
| AnY-2.8.80-macOS-Python.zip | 45e73178686ca68f8d8f5fb686b6a8062c6fca372e117983ebd007c9cfecb126 |
| AnY-App-2.8.80.zip | 8946d24e9e77b8c3803db00873035f8aa498c3208a6d583724c8b81028e4a7bd |

Windows 桌面、便携、安装包、MSIX、成员连接端和 CLI 未在 Windows 真机执行。尝试 node desktop_electron/tests/msix-runtime.cjs 时缺少 dist/win-unpacked/AnY.exe，无法完成。macOS Apple Silicon 和 Intel 未构建原生 DMG，未实机启动。Linux 仅实测 x86_64 glibc，未启动 arm64 或 musl 系统。GitHub Actions 尚未运行。更改冻结启动器和 Electron 壳需要以后发布完整客户端，旧客户端单靠热更包无法获得这些改动。

## 后续决策

先用多平台 CI 和真机验证第一阶段。阶段二建议优先处理房间驱逐与并发锁边界，再迁移 AppContext。任务收取与多文件落盘目前没有跨文件事务，进程在写入回复和清理任务之间异常断电时仍有重复收取的风险。阶段三评估存储时应把任务 ID 幂等和中断恢复放进验收条件。本轮没有开始阶段二或三。
