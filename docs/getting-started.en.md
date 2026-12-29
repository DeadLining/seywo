# Your first project in Seywo

[简体中文](getting-started.md) · **English** · [Back to the README](../README.en.md)

Pick a project with a few completed turns that you’re comfortable sending to your configured model. You’ll find the next task in one chat, then check a previous decision from a new chat. The panel currently uses Chinese labels, so this guide includes the exact text to look for.

## 1. Install the plugin

Use a signed-in Codex client that supports plugins and MCP Apps. Seywo uses Codex’s workspace Python runtime. The first connection needs access to PyPI for dependencies.

Choose one of the following installation methods.

### From the Codex app

1. Open **Plugins → Add → Add marketplace** and paste the repository URL.

   ```text
   https://github.com/DeadLining/seywo.git
   ```

2. If the app asks for sparse paths, enter a single period (`.`) for the repository root.
3. Open the **Seywo** marketplace (`seywo-local`), find **Seywo**, click **Install** and check that it’s enabled. Adding a marketplace alone does not install the plugin.

### From a terminal

```bash
codex plugin marketplace add https://github.com/DeadLining/seywo.git
codex plugin add seywo@seywo-local
codex plugin list
```

Look for `seywo@seywo-local` with the status `installed, enabled`. Return to a Codex client with panel support.

<details>
<summary>Already downloaded the ZIP?</summary>

Extract the `seywo-plugin-VERSION.zip` asset from the [latest release](https://github.com/DeadLining/seywo/releases/latest). In a terminal, change to the extracted directory containing both `.agents/` and `seywo/`, and run the following commands. Keep this directory available as your local marketplace.

```bash
codex plugin marketplace add .
codex plugin add seywo@seywo-local
```

</details>

## 2. Open the panel

Start a new chat in your project and send this prompt.

> Open the Seywo panel for this project.

If Codex asks you to review hooks, check their source and commands before trusting them. Hooks let Seywo capture dialogue locally when events such as new messages and session endings occur. Seywo does not grant itself trust.

Look for **任务历史** (task history), **项目进度** (project progress) and **产物** (artifacts). Check the project name at the top. If the project wasn’t detected, expand **手动选择项目**, enter the project folder’s absolute path and click **打开项目**.

The first open creates the project’s `.seywo/` folder. An empty task history is normal at this point. Each chat starts with AI summarization off.

## 3. Get your first result

1. Under **任务历史**, click **切换对话** (switch chat) at the top right. Select a chat with a clear decision or next step. Recent chats come first. **更多对话** loads more.
2. To adjust usage, click the model name below the chat title. Choose a model and a supported reasoning effort, then click **保存到此会话**. This setting applies only to Seywo’s processing of that chat.
3. Click **开始整理** (start summarizing). If there’s a backlog, choose a range below. Otherwise, processing starts directly.

| Option | Effect |
| --- | --- |
| 补齐历史并继续整理 | Process available pending records and continue with new turns. A large backlog may use more model credits. |
| 仅整理今后的对话 | Start from confirmation. Skipped turns won’t be backfilled automatically later. |
| 取消 | Cancel and leave summarization off. |

![Example panel with sample data. The left side shows the history range dialog and the right side shows a next step and the stages of a task.](images/first-run.svg)

**整理已开启** means processing is enabled. Wait for it to finish and use the refresh icon at the top right. Look under **对话主线** for the stages of the work. When the chat contains a clear follow-up, look for **下一步**. The example above calls for testing the award details dialog on mobile.

**Starting with an empty chat?** After enabling summarization, send the following example in the selected Codex chat. Wait for the reply and check the panel again. Capture and processing may take time.

> We decided to filter awards by eligibility before matching student profiles. Next, we’ll compare runtimes using the same profiles. List the decision and the remaining test separately.

## 4. Continue in another chat

Open a new chat in the same project and ask Codex to check the decision.

> Use Seywo to find our last discussion about matching awards. Quote the evidence, tell me what we still need to verify and flag any missing information.

To see the project view, enable summarization for the second chat as well. Once the project summary updates, open **项目进度 → 当前进展** for goals and blockers. Use **查看历程 → 查看演进过程** to trace related changes, then **查看依据** to check the supporting records. These controls appear when relevant history is available.

## 5. Pause processing

In **任务历史**, select the chat and click **关闭整理**. Earlier results remain visible. Requests in flight may finish. Local capture may continue while project recording is enabled. Both chat summaries and background project summaries send relevant content to a model and count separately toward usage. Browsing and local retrieval do not call a model.

## Troubleshooting

| Symptom | What to try |
| --- | --- |
| An old chat can’t open the panel | Check that the plugin is enabled, reconnect Seywo’s MCP server or restart Codex, then open a new chat in the project. |
| Missing runtime or dependency error | For a missing runtime, have Codex prepare its workspace Python. For dependency errors, check PyPI access and reconnect. See [runtime requirements](../seywo/docs/PLUGIN.md#runtime-prerequisites). |
| A chat is missing | Check the project folder, expand forks or click **更多对话**. If the host chat catalog is unavailable, you may see only indexed chats. |
| Summarization is on but no results appear | Check the selected range, hook trust and model access. If you chose future turns only, finish a new exchange. Retry if the panel reports a failure. |
| Task history is visible but project progress is empty | Project summaries run separately. Refresh after the task history updates. A project goal can remain blank until there’s enough evidence. |

[Runtime guide](../seywo/docs/PLUGIN.md) · [Report a problem](https://github.com/DeadLining/seywo/issues) · [License](../LICENSE.md)
