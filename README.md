# Seywo

Seywo（See Your Work）是面向 Codex 的项目记忆插件。它按会话记录任务历史，围绕项目目标归纳阶段、决策和成果，并在新会话中提供可追溯的工作线索。

本地检索和上下文注入不调用模型。启用 Hooks 后，会话整理与跨会话项目归纳会使用当前配置的模型，产生额外用量。

## 在 Codex 中安装

本仓库同时提供插件市场清单和 Seywo 插件目录。将仓库添加为 Codex 插件市场后，安装 `seywo@seywo-local`：

```bash
codex plugin marketplace add https://github.com/DeadLining/seywo.git
codex plugin add seywo@seywo-local
```

在 Codex App 中，也可以通过“添加 → 添加插件市场”添加本仓库；稀疏路径使用 `.`。

Seywo 插件自带本地内核、MCP、面板和 Compact Hook，默认复用用户自己的 Codex 登录、provider 和模型，不需要独立应用或额外 API Key。同一个市场插件自动查找 Codex 已准备的工作区 Python，无需安装 `uv` 或系统 Python，也不下载额外解释器。首次连接 MCP 时联网准备固定版本依赖，保存在 Seywo 用户级私有缓存；Hook 和后台维护仅使用标准库，不依赖这次下载。宿主尚未准备工作区运行时时会明确报错，不会退回任意 PATH Python。平台验收边界见[运行说明](seywo/docs/PLUGIN.md)。首次启用项目时会在项目目录创建 `.seywo/`，该目录默认被 Git 忽略。

详细安装、项目绑定、Hook 信任、模型和存储边界见 [`seywo/docs/PLUGIN.md`](seywo/docs/PLUGIN.md)。

版本变更见[更新日志](CHANGELOG.md)。

## 仓库结构

- `.agents/plugins/marketplace.json`：Codex 插件市场清单
- `seywo/`：Seywo 插件本体、本地运行时、MCP、Hook、面板和测试
- `tools/seywo-ui/`：插件面板的开发预览和 UI 测试工具
- `scripts/`：插件打包、安装验收和生命周期验证脚本
- `docs/`：设计、契约和验收记录

仓库不再包含旧的独立桌面 App、Tauri 工程或 SessionGraph 兼容运行时。插件的发布包由 `scripts/package-seywo-plugin.py` 生成；项目运行数据、Chat 索引、模型凭据和本地验收产物不属于仓库发布内容。

## 开发和验证

```bash
python3 scripts/test-seywo.py
python3 -m compileall -q seywo/src
npm test --prefix tools/seywo-ui
npm run build --prefix tools/seywo-ui
```

Python 测试入口使用 `uv` 创建隔离环境，仅用于开发和 CI；插件运行本身仍不依赖 `uv`。传入测试参数时，路径相对 `seywo/`，例如 `python3 scripts/test-seywo.py tests/test_watcher.py`。
