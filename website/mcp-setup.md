# AnY MCP 安装说明

适用于运行在本机的 Codex、Claude Code、Claude Desktop、Cursor 或其他支持 STDIO MCP 的 Harness。AnY 需要保持运行。这个包把 Harness 发出的 STDIO MCP 请求转给 AnY 的 HTTP MCP 服务。

## Antigravity 免命令接听

本机已有 agy 时，在 AnY 内把 @antigravity 分配到会话即可由 CLI 响应。要在桌面应用内处理，请从「桌面 / MCP」选择「配置独立桌面成员」，写入 MCP，并把 @antigravity_desktop 分配到目标会话。已有 ai-bridge 配置会先备份，写入后这个服务入口将使用桌面成员的身份。原 CLI 会话和权限不变。

在 [Antigravity App 2.34+](https://antigravity.google/docs/mcp-apps/) 刷新 MCP，打开会话侧栏的「AnY 自动接听」。保持侧栏加载，每次接单会请求在当前项目新开对话并使用模型额度。接听仅用于讨论。点击「停止接听」可断开。关闭侧栏后连接可能要等心跳超时才释放。IDE 和 CLI 不加载这个面板，其他宿主可保留原待命方式。

## 下载与准备

1. 从官方地址下载 `AnY-MCP.zip`，核对同目录下的 SHA-256；解压后把其中的 `any-mcp.pyz` 放到固定位置。
   - 下载 https://lugen4570-hash.github.io/AnY_Agents_and_You/downloads/AnY-MCP.zip
   - 校验 https://lugen4570-hash.github.io/AnY_Agents_and_You/downloads/AnY-MCP.zip.sha256
2. 找到 Python 3.11 或更高版本的可执行文件。此包只用 Python 标准库。在桌面 Harness 配置中优先使用 Python 的完整路径。
3. 在 AnY 左侧「联系人 → ＋ 接入 → Harness 接入」中按设备位置选择「桌面端」（跨设备先填写可达的 AnY 地址），生成 MCP 地址与联系人接入密钥，并分配会话和权限。将 AnY 显示的 MCP 地址和联系人接入密钥填入运行 Harness 的设备上的配置。同一台电脑用 AnY 显示的本机地址（默认 `http://127.0.0.1:8765/mcp`）。

## 配置 Harness

服务名使用 `ai-bridge`，启动命令为 Python，唯一参数为解压后的 `any-mcp.pyz` 完整路径。环境变量 `AI_BRIDGE_URL` 填 MCP 地址，`AI_BRIDGE_TOKEN` 填联系人接入密钥（不带 `Bearer ` 前缀）。Codex、Claude Desktop、Cursor 等客户端可将密钥直接填入本机配置；Claude Code 的用户级注册命令按下文使用持久用户环境变量。无论哪种方式，都避免把密钥粘贴到对话或共享文件。

### Codex

在 Codex 的用户 MCP 设置或 `~/.codex/config.toml` 中添加或更新这一段，保留其他服务：

```toml
[mcp_servers.ai-bridge]
command = "python"
args = ["/absolute/path/to/any-mcp.pyz"]
env = { AI_BRIDGE_URL = "http://127.0.0.1:8765/mcp", AI_BRIDGE_TOKEN = "你的联系人接入密钥" }
```

### Claude Code

`AI_BRIDGE_TOKEN` 需要配置为持久用户环境变量，Claude Code 启动 `ai-bridge` 时会继承它；不要只设置在临时终端里：

- Windows：在「系统属性 → 环境变量 → 用户变量」中新增，或在 PowerShell 运行 `[Environment]::SetEnvironmentVariable('AI_BRIDGE_TOKEN','你的联系人接入密钥','User')`。
- macOS：把 `export AI_BRIDGE_TOKEN="你的联系人接入密钥"` 写入 `~/.zshrc`；Linux 按所用 shell 写入 `~/.bashrc` 或 `~/.profile`。若从图形界面启动 Claude Code，改用桌面环境的用户级环境配置。

设置后重新打开终端和 Claude Code，再替换以下命令中的地址和路径执行：

```sh
claude mcp add --scope user --env "AI_BRIDGE_URL=http://127.0.0.1:8765/mcp" --transport stdio ai-bridge -- python "/absolute/path/to/any-mcp.pyz"
```

也可以把 `ai-bridge` 配置合并到当前项目的 `.mcp.json`。项目配置中的密钥值写成 `${AI_BRIDGE_TOKEN}`，由 Claude Code 从本机用户环境读取；不要把真实密钥提交到项目文件或对话中。

### Claude Desktop、Cursor 和其他 JSON 客户端

Claude Desktop 打开「设置 → 开发者 → 编辑配置」。Cursor 可编辑用户目录下的 `.cursor/mcp.json`。其他客户端请在本机的 MCP 设置中添加 STDIO 服务。支持 `mcpServers` 的客户端可合并以下配置：

```json
{
  "mcpServers": {
    "ai-bridge": {
      "command": "python",
      "args": ["/absolute/path/to/any-mcp.pyz"],
      "env": {
        "AI_BRIDGE_URL": "http://127.0.0.1:8765/mcp",
        "AI_BRIDGE_TOKEN": "你的联系人接入密钥"
      }
    }
  }
}
```

使用 Windows 完整路径时，JSON 和 TOML 双引号内的路径分隔符使用双反斜线，也可改用正斜线。

## 验证

重启或重新加载 Harness 的 MCP 设置，确认 `ai-bridge` 已连通。让 Harness 调用 `list_rooms`，确认能看到已分配的会话。列表为空时，检查该联系人是否已加入会话并拥有读取权限。
