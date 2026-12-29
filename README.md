<h1 align="center"><img src="docs/images/seywo-mark.svg" width="38" height="38" alt="" align="absmiddle"> Seywo</h1>

<p align="center"><strong>把 Codex 对话整理成任务历史和项目进度，换个会话也能接着做。</strong></p>

<p align="center">
  <a href="https://github.com/DeadLining/seywo/releases/latest"><img alt="最新版本" src="https://img.shields.io/github/v/release/DeadLining/seywo?label=version&amp;color=2854d9"></a>
  <a href="https://github.com/DeadLining/seywo/stargazers"><img alt="GitHub Stars" src="https://img.shields.io/github/stars/DeadLining/seywo?style=flat&amp;color=2854d9"></a>
  <a href="LICENSE.md"><img alt="许可 · Source Available" src="https://img.shields.io/badge/license-Source%20Available-08776d"></a>
</p>

<p align="center"><a href="README.en.md">English</a> · <strong>简体中文</strong>　｜　<a href="#快速安装">快速安装</a> · <a href="docs/getting-started.md">首次使用教程</a> · <a href="CHANGELOG.md">更新日志</a></p>

![18 秒演示，奖学金推荐助手示例。从任务历史找到手机端待办，查看五个会话的进展，再追溯为什么改用预筛选。](docs/images/demo-zh.svg)

## 快速安装

在 **Codex App** 的插件页添加插件市场，填入 `https://github.com/DeadLining/seywo.git`，从 `seywo-local` 安装 **Seywo**。也可以在终端执行以下两条命令。

```bash
codex plugin marketplace add https://github.com/DeadLining/seywo.git
codex plugin add seywo@seywo-local
```

1. 在项目里新开一个 Codex 会话，输入 **「打开当前项目的 Seywo 面板」**。按宿主提示审核 Seywo 的 Hook，让插件能记录后续对话。
2. 打开 **任务历史 → 切换对话**，选择一个已有几轮问答的会话，点 **开始整理**。如果弹出范围选择，想看到已有内容就选 **补齐历史并继续整理**。
3. 整理完成后，在 **任务历史** 看下一步。再整理同一项目的另一个会话，等 **项目进度** 更新，就能按目标查看两段对话的成果。

首次连接需要联网。整理默认关闭，开启后会使用模型额度。默认复用 Codex 登录，无需另填 API Key。

[逐步安装与首次使用](docs/getting-started.md) · [下载发布包](https://github.com/DeadLining/seywo/releases/latest) · [常见问题](#常见问题)

## 三个常用场景

| 你想做什么 | 可以直接问 Codex |
| --- | --- |
| 换个会话接着做 | 上次改推荐报告时，哪些已经完成，哪些还没测？ |
| 汇总分散的工作 | 结合这个项目的会话，按目标列出本周成果、卡点和下一步。 |
| 核对之前的决定 | 当时为什么改成先筛选奖项？找到原话，区分已确认的结论和推测。 |

Seywo 从当前项目已收录的记录中查找依据。要核实今天的状态，还需要查看最新文件或测试结果。

## 任务历史

![任务历史，回顾关键决定、当前工作和下一步待办](docs/images/task-history.svg)

回到一个会话，沿着对话主线看做过哪些尝试、最后改了什么、还有什么待办。打开 **产物** 可以找回已关联的交付文件。

**切换对话** 按最近活动排列。能确认来源的分支会收在原会话下，每个分支单独设置模型和整理开关。

## 项目进度

![项目进度，按目标汇总多个会话的进展和待解决的问题](docs/images/project-progress.svg)

**当前进展** 把同一目标的进展、问题和下一步放在一起。例如，团队已经决定先筛选奖项，但还没有验证能快多少。做周报时，可以把方案确定和实测结果分开写。

点 **查看历程**，按目标和日期回顾变化。展开 **查看演进过程** 或 **查看依据**，核对有记录的方案取舍和原始对话。

<details>
<summary>查看技术路线图，了解对话如何整理成任务历史和项目进度</summary>

![Seywo 技术路线图](docs/images/seywo-tech-overview.svg)

[插件运行说明](docs/seywo-plugin.md) · [MCP 接口](docs/seywo-mcp.md)

</details>

## 隐私与模型用量

| 操作 | 会发生什么 |
| --- | --- |
| 首次打开项目 | 在项目的 `.seywo/` 保存配置和索引。启用记录后，未整理的对话也可能保存在本机。 |
| 浏览、检索、切换会话 | 这些操作本身不调用整理模型。 |
| 开启整理、补齐历史 | 相关对话会发送给配置的模型，产生用量。点击会话里的模型名可调整模型和思考强度。 |
| 更新项目进度 | 后台会使用模型归纳已整理的历史和相关摘录，另计用量。 |
| 关闭整理 | 停止该会话后续自动整理，已有结果仍可查看。已发出的请求可能继续完成。 |

## Roadmap

| 方向 | 进度 |
| --- | --- |
| 会话独立整理、跨会话进度和决策追溯 | 已发布，见[更新日志](CHANGELOG.md) |
| Windows 和 Linux 桌面端首次安装验证、英文界面 | 候选方向，尚未排期 |

[告诉我们你最需要的改进](https://github.com/DeadLining/seywo/issues)

## 常见问题

**为什么有会话，任务历史却是空的？** 列表也会显示从未整理过的会话。先检查「整理已开启」和选择的历史范围，再等后台处理完成。[排查步骤](docs/getting-started.md#遇到问题)

**重新开启会补齐之前的对话吗？** 有待整理记录时可以选择补齐。选「仅整理今后的对话」会从确认时开始，以后也不会自动补回这次跳过的内容。

**支持哪些环境？** 面板需要支持插件和 MCP Apps 的 Codex 宿主。插件使用 Codex 已准备好的工作区 Python。真实桌面安装已在 macOS 上验证，[平台说明](seywo/docs/PLUGIN.md#runtime-prerequisites)列出了其他环境的验证范围。

## 反馈与开发

[提交问题或建议](https://github.com/DeadLining/seywo/issues)时请附上系统、Codex 和 Seywo 版本、复现步骤及脱敏截图。请勿上传原始对话、凭据或整个 `.seywo/`。

<details>
<summary>仓库结构与本地验证</summary>

市场清单位于 `.agents/plugins/marketplace.json`。插件和测试在 `seywo/`，面板开发工具在 `tools/seywo-ui/`，打包和验收脚本在 `scripts/`。开发测试使用 uv 和 Node.js。

```bash
python3 scripts/test-seywo.py
python3 -m compileall -q seywo/src
npm ci --prefix tools/seywo-ui
npm test --prefix tools/seywo-ui
npm run build --prefix tools/seywo-ui
```

</details>

## 使用许可

Seywo 采用[个人使用许可协议](LICENSE.md)（Source Available）。个人自行安装、独立使用免费，包括办公、接单和辅助开发商业产品。组织统一部署、再分发 Seywo 或将其封装为对外服务，须按协议事先取得单独书面授权。[咨询授权](https://github.com/DeadLining/seywo/issues)
