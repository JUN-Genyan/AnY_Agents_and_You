# 应用内更新

AnY **桌面端更新** 与 **CLI 端更新** 完全分离：

- **桌面端更新**：侧栏「更新」只检查官网 `update.json` / `macos-update-*.json`（对应 `bridge/version.py` 的 `VERSION`），用于在桌面应用中下载和升级桌面安装程序。CLI 自动拉起的本地后台（`ROUNDTABLE_CLI_MODE=1`）不会弹出桌面端更新提示。
- **CLI 端更新**：CLI 版本号由 `bridge/version.py` 的 `CLI_VERSION` 与官网 `cli/current.json`（及源码清单 `website/cli-release.json`）独立控制。在终端会话中输入 `/update`（仅检查）或 `/update install`（下载并切换版本），或在系统终端直接运行 `any update` / `any update --check`，均只更新 CLI 本体，不影响桌面端安装包。

首次从旧解压版升级桌面端时，先关闭 AnY，再手动运行安装程序，并在安装向导中选择旧程序文件夹，才能继续使用该文件夹下的 data。安装器卸载时保留 data。安装到其他文件夹不会自动迁移原会话数据。

当前安装程序未签名，哈希检查用于检测下载文件与版本清单不一致，不能代替受信任的代码签名。Windows 或浏览器仍可能提示扫描。

## 差分更新（Blockmap）

- 当 `RUNTIME_ABI` 未变更时，桌面端继续走轻量业务包热更（`AnY-App-<version>.zip`，约 2 MB）。
- 当 `RUNTIME_ABI` 变更导致必须升级完整安装包时，构建流水线会在安装包旁生成一个 `.blockmap` 索引文件（gzip 压缩的 JSON，记录 64 KB 分块 SHA-256 与锚点，约 100–200 KB），不会在官网下载页增加额外安装选项。
- Windows 安装器已关闭 `SolidCompression`，使未变更的 Electron / Python 文件在安装包内保持独立压缩流、字节完全一致；桌面端更新器会自动复用本机 `updates/` 中最近的旧安装包分块，仅通过 HTTP `Range` 下载变更分块，并在完成后校验整包 SHA-256。
- 若本机无旧安装包、缓存复用率低于 20%、服务端不支持 Range 或校验失败，会自动无感回退为完整安装包下载；首个非固实安装包（切换过渡版）仍需下载一次完整包。
- macOS Electron 版同样会在 DMG 旁生成 `.dmg.blockmap`（若 `~/Downloads` 保留上一版 DMG，可自动复用未变更分块）。CLI（`any update`，约 1.4 MB）和微软商店 MSIX（商店原生字节差分）不受影响。

## 发布新版本

- **大小版本规则**：
  - **小改（patch）**：`X.Y.Z`（`Z > 0`），日常修复与小功能迭代（如 `2.8.104` → `2.8.105`）。
  - **大改（minor / major）**：`X.Y.0` 或 `X.0.0`，阶段性功能升级或架构变更（如 `2.8.104` → `2.9.0` / `3.0.0`）。
  - `packaging/release_all.py` 支持 `--bump patch|minor|major`（也可直接传 `--version` / `--cli-version`）。
- **发行保留策略（3 大 7 小）**：
  - GitHub Releases 与远端标签默认只保留**最近 3 个大改版本（`X.Y.0`）**和**最近 7 个小改版本（`X.Y.Z`，`Z > 0`）**，并始终保护官网 `website/update.json` 与 `website/cli-release.json` 当前指向的版本。
  - GitHub Actions 构建产物（`upload-artifact`）统一配置 `retention-days: 7`，防止仓库产物无限堆积。
  - 可先预览再执行清理：`python packaging/prune_releases.py`（加 `--apply` 实际删除，`--delete-artifacts` 一并清理 Actions 构建产物）。
- **发布桌面端**：同时更新 `bridge/version.py`（`VERSION`）、`pyproject.toml`、`desktop_electron/package.json`、`desktop_electron/package-lock.json` 与 `packaging/any-desktop.iss`。用 `build_exe.ps1`、`build_electron.ps1` 构建核心和桌面入口并编译安装器；运行 `python packaging/make_update_manifest.py --notes "更新内容"`，连同安装包与 `website/update.json` 发布。
- **发布 CLI 端**：更新 `bridge/version.py` 的 `CLI_VERSION`，运行 `python packaging/make_cli_manifest.py --notes "CLI 更新内容"` 更新 `website/cli-release.json`（可按需打 `cli-v<CLI_VERSION>` 标签）；Pages 构建会独立生成 `_site/cli/current.json` 与源码归档包，无需触发桌面端重打包。
