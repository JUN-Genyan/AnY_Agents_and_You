# AnY 工作区记忆

小改动完成必要验证后直接提交并推送 `main`；只提交本次工作相关文件，保留用户无关未提交修改，不上传本机会议数据、凭据或临时产物。

## 核心工作约定

- **多端同步迭代（2026-12-05）**：任何迭代/修复须同步核对桌面端、CLI、便携版及成员连接端，覆盖 Windows、macOS（Apple 芯片与 Intel）和 Linux 的实现、真实入口、测试、构建与发布状态；有阻塞须如实写入交接记录与汇报，不虚报已完成。详见 [docs/RELEASE_WORKFLOW.md](docs/RELEASE_WORKFLOW.md)。
- **「推」= 完整发布（2026-11-15）**：用户说“推”表示一次性完成源码提交推送 → 递增版本（`--bump patch/minor/major`）→ 构建各端安装包/便携版并验收 → 发 GitHub Release 并设 `Latest` → 同步官网（https://jun-genyan.github.io/AnY_Agents_and_You/ ）与 `website/update.json` → 按「3 大改 + 7 小改」跑 `python packaging/prune_releases.py` 清理旧版 → **在本机 `dist/` 保留一份最新安装包并校验 SHA-256（替换旧包）** → 提交推送交接收尾。完整步骤见 [docs/RELEASE_WORKFLOW.md](docs/RELEASE_WORKFLOW.md)。
- **工作区整洁（所有 Harness 必读）**：遵守 [docs/WORKSPACE_LAYOUT.md](docs/WORKSPACE_LAYOUT.md)。主仓库禁止遗留 `.testtmp*`、`*.log`、`probe*.py`、`nul`；本地非 Git 资料放 `_local/`；及时清理旧构建包（仅在 `dist/` 保留最新一份安装包）与已合并 `.worktrees/`；`D:\AnY\` 仅用于安装运行与 `data/`/`cli/`，不混放开发文件。复杂任务或发布前运行 `python packaging/tidy_workspace.py`（安全清理加 `--apply`）。
- **测试约定**：Python 单测须按文件单独运行（如 `cd tests && python -m unittest test_members`），避免同进程混跑因 `LOG_DIR` 改写串扰导致假失败。`test_members` 中 `test_connector_subprocess_executes_in_its_own_folder_and_keeps_session` 在本机 Windows 干净 HEAD 上属既有失败，非回归（Windows CI 通过）。

## 产品原则速查

- **核心定位**：Harness 时代的**零配置图形化协同工作台与安全驾驶舱**（服务下沉开发者与普通团队），所有交互与文案优先降低配置门槛。
- **已取消特性**：API Key 直连功能已取消并删除（`bridge/direct_model.py` 等），仅对老用户遗留 direct 数据做优雅降级、不删用户数据。
- 商业化切分（Open Core）、推广融资与优先项详见 [docs/PRODUCT_STRATEGY.md](docs/PRODUCT_STRATEGY.md)。

