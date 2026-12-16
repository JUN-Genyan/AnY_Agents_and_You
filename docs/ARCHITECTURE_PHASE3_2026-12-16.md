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
