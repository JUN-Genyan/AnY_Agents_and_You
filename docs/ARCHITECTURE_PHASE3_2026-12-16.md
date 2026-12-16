# AnY 阶段三架构与验收记录

基线为 `134eb30`，含 `d18c420` 的 2.8.83 / CLI 2.8.73 与两次发布记录更新。HTTP、MCP、CLI 保持 API 3。更新继续校验 HTTPS 与 SHA-256，FileGuard 仍默认 fail-open。测试使用 Linux x86_64、Python 3.12.14、Node 24.22.3，隔离 HOME、ROUNDTABLE_LOG_DIR 与每个测试模块的临时目录。

## 每次提交前的门禁

```bash
ruff check
mypy bridge bridge_boot.py
mypy bridge bridge_boot.py --platform win32
mypy bridge bridge_boot.py --platform darwin
python packaging/check_runtime_abi.py
python packaging/check_versions.py
find static -name '*.js' -print0 | xargs -0 -n1 node --check
for file in desktop_electron/*.cjs website/*.js; do node --check "$file"; done
node desktop_electron/tests/bundle-hot-restart.cjs
python tests/run_all.py
```

逐阶段记录的测试总数含跳过。平台参数仅验证类型，真实平台结果另列。可用 `git show --numstat <提交>` 查看每个文件的增删行数。

## M0 复审修复

HTTP 并发仍由锁内的 inflight 和 max_workers 控制。队列允许在所有工作线程尚未取出请求时追加全部退出标记。测试冻结线程启动并连续关闭两次，验证请求与退出标记均未丢失。CLI 引导下载及其重定向只允许 HTTPS，显式回环测试源除外。Ruff 排除本地工具及测试临时目录。

完整门禁通过，mypy 67 文件，854 项，跳过 6，0 失败模块、0 ResourceWarning。另通过 bash -n website/install-cli.sh 与 python tests/test_runtime_hardening.py NetworkTests（6 项）。

## M1 桌面发行入口

Windows 的安装器、桌面 ZIP、MSIX 及 macOS 双架构 DMG 只用 Electron。Windows 单文件 EXE 和浏览器 ZIP 继续走本机浏览器，Linux 支持浏览器和 CLI。删除 Tauri、native、pywebview 代码与脚本、旧 Inno Setup 配置、旧 macOS 交叉构建工作流。未跟踪的 PyInstaller spec 无需归档。保留旧客户端前端桥兼容和旧安装目录运行库清理。macOS Python ZIP 仅使用标准库浏览器入口，打包脚本从 Git 提交读取文件。macOS 的 build_macos.sh 仍负责冻结 Electron 所需核心。

旧 Python 窗口的 37 个测试随实现退役，新增 3 个 Electron 预加载 IPC、渲染隔离和核心构建测试。调整了临时目录中的桌面 ZIP、便携 EXE、macOS 源码 ZIP 和图标测试。Windows 安装测试、Electron 实窗及原生 DMG 的验证单列。

完整门禁通过，mypy 67 文件，820 项，跳过 5，0 失败模块、0 ResourceWarning。另单跑 test_desktop_shell、test_headless、test_logging_and_errors、test_macos_distribution 通过。

## M2 领域模块与兼容入口

按 Git 基线实际行数计，room.py 3433 → 712，web.py 2197 → 456，terminal.py 3048 → 604。原模块导出公开名字，原类显式绑定各模块中的方法。通过 TYPE_CHECKING 保留接收对象的类型约束，运行时按需导入原模块读取可替换的调用器。

- room_store 定义 Repository 协议、文件实现、目录与 LRU 租约。room_files、room_board、room_members、room_prompts、room_runner、room_undo、room_view 分别处理文件、看板、成员、上下文、任务、回滚和响应。
- web_auth 负责浏览器身份、凭证、信任扩展和管理权限。web_io 负责有限长度读取和响应。routes 下按 rooms、agents、devices、projects、external、system 分域，精确路径表区分 GET、自行处理凭证和请求体的 POST、通过鉴权与 JSON 校验后的 POST。外部协议和动态房间路径单独分派。对照基线 AST 的 116 个路径字符串完全一致。
- terminal_widgets、terminal_modals、terminal_commands 分别负责 Rich 渲染、弹窗与动作。只有终端模块可引入 Rich 和 Textual。
- setuptools 显式列入 bridge.routes，Windows 和 macOS PyInstaller 收集子模块，成员 ZIP 的两个生成入口同步，业务包和 Mac Python 源码包已有递归打包。MCP 独立客户端使用自己的最小依赖。

首轮发现关闭日志分类和联系人删除故障注入入口发生变化，恢复 bridge.web 日志分类及原写入入口。最终完整门禁通过，mypy 87 文件，820 项，跳过 5，0 失败模块、0 ResourceWarning。另跑 test_app_bundle_build、test_context_and_rooms、test_logging_and_errors、test_simplified_workflows（使用与全套相同的空 CLI）通过。

## M3 每房间 SQLite 与迁移

选择每房间 room.sqlite3。单一全局库需要协调目录搬移、回收站 ID 冲突、跨房间写锁与清理。单房库随目录移动，库内主键沿用创建时 ID，对外仍使用目录名。操作使用短连接，关闭时不保留影响 Windows 移动目录的句柄。跨房间联系人变更维持原有补偿回滚，不能把多个库、Git 引用和后台进程纳入一个事务。

1. 首次打开旧房间时用 BEGIN IMMEDIATE 建表，读取 meeting.json、log.jsonl、recalled.json 与旧任务索引。JSONL 按此前有效行顺序分配 ID，坏行在原处保留并记录行号。校验行数和外键后在同一事务设置 user_version 与迁移标记。未来版本拒绝降级写入。旧房间使用隐藏的 .meeting.current.json 供目录扫描，三份旧文件原样保留，原 log.md 字节存入 originals。新房间保留可读的 meeting.json。
2. 每个连接启用外键、FULL 同步与 5 秒忙等待。本地优先 WAL，按 UNC、Windows 盘类型、Linux 挂载信息和 macOS 挂载标记识别远程目录，检测失败或不支持 WAL 时用 DELETE。消息和回执同事务，步骤与文件哈希、步骤说明同事务。任务凭证仍留在私有 jobs 目录，库内只留 ID、Agent、状态。任务被中断时按原有回执和唯一 job_id 补收或补记步骤。看板和论道状态随元数据提交。
3. 事务提交后从一致快照原子生成 log.md，隐藏已撤回正文及其引用。导出序号落后时在下一次打开补生成。界面数据导出从 SQLite 快照重建旧格式三文件，排除数据库、WAL、任务凭证。需要降级时先停止写入，备份整个数据根，再将导出包解到新目录验证。旧客户端直接读旧文件看不到迁移后的消息，请勿交替写同一数据目录。
4. 仅回收本版本登记、超过七天、无引用且时间戳和大小未变的上传。私有 Git 索引需有来源标记、已过宽限期、无锁、原仓库消失且父目录仍可访问。缺少来源的旧文件保留。现有模型上下文仍需要房间内存历史，首次载入会读全量，分页基准只测仓储。

复核发现 test_rt 的 unittest.main(exit=False) 会掩盖失败。其模拟配置排除了默认 medium，却要求默认 medium。改为分别覆盖支持默认值及仅支持 low/high/max 的回退，并恢复失败退出码。早期 M0–M2 的数字是当时运行器的报告。用修正后测试文件分别回测 847c644、d351e6b、28b891f 的 git archive，三次均为 15/15。当前版本另执行 test_board、test_simplified_workflows、test_rt、test_detached_jobs、test_multiroom、test_workdir、test_room_sqlite。首次独立 SQLite 测试 6 项通过，一万条中末页 50 条读取 10 次平均 0.912 ms，查询计划使用索引。测试另覆盖非正常进程退出、重启幂等、坏行、磁盘满模拟、网络盘模拟、并发撤回、步骤去重、导出、私有目录隔离和保守清理。

首轮发现成员连接端直接构造 Room 需先初始化库，及文件缺失分支缺少说明。修复后单跑成员 23/23、日志 8/8。最终完整门禁通过，mypy 88 文件，827 项，跳过 5，0 失败模块、0 ResourceWarning。

## M4 事件通知与原生模块

桌面 2.8.84，CLI 2.8.74。Electron 自定义协议要透传新的订阅请求头并指定 JavaScript MIME，因此 RUNTIME_ABI 由 2 升至 3。旧底座须完整升级，外部 API 仍为 3。现有轮询端点保留。

- 同一 AppContext 共享事件序号，每个监听器按需启一个 selector 线程，最多接收 256 个连接。同步工作线程写完响应头即移交 socket，慢客户端积压超过 32 KiB 时断开。关服关闭长连接并回收 selector。每 20 秒发送心跳注释。
- GET /api/events 不接受查询参数。凭证用 X-RT-Token、设备 Cookie 或访客 Bearer，房间号使用百分号编码的 X-RT-Room。仅发送 topic、version，访客仅限已授权房间，不推送 live。撤销凭证、成员或权限变化、删除房间都会使相关流失效。Last-Event-ID 用于重连续接，首次通知触发重新同步，服务端不保存消息重播缓存。
- 使用 fetch、ReadableStream 和 AbortController。无流、断网或 45 秒无完整帧时，工作台继续按 1.5 秒拉消息、3 秒拉列表，以 1 到 30 秒指数退避重连。切房及页面隐藏时关闭原订阅，恢复后重新获取增量。流正常时仍每 15 秒对账，覆盖短暂内存状态。访客在拉取期间收到通知会合并补拉。
- index.html 保留绘制前的主题初始化，其余 16 个脚本由 static/app/main.js 导入。工作台、连接向导和引导中心使用具名模块接口，旧动作、跨模块可变状态和桌面桥暂保留 window 兼容层。样式按原级联顺序导入 11 份文件。AnyDOM 对设备地址选项和设置错误使用文本节点。保留已转义模板与原 Markdown、KaTeX 渲染流程。CI 与 Windows 发布流程递归检查 JS。因上版 Windows CI 仅 test_cli.py 达到 120 秒上限，该模块在 Windows 单独给 240 秒，其余模块不变。
- 单跑 python tests/test_sse.py 共 3 项。72 个长连接并发时常规请求成功，超额返回 503，服务关闭和线程退出在两秒内。另测设备撤销、访客隔离和 ACL 改动断流。node tests/event-stream.cjs 使用模拟时钟验证拆帧、EOF、代理缓冲、退避、恢复与中断。全量首轮发现 KaTeX 加载顺序断言还在检查旧 HTML，另一个 VM 夹具缺少 AnyDOM。改为检查真实模块入口并加载渲染工具，单跑分别 6/6、3/3。
- Linux 云机 Chromium 通过 Playwright 驱动，Electron 45.5.0 在 Xvfb 下运行 desktop_electron/tests/smoke.cjs。共用 desktop_electron/tests/workspace-flow.cjs，渲染进程直接调用界面函数和鉴权 API，验证项目、房间、发言、真实 SSE、引用附件、撤回消息、看板、邀请、配对、撤销与设置。两端用临时 Claude/Codex 可执行程序模拟一轮论道并完成。浏览器额外在临时 Git 仓库执行撤回预览、按步还原文件，在独立访客页兑换邀请并通过流收到消息。Electron 另测端口占用、独立主机窗口、范围下载、隔离 iframe、核心退出重连、恢复历史、复制与撤回确认。修复了二维码库严格模式、预加载只读桥写入及带房间参数重启时的初始化顺序。未放宽 CSP，最终流程未观察到页面脚本 CSP 违规。离线云账号请求返回预期 503，跨域隔离探针被拒绝。
- 本次没有使用真实付费模型或实体手机，也没有模拟 Apple Silicon 真机。上述渲染测试与业务包重启逻辑测试分开执行，未在已安装桌面上实际跨 ABI 热替换。

最终完整门禁通过，三平台 mypy 均为 89 文件。逐文件运行 831 项，跳过 5，失败模块 0，ResourceWarning 0。

## 入口行数与变更明细

按实际 Git 文件统计，包含注释和空行。下表对比 134eb30 和 73916ed，入口变短不代表相同行数的逻辑被删除。分阶段明细基于 git diff --no-renames --numstat，二进制不计算文本行。后续官网与交接提交另记。

| 入口 | 基线 | M4 后 |
| --- | ---: | ---: |
| `bridge/room.py` | 3433 | 729 |
| `bridge/web.py` | 2197 | 460 |
| `bridge/terminal.py` | 3048 | 604 |
| `static/harness-ui.js` | 4030 | 338 |
| `static/harness-ui.css` | 3966 | 11 |
| `static/connections.js` | 2014 | 382 |
| `static/guide-center.js` | 1946 | 1220 |

### M0 · [847c644](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/847c644)

5 files changed, 50 insertions(+), 3 deletions(-)

| 操作 | 文件 | 增 | 删 |
| --- | --- | ---: | ---: |
| 修改 | `bridge/http_server.py` | 2 | 2 |
| 新增 | `docs/ARCHITECTURE_PHASE3_2026-12-16.md` | 26 | 0 |
| 修改 | `pyproject.toml` | 1 | 0 |
| 修改 | `tests/test_runtime_hardening.py` | 16 | 0 |
| 修改 | `website/install-cli.sh` | 5 | 1 |

### M1 · [d351e6b](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/d351e6b)

60 files changed, 120 insertions(+), 10211 deletions(-)

| 操作 | 文件 | 增 | 删 |
| --- | --- | ---: | ---: |
| 移除 | `.github/workflows/build-macos-arm-fallback.yml` | 0 | 74 |
| 修改 | `.github/workflows/pages.yml` | 0 | 2 |
| 修改 | `.gitignore` | 0 | 4 |
| 修改 | `README.md` | 7 | 6 |
| 移除 | `build_desktop.ps1` | 0 | 40 |
| 修改 | `design/brand/any-logo-t2/README.md` | 3 | 3 |
| 修改 | `design/brand/any-logo-t2/build_delivery_sheet.py` | 2 | 2 |
| 修改 | `design/brand/any-logo-t2/build_t2_kit.py` | 3 | 3 |
| 修改 | `design/brand/any-logo-t2/delivery-sheet.html` | 2 | 2 |
| 移除 | `desktop_launcher.py` | 0 | 4 |
| 移除 | `desktop_native/CoreLaunch.cs` | 0 | 93 |
| 移除 | `desktop_native/LocalCore.cs` | 0 | 355 |
| 移除 | `desktop_native/NativeStyle.cs` | 0 | 154 |
| 移除 | `desktop_native/PreviewWindow.cs` | 0 | 569 |
| 移除 | `desktop_native/README.md` | 0 | 97 |
| 移除 | `desktop_native/WorkspaceView.cs` | 0 | 670 |
| 移除 | `desktop_native/build.ps1` | 0 | 31 |
| 移除 | `desktop_shell/__init__.py` | 0 | 1 |
| 移除 | `desktop_shell/backend.py` | 0 | 229 |
| 移除 | `desktop_shell/main.py` | 0 | 243 |
| 移除 | `desktop_tauri/placeholder/index.html` | 0 | 10 |
| 移除 | `desktop_tauri/src-tauri/Cargo.lock` | 0 | 5347 |
| 移除 | `desktop_tauri/src-tauri/Cargo.toml` | 0 | 40 |
| 移除 | `desktop_tauri/src-tauri/build.rs` | 0 | 44 |
| 移除 | `desktop_tauri/src-tauri/capabilities/main.json` | 0 | 16 |
| 移除 | `desktop_tauri/src-tauri/icons/icon.icns` | - | - |
| 移除 | `desktop_tauri/src-tauri/icons/icon.ico` | - | - |
| 移除 | `desktop_tauri/src-tauri/permissions/autogenerated/any_choose_agent_file.toml` | 0 | 11 |
| 移除 | `desktop_tauri/src-tauri/permissions/autogenerated/any_choose_workdir.toml` | 0 | 11 |
| 移除 | `desktop_tauri/src-tauri/src/backend.rs` | 0 | 856 |
| 移除 | `desktop_tauri/src-tauri/src/lib.rs` | 0 | 230 |
| 移除 | `desktop_tauri/src-tauri/src/main.rs` | 0 | 8 |
| 移除 | `desktop_tauri/src-tauri/src/platform.rs` | 0 | 219 |
| 移除 | `desktop_tauri/src-tauri/tauri.conf.json` | 0 | 24 |
| 修改 | `docs/ANY-DESIGN.md` | 1 | 1 |
| 修改 | `docs/ARCHITECTURE_PHASE3_2026-12-16.md` | 8 | 0 |
| 修改 | `docs/COMPATIBILITY.md` | 3 | 2 |
| 修改 | `docs/MACOS.md` | 1 | 3 |
| 修改 | `docs/UI_INTERACTIONS.md` | 1 | 1 |
| 修改 | `docs/UPDATES.md` | 1 | 1 |
| 修改 | `make_icon.py` | 0 | 7 |
| 修改 | `packaging/README.txt` | 1 | 0 |
| 修改 | `packaging/any-desktop.iss` | 1 | 47 |
| 移除 | `packaging/any.iss` | 0 | 91 |
| 移除 | `packaging/build-any.command` | 0 | 11 |
| 修改 | `packaging/build_electron_macos.sh` | 1 | 1 |
| 修改 | `packaging/build_macos.sh` | 0 | 35 |
| 修改 | `packaging/build_macos_python.py` | 5 | 7 |
| 修改 | `packaging/build_release.py` | 0 | 23 |
| 修改 | `packaging/build_report.py` | 4 | 7 |
| 修改 | `packaging/check_versions.py` | 3 | 9 |
| 移除 | `packaging/desktop-readme.txt` | 0 | 19 |
| 修改 | `packaging/macos-python-readme.txt` | 1 | 10 |
| 修改 | `pyproject.toml` | 0 | 1 |
| 修改 | `tests/test_desktop_shell.py` | 40 | 490 |
| 修改 | `tests/test_headless.py` | 23 | 32 |
| 修改 | `tests/test_icons.py` | 1 | 3 |
| 修改 | `tests/test_logging_and_errors.py` | 3 | 3 |
| 修改 | `tests/test_macos_distribution.py` | 4 | 8 |
| 修改 | `website/support.html` | 1 | 1 |

### M2 · [28b891f](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/28b891f)

32 files changed, 8900 insertions(+), 7427 deletions(-)

| 操作 | 文件 | 增 | 删 |
| --- | --- | ---: | ---: |
| 修改 | `bridge/member_package.py` | 1 | 0 |
| 修改 | `bridge/room.py` | 223 | 2944 |
| 新增 | `bridge/room_board.py` | 90 | 0 |
| 新增 | `bridge/room_files.py` | 245 | 0 |
| 新增 | `bridge/room_members.py` | 531 | 0 |
| 新增 | `bridge/room_prompts.py` | 378 | 0 |
| 新增 | `bridge/room_runner.py` | 900 | 0 |
| 新增 | `bridge/room_store.py` | 713 | 0 |
| 新增 | `bridge/room_undo.py` | 267 | 0 |
| 新增 | `bridge/room_view.py` | 109 | 0 |
| 新增 | `bridge/routes/__init__.py` | 101 | 0 |
| 新增 | `bridge/routes/agents.py` | 310 | 0 |
| 新增 | `bridge/routes/devices.py` | 471 | 0 |
| 新增 | `bridge/routes/external.py` | 198 | 0 |
| 新增 | `bridge/routes/projects.py` | 79 | 0 |
| 新增 | `bridge/routes/rooms.py` | 474 | 0 |
| 新增 | `bridge/routes/system.py` | 385 | 0 |
| 修改 | `bridge/terminal.py` | 163 | 2607 |
| 新增 | `bridge/terminal_commands.py` | 1476 | 0 |
| 新增 | `bridge/terminal_modals.py` | 496 | 0 |
| 新增 | `bridge/terminal_widgets.py` | 827 | 0 |
| 修改 | `bridge/web.py` | 131 | 1872 |
| 新增 | `bridge/web_auth.py` | 214 | 0 |
| 新增 | `bridge/web_io.py` | 96 | 0 |
| 修改 | `build_exe.ps1` | 1 | 0 |
| 修改 | `docs/ARCHITECTURE_PHASE3_2026-12-16.md` | 11 | 0 |
| 修改 | `packaging/build_app_bundle.py` | 1 | 0 |
| 修改 | `packaging/build_macos.sh` | 1 | 1 |
| 修改 | `packaging/check_runtime_abi.py` | 3 | 0 |
| 修改 | `pyproject.toml` | 1 | 1 |
| 修改 | `tests/test_app_bundle_build.py` | 3 | 1 |
| 修改 | `tests/test_cli.py` | 1 | 1 |

### M3 · [879b1c0](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/879b1c0)

16 files changed, 706 insertions(+), 101 deletions(-)

| 操作 | 文件 | 增 | 删 |
| --- | --- | ---: | ---: |
| 修改 | `bridge/data_export.py` | 11 | 1 |
| 修改 | `bridge/detached_jobs.py` | 9 | 0 |
| 修改 | `bridge/execution.py` | 2 | 1 |
| 修改 | `bridge/member.py` | 7 | 3 |
| 修改 | `bridge/room.py` | 7 | 3 |
| 修改 | `bridge/room_files.py` | 3 | 0 |
| 修改 | `bridge/room_history.py` | 11 | 2 |
| 修改 | `bridge/room_runner.py` | 2 | 0 |
| 新增 | `bridge/room_sqlite.py` | 360 | 0 |
| 修改 | `bridge/room_store.py` | 68 | 87 |
| 修改 | `bridge/room_undo.py` | 8 | 2 |
| 修改 | `bridge/web.py` | 1 | 0 |
| 修改 | `bridge/workspace.py` | 30 | 0 |
| 修改 | `docs/ARCHITECTURE_PHASE3_2026-12-16.md` | 13 | 0 |
| 新增 | `tests/test_room_sqlite.py` | 166 | 0 |
| 修改 | `tests/test_rt.py` | 8 | 2 |

### M4 · [73916ed](https://github.com/lugen4570-hash/AnY_Agents_and_You/commit/73916ed)

79 files changed, 11098 insertions(+), 10212 deletions(-)

| 操作 | 文件 | 增 | 删 |
| --- | --- | ---: | ---: |
| 修改 | `.github/workflows/ci.yml` | 2 | 1 |
| 修改 | `.github/workflows/release-bundle.yml` | 3 | 2 |
| 修改 | `.github/workflows/release-windows.yml` | 5 | 4 |
| 修改 | `bridge/access.py` | 2 | 0 |
| 修改 | `bridge/devices.py` | 12 | 1 |
| 修改 | `bridge/http_server.py` | 16 | 1 |
| 修改 | `bridge/room.py` | 13 | 0 |
| 修改 | `bridge/room_runner.py` | 2 | 0 |
| 修改 | `bridge/room_store.py` | 5 | 0 |
| 修改 | `bridge/routes/system.py` | 1 | 1 |
| 新增 | `bridge/sse_hub.py` | 241 | 0 |
| 修改 | `bridge/version.py` | 3 | 3 |
| 修改 | `bridge/web.py` | 4 | 1 |
| 修改 | `build_exe.ps1` | 2 | 0 |
| 修改 | `desktop_electron/main.cjs` | 2 | 1 |
| 修改 | `desktop_electron/package-lock.json` | 2 | 2 |
| 修改 | `desktop_electron/package.json` | 1 | 1 |
| 修改 | `desktop_electron/tests/smoke.cjs` | 15 | 1 |
| 新增 | `desktop_electron/tests/workspace-flow.cjs` | 52 | 0 |
| 修改 | `docs/ARCHITECTURE_PHASE3_2026-12-16.md` | 14 | 0 |
| 修改 | `index.html` | 1 | 16 |
| 修改 | `packaging/any-desktop.iss` | 1 | 1 |
| 修改 | `packaging/build_macos.sh` | 1 | 1 |
| 修改 | `pyproject.toml` | 1 | 1 |
| 修改 | `static/agent-settings.js` | 7 | 0 |
| 修改 | `static/app-chat.js` | 7 | 0 |
| 修改 | `static/app-core.js` | 31 | 3 |
| 修改 | `static/app-meeting.js` | 14 | 0 |
| 修改 | `static/app-runtime.js` | 55 | 3 |
| 修改 | `static/app-viewer.js` | 10 | 0 |
| 新增 | `static/app/appearance.css` | 428 | 0 |
| 新增 | `static/app/composer-bar.js` | 602 | 0 |
| 新增 | `static/app/composer.css` | 351 | 0 |
| 新增 | `static/app/connections.css` | 504 | 0 |
| 新增 | `static/app/contacts.js` | 809 | 0 |
| 新增 | `static/app/conversation.css` | 242 | 0 |
| 新增 | `static/app/device-pairing.js` | 702 | 0 |
| 新增 | `static/app/devices.css` | 215 | 0 |
| 新增 | `static/app/drawers.css` | 294 | 0 |
| 新增 | `static/app/events.js` | 61 | 0 |
| 新增 | `static/app/guide-content.js` | 676 | 0 |
| 新增 | `static/app/guide-steps.js` | 56 | 0 |
| 新增 | `static/app/harness-models.js` | 792 | 0 |
| 新增 | `static/app/host-connections.js` | 163 | 0 |
| 新增 | `static/app/inspector-tabs.js` | 793 | 0 |
| 新增 | `static/app/layout.css` | 192 | 0 |
| 新增 | `static/app/main.js` | 17 | 0 |
| 新增 | `static/app/onboarding.css` | 359 | 0 |
| 新增 | `static/app/settings-center.js` | 1239 | 0 |
| 新增 | `static/app/settings.css` | 311 | 0 |
| 新增 | `static/app/theme-i18n.js` | 297 | 0 |
| 新增 | `static/app/theme.css` | 566 | 0 |
| 新增 | `static/app/workbench.css` | 493 | 0 |
| 修改 | `static/connections.js` | 7 | 1639 |
| 修改 | `static/execution-settings.js` | 7 | 0 |
| 修改 | `static/guide-center.js` | 5 | 731 |
| 修改 | `static/harness-ui.css` | 11 | 3966 |
| 修改 | `static/harness-ui.js` | 53 | 3745 |
| 修改 | `static/join.html` | 18 | 3 |
| 修改 | `static/model-settings.js` | 7 | 0 |
| 修改 | `static/qrcode.min.js` | 2 | 1 |
| 修改 | `static/workspace-bootstrap.js` | 3 | 2 |
| 修改 | `static/workspace.js` | 13 | 2 |
| 新增 | `tests/event-stream.cjs` | 59 | 0 |
| 新增 | `tests/frontend_sources.cjs` | 16 | 0 |
| 新增 | `tests/frontend_sources.py` | 9 | 0 |
| 修改 | `tests/run_all.py` | 4 | 1 |
| 修改 | `tests/test_devices.py` | 3 | 3 |
| 修改 | `tests/test_frontend_runtime.py` | 45 | 37 |
| 修改 | `tests/test_guide_center.py` | 6 | 6 |
| 修改 | `tests/test_harness_ui.py` | 17 | 16 |
| 修改 | `tests/test_math_rendering.py` | 5 | 3 |
| 修改 | `tests/test_meeting_navigation.py` | 1 | 1 |
| 修改 | `tests/test_model_settings.py` | 1 | 1 |
| 修改 | `tests/test_simplified_frontend.py` | 6 | 4 |
| 新增 | `tests/test_sse.py` | 100 | 0 |
| 修改 | `tests/test_ui_ux_batch1.py` | 4 | 2 |
| 修改 | `tests/test_ui_ux_batch2.py` | 4 | 2 |
| 修改 | `tests/test_ui_ux_batch3.py` | 5 | 3 |

## 解包和跨版本实测

首次正式构建以全部门禁通过后的 73916ed 为源。验证命令如下，输出目录和测试账号均在临时目录中。CLI 的文件列表与 Pages 工作流一致。

```bash
python packaging/build_app_bundle.py --source-ref HEAD --output-dir "$out"
python packaging/build_macos_python.py --source-ref HEAD --output-dir "$out"
python packaging/build_mcp.py --output-dir "$out"
git archive --format=tar.gz --prefix=AnY-CLI/ --output="$out/cli.tar.gz" HEAD -- bridge bridge_boot.py static index.html roundtable.py pyproject.toml README.md LICENSE docs/CLI.md packaging/member-readme.md packaging/start-member.bat packaging/start-member.command
cd "$out"
tar -xzf cli.tar.gz
for file in AnY-*.zip; do unzip -tq "$file"; done
unzip -p AnY-MCP-2.8.84.zip any-mcp.pyz >any-mcp.pyz
python any-mcp.pyz </dev/null
(cd AnY-CLI && python -m bridge.cli --help)
```

- 对业务包和 macOS Python 包分别使用 zipfile 与 CLI 归档逐字节比对 37 项，覆盖 routes、SQLite、SSE、终端拆分模块、index 及 static/app 的所有 23 个文件。解压三种归档后运行 `python -c 'import bridge.web,bridge.routes,bridge.room_sqlite,bridge.sse_hub'`。成员 ZIP 两份各 105 个条目，CRC 通过，后端模块与 CLI 相同。成员端使用 Tk，不分发浏览器界面。MCP 是独立 stdio 转发器，保留其最小依赖集合。
- 从 `git archive d18c420 bridge bridge_boot.py` 在临时目录运行旧核心，创建含两条消息、一个撤回标记和一项待办的会话。分别以 CLI、业务包、macOS Python 解包目录为工作目录打开同一测试数据，首次打开后追加一条消息。三次均为 WAL，PRAGMA integrity_check 返回 ok，使用 sha256sum --check 确认 meeting.json、log.jsonl、recalled.json 未改动。调用 data_export.build 后将导出 ZIP 解至另一空目录，用旧核心重读，三条消息、撤回标记和待办均恢复。
- 另在 Electron 启动前给隔离核心准备含单步修改的临时 Git 仓库，在渲染进程调用 undoStep，确认预览列出 undo.txt，点击「确认撤回」后核对文件字节恢复。窗口流程与核心重连再次通过。
- Windows 和 macOS 的 PyInstaller 显式收集 bridge.routes，包含 sqlite3、bridge.room_sqlite、bridge.sse_hub 与整个 static 目录。桌面 ZIP、安装包和 MSIX 使用同一 Electron 资源目录。Electron 的 package-desktop.cjs 和 Python 打包脚本都递归包含子目录。MSIX 由 Windows 工作流验证并存为构建附件，未提交商店审核。

## 2.8.84 发布复核

使用 GitHub API 回下载三个 Release 的全部附件。逐文件按字节数和 SHA-256 对照 Release API 的 size 和 digest，再运行 sha256sum -c 校验随包清单、unzip -tq 校验 ZIP。Windows 的业务包校验文本为 CRLF，本地为 LF，校验值和 ZIP 字节完全一致。Windows 桌面 ZIP 内 resources/ui/static/app 下 23 个文件与产品源码逐字节相同。

### [v2.8.84-unsigned-windows](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.84-unsigned-windows)

| 附件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.84-win64.zip` | 16037349 | `01c994a0daa3956534ae19616fe8d89157010850256f977087028fcdd05c1906` |
| `AnY-App-2.8.84.zip` | 1673766 | `1f696505895d15667a45b9b3c6f1ef8ab2db81b66384d3bab0fd1a98ad04c7cc` |
| `AnY-Desktop-2.8.84-win64.zip` | 176095658 | `5b925611297926711faad2d7c7c2f8ad3c4e10fd0b52a90804dfda420c4ca2f0` |
| `AnY-Member-2.8.84.zip` | 465121 | `37ea5115799b594bfa19ad5e4b7b13b0a430c8d2bf78dd2871465ccc6a1309dc` |
| `AnY-Portable-2.8.84.exe` | 16289343 | `325e8117877faae7a6200a53886bf1f171d193c62bf13b7207b8f7a5ad25123e` |
| `AnY-Setup-2.8.84.exe` | 157900377 | `8dfbeb074566f1ef8ea5489c73b37f09e4950d9bea53e1c06139b5c02c98db09` |
| `build-report-2.8.84.json` | 2371 | `083e70fee99a3881db2212d8462afbe67a9bec6ba4f065e475487592e52b82a8` |
| `SHA256SUMS-2.8.84.txt` | 538 | `9c9783abc94ee209ee334eca98e27a72af46e3f3310dd66a9f1baea2f83412bf` |

### [v2.8.84-bundle](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.84-bundle)

| 附件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-App-2.8.84.zip` | 1673766 | `1f696505895d15667a45b9b3c6f1ef8ab2db81b66384d3bab0fd1a98ad04c7cc` |
| `AnY-App-2.8.84.zip.sha256` | 86 | `c82ce82cfc8424e9e693b33dddd219f1ad7f8de5bca541a0c51d795394577eb7` |

### [v2.8.84](https://github.com/lugen4570-hash/AnY_Agents_and_You/releases/tag/v2.8.84)

| 附件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `AnY-2.8.84-macOS-Python.zip` | 2868081 | `6ccbbb6ecd3cb658abbaef3bc8bfcbb149f70e76ffc56c84737d8e7fc5507821` |
| `AnY-MCP-2.8.84.zip` | 29692 | `94926fe25de1dfb3c98b140ae6665f6b8ceeeb16ca620892d1b877db88d30433` |
| `build-report-2.8.84-macOS-Python.json` | 435 | `cbf43ca364fd45ca77bed562a37d26972fa879858357747ee7dfff548b89e8cf` |
| `SHA256SUMS-2.8.84.txt` | 283 | `94ccbc003648b46b48af21a479e17b0867bb11f98e0b40a1f2c90c651522aca5` |

网页入口更新后执行 python packaging/check_versions.py --published、python tests/test_cli_installer_and_website.py（8 项，跳过 2）和 python tests/test_macos_distribution.py（1 项）。均通过。平台工作流和官网实测见[交接记录](HANDOFF.md)。


CLI 使用 `cli-v2.8.74` 指向的产品提交构建。Pages 部署任务回下载的 `any-cli-73916ed6ac4225961ad8380521690297e44e7d0e.tar.gz` 与本地归档一致，1,149,485 字节，SHA-256 为 `cbc3a97e5ccae3464ec103935bb3683d9c96b07657b4279ed019cca60d9434a1`。Pages 的两个验证步骤均通过。云机访问 Pages 域名时代理返回 403，线上核验来自该部署任务的日志。
