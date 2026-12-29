<h1 align="center"><img src="docs/images/seywo-mark.svg" width="38" height="38" alt="" align="absmiddle"> Seywo</h1>

<p align="center"><strong>Project memory for Codex. Pick up where you left off and track progress across chats.</strong></p>

<p align="center">
  <a href="https://github.com/DeadLining/seywo/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/DeadLining/seywo?label=version&amp;color=2854d9"></a>
  <a href="https://github.com/DeadLining/seywo/stargazers"><img alt="GitHub Stars" src="https://img.shields.io/github/stars/DeadLining/seywo?style=flat&amp;color=2854d9"></a>
  <a href="LICENSE.md"><img alt="License · Source Available" src="https://img.shields.io/badge/license-Source%20Available-08776d"></a>
</p>

<p align="center"><strong>English</strong> · <a href="README.md">简体中文</a>　｜　<a href="#quick-start">Quick start</a> · <a href="docs/getting-started.en.md">First-use guide</a> · <a href="CHANGELOG.md">Changelog (中文)</a></p>

![18-second demo with sample data. Find a pending mobile test, check progress across five chats and trace a decision to filter scholarship applications.](docs/images/demo-en.svg)

## Quick start

In the **Codex app**, add `https://github.com/DeadLining/seywo.git` as a plugin marketplace and install **Seywo** from `seywo-local`. You can also install it from a terminal.

```bash
codex plugin marketplace add https://github.com/DeadLining/seywo.git
codex plugin add seywo@seywo-local
```

1. Open a new chat in your project and ask Codex to **“Open the Seywo panel for this project.”** Review the Seywo hooks when prompted so the plugin can capture new turns.
2. The panel currently uses Chinese labels. Open **Task history (任务历史) → Switch chat (切换对话)**, pick a chat with a few completed turns and click **Start (开始整理)**. If prompted, choose **Include past turns (补齐历史并继续整理)** to process the backlog.
3. Once processing finishes, check **Task history** for the next step. Enable a second chat in the same project and open **Project progress (项目进度)** after the background summary updates.

The first connection requires internet access. Summarization is off by default and consumes model usage when enabled. Seywo reuses your Codex sign-in by default, so you don’t need a separate API key.

[Step-by-step guide](docs/getting-started.en.md) · [Download the latest release](https://github.com/DeadLining/seywo/releases/latest) · [FAQ](#faq)

## Three things to try

| When you want to… | Ask Codex |
| --- | --- |
| Resume in a new chat | What changed in the recommendation report last time? Which tests are still pending? |
| Prepare a weekly update | Group this week’s results, blockers and next steps by goal across this project’s chats. |
| Revisit a decision | Why did we decide to filter awards first? Quote the original discussion and flag any assumptions. |

Seywo searches the records it has indexed for this project. Check current files or test results before relying on an old conclusion.

## Task history

![Task history in the Chinese panel showing a decision, the current stage and a pending test](docs/images/task-history.svg)

Follow one chat from the first attempt to the latest change, then pick up the next task. Open **Artifacts (产物)** to find linked deliverables.

**Switch chat** sorts chats by recent activity. When Seywo can verify a fork’s origin, it groups the fork under its parent. Each branch has its own model and summarization settings.

## Project progress

![Project progress in the Chinese panel, grouping work from multiple chats by goal](docs/images/project-progress.svg)

**Current progress (当前进展)** groups results, open questions and next steps by goal. In the demo, the team agreed to filter awards before matching them. The team still needs to measure whether that change makes the report faster.

Open **View history (查看历程)** to browse changes by goal and date. Expand **查看演进过程** to follow related changes or **查看依据** to check available source records.

<details>
<summary>How chat records become task history and project progress</summary>

Seywo indexes local dialogue, summarizes selected chats and uses the published results to update the project view. Links to the original discussion let you check individual conclusions.

![Technical overview in Chinese, from captured dialogue through chat history to project progress](docs/images/seywo-tech-overview.svg)

[Plugin runtime](seywo/docs/PLUGIN.md) · [MCP reference](docs/seywo-mcp.md)

</details>

## Privacy and model usage

| Action | What happens |
| --- | --- |
| Open a project for the first time | Seywo creates settings and an index in the project’s `.seywo/` folder. Local capture may retain turns even when summarization is off. |
| Browse, search or switch chats | These actions do not call a summarization model. |
| Start summarization or process a backlog | Relevant dialogue goes to the configured model and counts toward usage. Click the model name to set the model and reasoning effort for that chat. |
| Update project progress | Background synthesis sends published history and relevant excerpts to a model. It incurs separate usage. |
| Stop summarization | Existing results stay visible. Requests already in flight may finish. |

## Roadmap

| Area | Status |
| --- | --- |
| Per-chat controls, cross-chat progress and decision history | Shipped. See the [release notes](https://github.com/DeadLining/seywo/releases). |
| Windows and Linux desktop installation checks, English panel labels | Candidates for feedback, with no release dates set. |

[Suggest a priority](https://github.com/DeadLining/seywo/issues)

## FAQ

**Why is a chat listed with no task history?** The picker also shows chats you haven’t processed. Check for **整理已开启** (enabled), confirm the history range and allow background processing to finish. [Troubleshooting](docs/getting-started.en.md#troubleshooting)

**Can I include messages from when summarization was off?** Yes, if pending records are available. Choosing **仅整理今后的对话** starts at confirmation and permanently skips automatic backfill for those earlier turns.

**Which environments work?** The panel requires a Codex host with plugins and MCP Apps support. Seywo uses the workspace Python runtime prepared by Codex. Desktop installation has been verified on macOS. See [runtime prerequisites](seywo/docs/PLUGIN.md#runtime-prerequisites) for platform coverage.

## Feedback and development

[Open an issue](https://github.com/DeadLining/seywo/issues) with your OS, Codex and Seywo versions, reproduction steps and redacted screenshots. Keep private conversations, credentials and the `.seywo/` folder out of public reports.

<details>
<summary>Repository layout and local checks</summary>

The marketplace manifest lives in `.agents/plugins/marketplace.json`. See `seywo/` for the plugin and tests, `tools/seywo-ui/` for panel tooling, and `scripts/` for packaging and verification. Development checks use uv and Node.js.

```bash
python3 scripts/test-seywo.py
python3 -m compileall -q seywo/src
npm ci --prefix tools/seywo-ui
npm test --prefix tools/seywo-ui
npm run build --prefix tools/seywo-ui
```

</details>

## License

Seywo is **source available** under its [Personal Use License (Chinese)](LICENSE.md). Individuals may install it for their own use free of charge, including employment, freelance work and building commercial products. Centralized organizational deployment, redistribution of Seywo and offering its functionality as a service require separate prior written permission under the license. [Licensing inquiries](https://github.com/DeadLining/seywo/issues)
