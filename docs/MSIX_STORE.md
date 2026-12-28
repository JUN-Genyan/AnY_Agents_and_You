# Microsoft Store MSIX 打包与上架指南

AnY Windows 桌面端支持构建 Microsoft Store 专用 MSIX 包（内置 `AnYCore.exe` 与前端资源，使用 `rescap:runFullTrust` 以支持调用用户本机的 Claude Code / Codex / Gemini CLI / Git 等开发工具链）。

## 1. 产品标识（单一真源：`packaging/msix_store.json`）

- **Package/Identity/Name**：`FD3CD186.AnYagentsandyou`
- **Package/Identity/Publisher**：`CN=24AE7AE8-0275-4797-AEB8-AFFD8B11DF9C`
- **PublisherDisplayName**：`蔡庚衍`
- **DisplayName**：`AnY_agents and you`（须与 Partner Center 保留应用名称一致）
- **Store ID**：`9NZST5K4R2LT`
- **商店页链接**：`https://apps.microsoft.com/detail/9NZST5K4R2LT`
- **官网直装链接（过审后启用）**：`https://get.microsoft.com/installer/download/9NZST5K4R2LT`

## 2. MSIX 运行时行为说明

- **数据目录**：MSIX 安装在只读的 `WindowsApps` 目录。运行时统一将数据保存在非虚拟化的 `%USERPROFILE%\.any\data`，确保：
  - 卸载或重装 MSIX 时历史会话数据不丢失；
  - 外部 CLI（Claude Code / Codex / Gemini CLI / AnY CLI）可直接读取会话附件目录；
  - 首次启动若检测到旧版 Inno Setup 的 `%LOCALAPPDATA%\Programs\AnY\data` 存在历史数据且新目录尚空，自动执行一次性非破坏性复制迁移。
- **更新管理（合规要求）**：MSIX 包内包含 `resources/distribution.json`（`channel: "microsoft_store"`）。运行时应用内更新接口返回 `store_managed`，禁用外部 `.exe` 自更新下载与覆盖安装，符合 Microsoft Store 政策 10.2.1。

## 3. 本地构建与校验

```powershell
.\build_msix.ps1 -BuildCore
```

产物位于 `dist/AnY-<版本>-win-x64.msix`，脚本会自动运行 `packaging/verify_msix.py` 校验 `AppxManifest.xml` 标识、版本号（4 段 `x.y.z.0`）、`runFullTrust`、内置核心与图标资源（无 `SampleAppx` 占位图）。

> 上传到 Microsoft Partner Center 的 `.msix` **不需要本地签名**；Microsoft Store 审核通过后会使用微软受信任证书自动重签并托管分发。

## 4. Partner Center 提交审核要点

1. 在 Partner Center → `AnY_agents and you` → 创建新提交；
2. **程序包**：上传 `dist/AnY-<版本>-win-x64.msix`；
3. **受限功能说明（runFullTrust 认证备注 / Notes for certification）**：

```text
AnY is a local multi-AI coding workbench packaged as a Desktop Bridge (MSIX) Electron application.
It requires the runFullTrust capability solely to:
1. Run its bundled local loopback server (127.0.0.1) for the desktop UI.
2. Spawn user-installed developer CLI tools (such as git, node, python, claude, codex, gemini) inside user-selected local project directories at the user's explicit request.
3. Read/write user workspace files and store local session history under %USERPROFILE%\.any\data.
App updates are fully managed by Microsoft Store; in-app external installer downloads are disabled in Store builds.
```

4. **应用过审上架后的官网入口（2026-12-28 已切换）**：
   - 商店页 `https://apps.microsoft.com/detail/9NZST5K4R2LT` 与微软直装链接 `https://get.microsoft.com/installer/download/9NZST5K4R2LT` 已作为官网（中/英文）Windows 桌面端的统一主入口（`website/index.html`、`website/download.html`、`website/support.html`），不再在官网展示未签名 `AnY-Setup-*.exe` 与 `AnY-Portable-*.exe` 下载入口。
   - `website/update.json` 与 GitHub Releases 仍继续保留 `AnY-Setup-*.exe` / `AnY-Portable-*.exe` 产物，仅用于存量非商店版用户的应用内自动更新兼容；Store 渠道由微软签名、全球 CDN 分发并自动更新，但每个新版本仍须重新提交认证，线上版本号以微软审核结果为准。

## 5. Store 更新自动提交（GitHub Actions）

仓库提供手动触发的 `.github/workflows/publish-store.yml`。它不重新构建，而是从一次已经成功的 `Build AnY (Windows)` 运行中下载同一个 MSIX 产物，并核对：

- 运行必须成功且属于 `Build AnY (Windows)`；
- Windows artifact 名称、版本与源码提交；
- `build-report-<版本>.json` 的版本、源码提交和干净工作区标记；
- `packaging/verify_msix.py` 的包内容、版本、身份、资源与单 PRI 约束；
- 文件大小与 SHA-256 在验证前后保持一致。

默认 `commit_submission=false`，发布命令带 `--noCommit`，只上传并保留 Partner Center 草稿，便于第一次自动化试跑后人工检查。确认草稿无误后可在 Partner Center 手动提交认证；流程稳定后再用 `commit_submission=true` 让 CLI 上传后直接提交认证。无论哪种模式，微软审核仍然不可跳过。

当前公开版 `msstore` 0.4.4 尚不支持一次性清空旧包的 `--replacePackages`；CLI 会用新包替换提交中第一个同扩展名包。AnY Store 目前只有 x64 MSIX，正常情况下不会产生多包残留，但每次草稿都应人工核对包列表，尤其以后增加 ARM64 或多包并存时。

### 5.1 一次性 Entra / Partner Center 授权

1. 在 Partner Center 关联的 Entra 租户中创建独立应用注册。不要复用 Azure Artifact Signing 的服务主体，避免签名与商店提交权限互相扩大影响面。可使用 Azure CLI（需要相应租户权限）：

```powershell
az ad app create --display-name "AnY Store Publisher" --sign-in-audience AzureADMyOrg
az ad sp create --id <application-client-id>
az ad app credential reset --id <application-client-id> --append --display-name github-actions-store --years 1
```

最后一条命令输出的 password/secret 只显示一次，不要提交仓库、写入本地明文文件或粘贴到聊天记录。也可以使用 `az ad app credential reset --create-cert` 改用证书凭据；`msstore reconfigure` 同时支持 client secret 与证书。

2. 打开 Partner Center → Account settings → User management → Microsoft Entra applications，把该 Entra 应用加入 Partner Center，并赋予 **Manager** 角色。此授权是 Partner Center 权限，Azure CLI 不能代替完成。
3. 记录 Partner Center 的 Tenant ID、Seller ID（Publisher ID）、应用注册的 Client ID 以及刚创建的 Client Secret/证书。
4. 在 GitHub 仓库创建环境 `microsoft-store-publish`（建议配置 required reviewers），并添加环境 secrets：
   - `PARTNER_CENTER_TENANT_ID`
   - `PARTNER_CENTER_SELLER_ID`
   - `PARTNER_CENTER_CLIENT_ID`
   - `PARTNER_CENTER_CLIENT_SECRET`

### 5.2 每次提交 Store 更新

1. 先运行并成功完成 `Build AnY (Windows)`，确认 MSIX 构建与运行时端到端测试通过；
2. 从该运行页面 URL 复制数字 run id；
3. 打开 Actions → **Submit Microsoft Store MSIX** → Run workflow，填入 run id；
4. 首次或重大元数据变更时保持 `commit_submission=false`，运行后检查 Partner Center 草稿中的包、年龄分级、受限能力说明与商店列表；稳定后可使用 `commit_submission=true`；
5. 认证通过后仍要在商店页核对线上版本号与 release notes。自动提交只减少手工上传和表单操作，不能消除认证等待。
