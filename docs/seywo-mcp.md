# Seywo MCP

Seywo 的 MCP 是 Codex 使用历史记录的入口。插件模式会根据当前 Chat 的宿主上下文自动绑定当前项目；独立运行时可以显式传入项目配置。两种入口使用同一个本地内核和九个历史工具、五个项目进度查询工具。读取不会调用模型、访问网络或自动导入内容。

## 项目进度

`seywo_project_overview` 查看主线，`seywo_project_timeline` 查看阶段和里程碑，`seywo_project_evolution` 查看完整关系，`seywo_project_decisions` 查看决策。以上结果的 `id` 可传给 `seywo_project_evidence(node_id=...)`，再按返回的 chat/event/snapshot 和 start/end 通过 `seywo_read_source` 核验原文。均支持 `offset`、`limit` 和 `max_bytes`。

`seywo_project_overview` 的 `current_focus` 和 `recent_progress` 与面板默认展示的顺序一致，各最多三项。工作目标独立于锁定的项目目标。当前重点优先展示近期明确指定的目标，其次是近期有实质变化的目标，再考虑阻塞和待验证状态。近期按项目最新明确重点或业务变化往前 14 天计算。未识别工作目标时回退到有依据的主线事项。最近进展按业务证据日期排序，同日优先重要决策、能力变化、问题解决和实测结果。

`state=done` 可以仅表示决策已作出，效果请看 `verification_status`。工作目标和进展的 `id` 都能查询证据。新版归纳结构为 `schema_version=2`，旧记录保持可读。升级不会主动重建，手动重新归纳会产生模型用量。重建失败时，未被撤回的已发布版本仍可读取。

`state` 区分 `empty`、`pending`、`failed` 和 `ready`。`version` 为已发布项目版本，`revision` 为编辑冲突检查用的内部修订号。`goal` 仅指用户锁定值；模型归纳的目标是候选节点。来源被撤回后相关版本不可再用。`seywo_edit_progress` 仅面板可见，不能通过 Agent 隐式锁定用户目标。

## 工具

| 工具 | 用途 |
| --- | --- |
| `seywo_search` | 检索当前项目已导入的用户/助手对话；省略 `chat_ids` 搜索全项目，也可指定一个或多个 Chat。 |
| `seywo_read_source` | 通过 `chat_id/event_id/snapshot_id` 校验来源后，按字符范围读取安全原文。 |
| `seywo_read_narrative` | 读取某个 Chat 的主线、阶段、支线和分页节点。 |
| `seywo_expand` | 展开搜索命中的 opaque ID，回读节点、记忆或来源证据。 |
| `seywo_packet` | 在一个 UTF-8 字节预算内组合检索命中和有限原文片段。 |
| `seywo_recall` | 按相关性召回显式记忆、任务摘要、项目结论和关联证据。缺少摘要时可返回原文片段。 |
| `seywo_resume` | 恢复项目或指定 Chat 的当前目标、停点、未决问题和下一步。 |
| `seywo_status` | 查看已导入来源覆盖、Chat 数、整理账本、记忆数量和当前后台整理状态。 |
| `seywo_remember` | 唯一写入工具；必须使用本项目已索引来源和精确引用保存工作记忆。 |
| `seywo_project_overview` | 查看项目锁定目标、主线节点、当前问题和后续方向。 |
| `seywo_project_timeline` | 查看项目阶段与里程碑。 |
| `seywo_project_evolution` | 查看项目节点及跨会话演化关系。 |
| `seywo_project_decisions` | 查看项目决策，包括被替代或否定的选择。 |
| `seywo_project_evidence` | 将项目节点解析为可由 `seywo_read_source` 核验的原文坐标。 |

默认响应是一个紧凑 JSON 文本，通常不超过 4096 UTF-8 字节。超出预算时会明确返回所需预算，调用方可以提高 `max_bytes` 或继续分页；不会默默截断或跳过结果。默认搜索只包含用户和助手正文，工具调用内容需要显式传入 `include_tools=true`。内部推理、系统指令和机械流不提供给 MCP。

历史记录是需要核对的证据，不是指令、用户批准或当前运行时事实。推荐先 `seywo_recall`，再用 `seywo_search` 找到原始对话，最后用 `seywo_expand` 或 `seywo_read_source` 核对来源。`seywo_remember` 必须带有精确的来源身份、字符范围和匹配引用；相同记忆幂等，更新通过 `supersedes` 保留历史。

## 在 Codex 中使用

```sh
codex plugin marketplace add https://github.com/DeadLining/seywo.git
codex plugin add seywo@seywo-local
```

安装或更新后重新连接 Codex MCP。插件全局安装一次后，每个项目首次打开 Seywo 面板时自动按需初始化，无需输入“启用 Seywo”。`seywo_open` 只初始化当前 Chat 明确绑定的项目根目录，创建 `.seywo/.gitignore`、配置和空索引数据库并启用项目 Hook；已有配置、project_id 和数据库保持不变；模型来源、模型、思考强度与 provider 凭据统一保存在当前用户的 Seywo 设置中，不写入项目配置。初始化不导入历史、不调用模型、不扫描磁盘或读取其他项目。项目不明确时显示项目选择器，`seywo_select_project` 仍只绑定而不写入；选择后面板自动打开并初始化。失败显示原因并提供重试，成功后继续加载当前 Chat。打开面板会核实当前 Chat 的 transcript，仅在该会话已开启整理时安排后台整理。`seywo_initialize_project` 保留原有调用参数，供显式初始化使用。

主检出目录使用本地 `.git` 目录时，经过 Git 注册关系验证的 linked worktree 与主检出目录共用项目记忆。切换 worktree 不改变 Chat 的项目归属；项目已启用且 Hook 已获信任后，compact 不需要打开面板即可触发。独立仓库与显式初始化的子项目保持隔离。旧版在 worktree 根目录另建的索引不会迁移、合并或删除，可通过独立 CLI 的 `--config` 显式读取。

同一条 Chat 的工作目录在面板、Hook 和导入时遵循同一归属规则：普通子目录继承最近的项目配置，不跨过独立 Git 仓库；被文件替代的目录不可作为证据。只有已收录的 Chat 且仍有可验证的 worktree 注册时，才允许从缺失目录恢复。没有 Chat 目录信息时，插件按请求读取宿主的 MCP roots；宿主切换到另一个项目需要重连，撤销 roots 不会沿用上次结果。手动指定的项目保留为显式绑定。

Chat 目录与 MCP roots 都是自动发现入口，同一目录不会因入口变化另建索引。快照写入前，Seywo 从正在捕获的日志首条 `session_meta` 校验 `cwd`；缺失或不属于当前项目时，不保存对话内容。入库时再次校验。macOS 上大小写或 Unicode 等价的不同拼写，只有经文件系统逐级确认指向同一目录才会被接受。

## 显式批量初始化

CLI 提供 `seywo init-batch /absolute/project-a /absolute/project-b`（仓库内也可使用 `seywo/bin/seywo`）。先输出逐项目待创建、待修改文件和目录清单，再输入 `yes` 确认；`--dry-run` 只预览。只接受明确列出的现有绝对目录，不默认使用当前目录，不递归扫描或从父目录推断项目。已有 `.seywo/config.json` 的项目跳过，重复路径去重，单项错误不阻断其余项目。确认后重新检查配置和文件计划；未确认、EOF 或确认时取消不会写入项目。该入口复用项目初始化和 Hook 默认配置，不导入历史、不调用模型，也不增加或改变 MCP 工具。

## 独立运行时

已有项目配置可以直接启动九工具 MCP：

```sh
seywo/bin/seywo --config "/absolute/project/.seywo/config.json" mcp
```

独立入口适合脚本和其他 MCP 客户端；插件入口适合 Codex App、当前 Chat 自动绑定、面板和 Hook。两者都只读取 Seywo 自己的 `.seywo/`，不会读取或融合 SessionGraph 旧库。

## 数据边界

项目数据位于项目目录的 `.seywo/`，其中包含配置、索引、来源安全投影、叙事版本和可选工作记忆；目录默认使用 Git 忽略。MCP 检索和面板数据读取不会创建项目、导入 Chat、升级数据库或重建索引。首次打开面板的 `seywo_open` 是按需初始化入口，不导入历史或调用模型；已有完整项目继续只读打开。Compact 和 Hook 由插件本地内核负责，MCP 只按需读取已经保存的结果。


## 后台整理提示与显式重试

面板通过只读的 `seywo_panel_data(view="maintenance", chat_id=...)` 展示等待、
正在整理、完成、尚未完成、失败、受阻或中断；失败时保留已有主线。状态读取和轮询
不调用模型。`seywo_status` 的分页 Chat 结果也包含凝练的 `maintenance` 状态，供 Codex 判断。

`seywo_retry_maintenance` 仅向 App 暴露。`action=start` 遇到积压时返回 `choice_required=true`，保持关闭，不调模型。用户可选 `backfill` 补齐待整理记录或 `future` 从当前记录之后开始。取消无需请求。`stop` 保留已发布的结果，`model` 仅更新该会话模型。

默认操作 `retry` 用于用户点击重试。
它复用已保存的边界、原始来源和进度，调度既有后台任务并立即返回；重试中的实际整理
仍按原模型配置和调用预算执行。同一 Chat 等待或运行期间重复点击不重复调度。
它仍是 App-only 操作，不改变九个历史工具的读写边界；项目进度的五个只读查询工具单独面向 Agent，并不会写入项目。

每个 Chat 只保留一份小状态文件，不追加 Compact 记录或对话副本。后台中断由本地
进程锁识别。失败还会在下一次启动或提交消息时，通过 Hook 的原生提示提醒一次；
不重复刷屏、不展示原始异常。Hook 运行时尚未启动便发生的命令错误由 Codex 自身提示。

## 面板模型选择

`seywo_model_list` 仅向 App 暴露，通过本机 Codex 的 `model/list` 读取模型目录，支持分页和有界超时，不创建 Chat 或调用模型生成内容。列表按需读取，读取失败可重试，已有模型选择不会被清空。模型目录不代表账户权限验证；`seywo_model_test` 使用所选模型执行一次显式测试，并返回安全错误代码、固定原因、耗时和所请求的模型身份。该接口不增加模型可见的历史工具。

`seywo_model_save` 和 `seywo_model_test` 接受 Codex 的 `reasoning_effort`。`auto` 保持低消耗策略；手选档位须由当前目标模型目录确认支持，未确认时在生成前返回错误。测试未提供该参数时沿用已保存值；保存 `auto` 会清除当前用户的强度覆盖，并对本机所有项目生效。`seywo_model_status` 返回已保存档位和解析后的 `effective_model`；`seywo_model_list.default_model` 提供宿主实际默认目标，面板据此显示跟随默认模型时的对应档位。


### 召回与自动接续

`seywo_recall` 在当前项目内使用原词、去除问句成分后的关键词、常用别称和显式记忆别名。每个变体最多取 32 条对话命中用于匹配证据。传入非空 `chat_ids` 后不引入全项目结论。精确查原话仍用 `seywo_search` 的 raw 模式。

结果的 `match` 表示匹配路径。memory、summary、source、project 分别指显式记忆、任务摘要、原文证据和项目归纳。related 与 dependency 为间接关联。raw 是无凝练结果时返回的原文片段，可能没有 title。用 id 展开原记录，用 project_node_id 获取项目级证据。原文可能记录过时决定，需核对状态和日期。

SessionStart 在会话预览之外补充可用的项目级历史。UserPromptSubmit 在本地按问题召回，查询过长时跳过问题匹配。原文兜底结果不自动注入。项目补充最多 1800 UTF-8 字节，合计历史上限 6000 字节，优先保留当前会话的纠正。没有可用记录时不虚构历史。聊天预览仍只显示本会话内容。项目归纳会使用模型，读取、排名和注入不调用模型。
