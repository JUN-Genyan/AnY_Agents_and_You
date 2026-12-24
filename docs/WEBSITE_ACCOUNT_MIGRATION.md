# 新账号官网迁移记录

2026-11：官网源码与使用说明链接指向 `lugen4570-hash/AnY_Agents_and_You`。目标站点为 `https://lugen4570-hash.github.io/AnY_Agents_and_You/`。

- GitHub Pages 工作流在缺少对应 Release 时可构建网页，但不发布不可用的更新清单或安装文件；发布附件存在时会校验安装包的大小和 SHA-256。
- 新仓库尚无 2.8.6 Release，网页下载入口暂时指向 Releases 页面并说明安装包尚未发布。
- GitHub Pages 已启用，`Deploy website` 工作流部署成功，站点首页返回 HTTP 200。由于新仓库尚无匹配的 Release，线上暂不发布更新清单及安装包。
- 新源码中的桌面更新器、更新清单生成器和项目文档已切换至新账号。已发布或本地现有安装包仍包含打包时的旧更新地址，不会因为源码修改而自动切换；发布新版本前须重新构建并验证实际安装包。

- 工作区发布约定中的目标仓库与官网地址也已迁移到新账号；“推”仍表示完整构建、发布、官网同步与验证。历史交接记录及原项目许可证保留原始署名。
- 本工作区的 Git `origin` 仍指向旧仓库，且新仓库的项目快照与本地提交历史不同；本次未改写远程配置或强推。将来发布前应确认新仓库权限并安全协调两个历史，避免误推旧仓库或覆盖新仓库。

## 2026-12：仓库转移至 `JUN-Genyan/AnY_Agents_and_You`

- GitHub 仓库已由 `lugen4570-hash/AnY_Agents_and_You` 转移至 `JUN-Genyan/AnY_Agents_and_You`，4 个 Actions Environments 与既有 Release 一并迁移。
- 官网地址切换为 `https://jun-genyan.github.io/AnY_Agents_and_You/`；源码更新器、安装脚本、CI、发布工具、文档、`AGENTS.md` 和云函数 `officialPage` 同步切换至 `JUN-Genyan` / `jun-genyan.github.io`。
- 历史 `docs/HANDOFF.md`、旧执行记录及许可证保留原始署名与路径记录。
