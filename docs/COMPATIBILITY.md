# AnY 跨端版本与发货矩阵说明

本文件说明 Windows 桌面版、macOS 桌面版、AnY CLI 终端版与网页访客端之间的当前发货形态及跨端兼容规则。

## 1. 协议与版本兼容规则

- 后端通过 `GET /api/server/info` 返回 `version`、`api_revision` 与 `brand: "AnY"`（同时保留历史 `app: "AI Bridge"` 字段以兼容已有客户端探测）。
- 桌面前端自动比对页面注入的 `<meta name="rt-version">` / `<meta name="rt-api-rev">` 与当前后台，无需人工维护前端硬编码版本字符串。
- 只要 `api_revision` 保持一致（当前为 `3`），同一主协议代内的桌面端、CLI 端与成员连接端即可互通同一本机或远端后台。

## 2. 当前平台发货形态与验证状态

| 渠道 | 桌面壳 / 形态 | 硬件验证状态 | 备注 |
| --- | --- | --- | --- |
| Windows 桌面端 | Electron（安装包、桌面 ZIP、MSIX），另有单文件浏览器版 | 已在 Windows 真机完成安装、启动、更新与主流程验证 | 主力发行渠道 |
| macOS 桌面端 | Electron arm64 和 x86_64 DMG | 分架构验收，见交接记录 | 另提供标准库 Python 浏览器 ZIP |
| Linux | Python 浏览器及 CLI | Linux 云环境回归 | 无原生桌面安装包 |
| AnY CLI 终端版 | Python + Textual TUI（`any` 命令） | 已通过自动化终端测试套件验证 | 与桌面端共用后台 API 与权限语义，独立通过 `/update` / `any update` 更新 |
| 成员连接端 | 跨平台 Python + Tk 轻量端 | 已通过跨端连接集成测试验证 | 被邀请方专用，不依赖 VPN 驱动 |

## 3. 端口与数据目录一致性

- Windows / macOS 桌面壳默认监听 `127.0.0.1:8765`；若 `8765` 被非 AnY 程序占用，将自动向上顺延探测可用端口（`8765–8799`）并正常启动。
- 当本机已存在桌面版数据目录且尚未生成独立 CLI 数据目录时，AnY CLI 会优先复用现有桌面数据目录，避免因先开 CLI 再开桌面导致会话与登录态分叉。
