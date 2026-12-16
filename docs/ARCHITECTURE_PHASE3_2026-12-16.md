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
