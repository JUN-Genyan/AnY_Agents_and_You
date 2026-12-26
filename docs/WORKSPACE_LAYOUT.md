# 工作区目录与归类规则

本文档约定本机项目目录的职责边界和文件归类方式，适用于所有协作人与所有 Coding Agent / Harness（Antigravity、Claude Code、Codex、Gemini CLI、OpenCode 等）。

## 1. 根目录分工

| 路径 | 用途 | 规则 |
| --- | --- | --- |
| `D:\AnY\` | Windows **已安装桌面端与 CLI 运行目录** | 只留安装程序管理的文件、`data/`、`cli/`；**禁止**在里面放源码、脚本、测试缓存或日志 |
| `D:\AnY-source\` | **Git 源码主仓库**（`JUN-Genyan/AnY_Agents_and_You`） | 保持 `git status` 干净，根目录只放项目必需的入口、构建与配置文件 |
| `D:\AnY-source\_local\` | **仅本机保留的非 Git 工作区**（已被 `.gitignore` 忽略） | 统一存放研究笔记、品牌探索、临时报告、本地运维脚本、草稿与一次性脚本；**绝不提交到 Git** |
| `D:\AnY-source\.worktrees\` | 隔离开发分支的工作树 | 仅在并行任务需要时创建；分支合并进 `main` 后及时 `git worktree remove`（保留分支历史） |

## 2. `_local/` 归类结构

任何需要保留在本机、但不应进入主仓库 Git 的内容，一律放进 `_local/` 对应子目录：

```text
_local/
  notes/       # 调研笔记、竞品分析、体验问题记录、推广/自荐文档、旧代码审查记录
  brand/       # Logo 探索稿、未定稿视觉素材、设计对照图
  prototypes/  # 官网或 UI 的历史/实验原型（不进入正式发布线）
  ops/         # 本机云账号调试脚本、工单草稿、环境排查记录（严禁写入密钥）
  drafts/      # 未合并或未发布的方案草稿、多 Agent 协作中间记录
  reports/     # 本机验证截图、轻量化 QA 记录（禁止长期堆积数百 MB 的旧安装包副本）
  scratch/     # 一次性排查脚本、临时日志、抓包/导出的中间产物
```

## 3. 文件放置决策规则

新增文件前，按以下顺序判断位置：

1. **是否属于正式产品源码、测试、CI 或项目文档？**
   - 是 → 放进仓库对应正式目录（`bridge/`、`static/`、`desktop_electron/`、`packaging/`、`tests/`、`docs/`、`website/` 等），并在完成后提交推送。
2. **是否是只在当前任务用一次的临时脚本、日志或测试输出？**
   - 是 → 放进系统临时目录（Windows `%TEMP%` / macOS・Linux `/tmp`），或放进 `_local/scratch/` 并在任务结束时删除。
   - **禁止**在仓库根目录新建 `.testtmp*`、`*.log`、`probe*.py`、`nul` 等散落文件。
3. **是否是本机需要保留、但不属于开源仓库发布内容的文件？**
   - 是 → 放进 `_local/<对应分类>/`。
4. **是否是已移除/私有化功能的源码？**
   - 是 → 放进对应私有仓库（例如工程空间画布已迁移至私有仓库 `JUN-Genyan/AnY-engineering-space`），**不要**把未跟踪副本留在公开主仓库的 `bridge/`、`static/` 或 `tests/` 下。
5. **是否是构建或下载验证产物（`.exe` / `.dmg` / `.msix` / `.zip` / `.tar.gz` / `target/`）？**
   - 每次推送/发布构建完成后，**仅在 `dist/` 保留一份当前最新版本的本地安装包**（例如 Windows 为 `dist/AnY-Setup-<版本>.exe`，已通过大小与 SHA-256 校验），方便随时本机重装或验收；
   - 其余临时下载包、中间产物及历史旧版本安装包验证完毕后立即删除，不在 `reports/`、`dist/` 或 `build/` 长期囤积旧版本。

## 4. 任务收尾与自动检查

每个 Harness 在结束一批工作、或用户要求「整理项目文件夹 / 推」之前，应运行：

```bash
# 只读检查（默认）：列出可清理缓存/临时文件，以及未归类的未跟踪文件
python packaging/tidy_workspace.py

# 执行安全清理（仅删除明确的缓存与临时垃圾，不触碰 data/、_local/ 和源码）
python packaging/tidy_workspace.py --apply

# 如需一并清理旧构建产物（build/、dist/、空壳桌面缓存）
python packaging/tidy_workspace.py --apply --clean-build
```

## 5. 安全红线

- **绝对禁止自动删除**：`data/`（用户会话与配置）、`_local/`（本地留存资料）、`.git/`、仍在使用的 `.worktrees/`、以及含未合并提交的工作树。
- **严禁提交**：任何 API Key、Token、凭据、`data/`、`_local/`、`supabase/.temp/`。
- 在 Windows PowerShell 中注意不要把输出重定向到字面量文件 `nul`（改用 `$null` 或 `Out-Null`）。
