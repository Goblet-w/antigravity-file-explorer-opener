# File Explorer Opener (Antigravity Plugin + MCP App)

一个用于 **Google Antigravity** 的轻量官方插件（MCP App + 全局规则）：无需在对话中手动复制路径，在**对话回复内联卡片**中直接点击 **Show in File Explorer**，即可打开系统文件管理器并高亮选中目标文件。

## 效果预览

当对话中创建、修改、编译或引用本地文件时，回复下方会自动展示带 **Show in File Explorer** 与 **复制路径** 按钮的卡片：

![对话内联文件定位卡片](assets/demo-inline-card.png)

## 核心功能

1. **对话内联交互卡片（`show_files` + `rules/AGENTS.md`）**
   - 以对话为入口，涉及文件或目录时自动渲染文件卡片，提供一键 **Show in File Explorer**、**复制路径**（以及同目录多文件时的 **打开所在目录**）。
2. **Windows 资源管理器自动置顶与跨平台支持**
   - **Windows**：通过 Win32 `SHOpenFolderAndSelectItems` 精确选中目标文件，并自动提升窗口 Z-order 到屏幕最上层获得焦点（不被 Antigravity 遮挡）。
   - **macOS**：通过 `open -R` 在 Finder 中高亮显示，复制支持 `pbcopy`。
   - **Linux**：通过 `xdg-open` 打开所在目录，复制支持 `wl-copy` / `xclip` / `xsel`。

---

## 在其他设备上安装

### 前置依赖
- 设备需已安装 **Python 3** 且可在命令行中直接调用 `python`（Windows / macOS / Linux 均可；**预编译的前端文件 `dist/app.html` 已包含在仓库中，无需安装 Node.js**）。
- *macOS / Linux 提示*：如果系统默认只有 `python3` 而没有 `python` 命令，安装后将 `mcp_config.json` 中的 `"command": "python"` 改为 `"python3"` 即可。

### 方式一：使用 Antigravity CLI 一键安装（推荐）

```bash
agy plugin install https://github.com/Goblet-w/antigravity-file-explorer-opener
```

### 方式二：手动 `git clone` 安装（无需 `agy` CLI）

- **Windows (PowerShell)**：

  ```powershell
  git clone https://github.com/Goblet-w/antigravity-file-explorer-opener.git "$HOME\.gemini\config\plugins\file-explorer-opener"
  ```

- **macOS / Linux**：

  ```bash
  git clone https://github.com/Goblet-w/antigravity-file-explorer-opener.git ~/.gemini/config/plugins/file-explorer-opener
  ```

克隆完成后，Antigravity 会自动发现并加载插件（在 **Customizations > Installed** 中可查看或开关）。

---

## 本地测试与前端二次构建（可选）

### 运行后端与 MCP 协议测试

```bash
python scripts/test_server.py
```

### 重新打包前端 UI（仅修改 `ui-src/` 时需要）

```bash
cd ui-src
npm install
npm run build
```

打包产物会输出至 `dist/app.html`。

## License

[MIT](LICENSE)
