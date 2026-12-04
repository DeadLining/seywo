/** Project work, period reports, and read-only continuation previews. */
const sections = [['working', '正在做'], ['done', '已完成']];
const memoryGroups = [['decisions', '已确认的决定'], ['excluded', '已排除的方案'], ['files', '涉及的文件']];
const scopeLabels = {session: '本次对话', recent: '近期项目进展', all: '全部项目成果'};
const rangeLabels = {today: '今天', week: '近 7 天', all: '全部'};

function timestamp(row) {
    return Number.isFinite(row.time) && Number.isFinite(new Date(row.time * 1000).getTime()) ? row.time : -Infinity;
}
function newest(rows) {
    return [...rows].sort((a, b) => timestamp(b) - timestamp(a));
}
function rowDate(row) {
    if (!Number.isFinite(timestamp(row))) return '时间未记录';
    const date = new Date(row.time * 1000);
    return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(n => String(n).padStart(2, '0')).join('-');
}
function readable(row) {
    return Boolean(row.object_id && row.chat_id && row.evidence_count !== 0 && row.evidence?.length !== 0);
}
function rowBasis(row) {
    return readable(row) ? [row.basis, `来源对话 ${row.chat_id}`, row.object_id].filter(Boolean).join(' · ') : '暂无可读依据';
}
function visibleRows(data, range, now) {
    const end = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (range === 'week' ? 6 : 0));
    return (data.rows || []).filter(row => range === 'all' || (row.time != null && row.time * 1000 >= start && row.time * 1000 < end));
}

export function reportText(data, project, scope, range, now = new Date(), tone = 'report') {
    const rows = newest(visibleRows(data, range, now));
    const lines = [`【${project}】`, `${scope} · ${rangeLabels[range]}`];
    if (data.goals?.length) lines.push('', `项目目标：${data.goals.join('；')}`);
    else if (data.current_direction) lines.push('', `当前方向：${data.current_direction}`);
    for (const [key, label] of sections) {
        const matches = rows.filter(row => row.group === key);
        lines.push('', `${key === 'done' ? '完成的工作' : label}（${matches.length}）`);
        for (const row of matches) {
            const result = row.result && row.result !== row.title ? `：${row.result}` : '';
            const source = tone === 'handoff' ? `（${rowBasis(row)}）` : '';
            lines.push(`- [${rowDate(row)}] ${row.title}${result}${source}`);
        }
    }
    if (!rows.length) lines.push('', '暂无可导出的工作记录。');
    return lines.join('\n');
}

function sessionReport(mainline, project, chatName, handoff) {
    const lines = [`【${project} · ${chatName}】`];
    if (mainline.goals?.length) lines.push(`目标：${mainline.goals.map(i => i.title).join('；')}`);
    lines.push('');
    for (const [index, phase] of mainline.phases.entries()) {
        const detail = mainline.phase_details?.[phase.id] || {};
        const result = detail.summary && detail.summary !== phase.title ? `：${detail.summary}` : '';
        lines.push(`${index + 1}. [${rowDate(detail)}] ${phase.title}${result}`);
        if (handoff) {
            const evidence = (detail.evidence || []).map(ref => ({chat_id: mainline.chat_id, ...ref}))
                .filter(ref => ref.chat_id === mainline.chat_id && readable(ref));
            lines.push(`   依据：${evidence.map(ref => [ref.title, rowBasis(ref)].filter(Boolean).join(' · ')).join('；') || '暂无可读依据'}`);
            if (detail.rule?.title) lines.push(`   约定：${detail.rule.title}`);
        }
    }
    if (!mainline.phases.length) lines.push('暂无已整理的阶段。');
    const pending = (mainline.queue || []).filter(item => !item.resolved);
    if (pending.length) lines.push('', '待办 / 下一步：', ...pending.map((item, i) => `${i === 0 ? '→' : '-'} ${item.title}`));
    return lines.join('\n');
}

export function workControls({root, el, button, call, showNode, state, edit, reload}) {
    const doc = root.ownerDocument;
    const dialog = el('dialog', undefined, 'report-dialog');
    dialog.setAttribute('closedby', 'any');
    dialog.setAttribute('aria-label', '导出与上下文预览');
    root.append(dialog);
    let generation = 0;
    function dismiss() { generation++; if (dialog.open) dialog.close(); }
    function launch(title, reader = false) {
        dismiss();
        const head = el('div', undefined, 'dlg-head');
        const close = button('✕', dismiss); close.setAttribute('aria-label', '关闭');
        head.append(el('span', title), close);
        dialog.setAttribute('aria-label', title);
        dialog.classList.toggle('context-reader', reader);
        dialog.replaceChildren(head); dialog.showModal(); return generation;
    }
    function textArea(text) {
        const area = el('textarea'); area.readOnly = true; area.value = text;
        area.setAttribute('aria-label', '正文'); return area;
    }
    function footer(area) {
        const box = el('div', undefined, 'dlg-foot');
        const copy = button('复制', async () => {
            try { await doc.defaultView.navigator.clipboard.writeText(area.value); copy.textContent = '已复制'; }
            catch { area.focus(); area.select(); copy.textContent = '请手动复制选中的正文'; }
        }, 'btn-solid');
        box.append(button('关闭', dismiss, 'btn-ghost'), copy); return box;
    }
    function select(label, entries, value) {
        const node = el('select'); node.setAttribute('aria-label', label);
        for (const [id, name] of entries) { const option = el('option', name); option.value = id; node.append(option); }
        node.value = value; return node;
    }
    function projectName() { return root.querySelector('[data-project]')?.textContent || 'Seywo'; }
    function openReport(chatTab) {
        launch('导出汇报');
        const chat = state.chat;
        const scope = select('范围', [['session', '本次对话'], ['recent', '近期项目进展'], ['all', '全部项目成果']], chatTab && chat ? 'session' : 'recent');
        const tone = select('口径', [['report', '简洁汇报版'], ['handoff', '交接版（含约定与依据）']], 'report');
        const filters = el('div', undefined, 'dlg-row'); filters.append(scope, tone);
        const body = el('div', undefined, 'dlg-body');
        const area = textArea(''); area.rows = 10; area.setAttribute('aria-label', '汇报内容');
        const buttons = footer(area), copy = buttons.lastChild;
        body.append(filters, area); dialog.append(body, buttons);
        scope.options[0].disabled = !chat;
        const chatName = state.chats?.find(c => c.chat_id === chat)?.title || chat;
        let data;
        function display() {
            if (!data) return;
            area.value = scope.value === 'session'
                ? sessionReport(data, projectName(), chatName, tone.value === 'handoff')
                : reportText(data, projectName(), scopeLabels[scope.value], scope.value === 'recent' ? 'week' : 'all', new Date(), tone.value);
            copy.disabled = false; copy.textContent = '复制';
        }
        async function load() {
            const token = ++generation;
            data = null; area.value = '正在读取工作记录…'; copy.disabled = true;
            const session = scope.value === 'session';
            try {
                const value = session ? await call({view:'mainline', chat_id:chat})
                    : await call({view:scope.value === 'recent' ? 'work_history' : 'work'});
                if (generation !== token || !dialog.open) return;
                if (session ? value.chat_id !== chat || !Array.isArray(value.phases) : !Array.isArray(value.rows)) throw Error('export_unavailable');
                data = value; display();
            } catch { if (generation === token) area.value = '暂时无法读取工作记录，请重新打开导出。'; }
        }
        tone.onchange = display;
        scope.onchange = load; void load();
    }
    function workRow(row) {
        const doing = row.group === 'working';
        const item = el('details', undefined, `work-row${doing ? ' is-doing' : ''}`);
        const summary = el('summary');
        const dot = el('span', doing ? '' : '✓', doing ? 'dot-doing' : 'dot-done');
        dot.setAttribute('aria-hidden', 'true');
        const body = el('div', undefined, 'step-body'), top = el('div', undefined, 'step-top');
        top.append(el('span', row.title, 'step-title'), el('span', rowDate(row), 'time-stamp'));
        body.append(top);
        if (row.result && row.result !== row.title) body.append(el('div', row.result, 'step-sub'));
        const chev = el('span', '›', 'chev'); chev.setAttribute('aria-hidden','true');
        summary.append(dot, body, chev);
        const evidence = el('div', undefined, 'evidence-line');
        if (row.basis) evidence.append(el('span', row.basis));
        if (readable(row)) {
            evidence.append(el('span', `来源对话 ${row.chat_id}`),
                button('查看依据', () => showNode(row.object_id, row.chat_id), 'work-item ev-chip'));
        } else evidence.append(el('span', '暂无可读依据', 'muted'));
        item.append(summary, evidence); return item;
    }
    function workPage(data) {
        const page = el('section', undefined, 'work-page');
        const goal = el('section', undefined, 'work-goal');
        goal.append(el('span', data.current_direction && !data.goals?.length ? '当前方向 · 来自对话目标' : '项目目标', 'micro-label'),
            el('div', data.goals?.join('；') || data.current_direction || '尚无已确认的项目目标', 'goal-text'));
        const switcher = el('div', undefined, 'work-switch');
        switcher.setAttribute('role', 'group');
        switcher.setAttribute('aria-label', '工作记录排列方式');
        const byStatus = button('按状态', () => switchView(false));
        const byDate = button('按日期', () => switchView(true));
        switcher.append(byStatus, byDate);
        const status = el('div', undefined, 'work-status');
        const body = el('div', undefined, 'work-history');
        page.append(goal, switcher, status, body);
        for (const [key, label] of sections) {
            const rows = newest(data.rows.filter(row => row.group === key));
            const group = el('section'), head = el('div', undefined, 'sec-head'), list = el('div', undefined, 'work-list');
            head.append(el('h2', label, 'sec-title'), el('span', String(rows.length), 'sec-meta'));
            const count = key === 'done' ? 3 : rows.length;
            for (const row of rows.slice(0, count)) list.append(workRow(row));
            if (rows.length > count) {
                const more = el('details', undefined, 'more-work'), older = el('div', undefined, 'work-list');
                more.append(el('summary', `其余 ${rows.length - count} 项更早成果 ▾`), older);
                for (const row of rows.slice(count)) older.append(workRow(row));
                list.append(more);
            }
            if (!rows.length) list.append(el('p', '暂无工作记录。', 'muted'));
            group.append(head, list); status.append(group);
        }
        let loaded = false;
        function switchView(dated) {
            byStatus.setAttribute('aria-pressed', String(!dated));
            byDate.setAttribute('aria-pressed', String(dated));
            status.hidden = dated;
            body.hidden = !dated;
            if (dated) loadHistory();
        }
        async function loadHistory() {
            if (loaded) return;
            loaded = true;
            body.replaceChildren(el('p', '正在读取…', 'muted'));
            try {
                const value = await call({view:'work_history'});
                if (!Array.isArray(value.rows)) throw Error('history_unavailable');
                body.replaceChildren();
                let day, list;
                for (const row of newest(value.rows)) {
                    const date = rowDate(row);
                    if (date !== day) {
                        day = date; list = el('div', undefined, 'work-list');
                        body.append(el('h3', day, 'sec-title'), list);
                    }
                    list.append(workRow(row));
                }
                if (!body.children.length) body.append(el('p', '暂无历史记录。', 'muted'));
            } catch {
                loaded = false;
                body.replaceChildren(el('p', '暂时无法读取历史记录。', 'muted'), button('重试', loadHistory, 'btn-ghost'));
            }
        }
        switchView(false);
        return page;
    }
    function memoryDrawer() {
        const chat = state.chat;
        const drawer = el('details', undefined, 'continuation');
        const body = el('div', undefined, 'memory-body');
        drawer.append(el('summary', '继续工作时的约定'), body);
        let loaded = false;
        drawer.ontoggle = async () => {
            if (!drawer.open || loaded) return;
            loaded = true;
            body.replaceChildren(el('p', '正在读取…'));
            try {
                const memory = await call({view:'continuation', chat_id:chat});
                if (!drawer.isConnected || state.chat !== chat) return;
                if (typeof memory.preview !== 'string') throw Error('preview_unavailable');
                body.replaceChildren();
                for (const [key, label] of memoryGroups) {
                    if (!memory[key]?.length) continue;
                    const group = el('section');
                    const list = el('ul');
                    group.append(el('h3', label), list);
                    body.append(group);
                    for (const text of memory[key]) {
                        const row = el('li', text);
                        const entry = memory.editable?.find(item => item.group === key && item.text === text);
                        if (edit && entry) row.append(button('纠正', () => editor(entry)));
                        list.append(row);
                    }
                }
                if (!body.children.length) body.append(el('p', '暂无已记录的决定、方案或文件。', 'muted'));
                const actions = el('div', undefined, 'memory-actions');
                body.append(actions);
                if (edit && memory.version) actions.append(button('补充记录', () => editor(null)));
                actions.append(button('预览上下文', () => {
                    launch('续跑上下文预览', true);
                    const area = textArea(memory.preview);
                    area.placeholder = '暂无续跑上下文';
                    const content = el('div', undefined, 'dlg-body');
                    content.append(area);
                    dialog.append(content, footer(area));
                }));
                function editor(entry) {
                    const token = launch(entry ? '纠正记录' : '补充记录');
                    const category = el('div', undefined, 'record-category');
                    category.append(el('span', '类别', 'micro-label'));
                    const group = entry ? null : select('类别', memoryGroups, 'decisions');
                    category.append(group || el('span', memoryGroups.find(([key]) => key === entry.group)[1], 'record-kind'));
                    const input = textArea(entry?.text || '');
                    input.readOnly = false; input.maxLength = 512;
                    const feedback = el('p'); feedback.setAttribute('role', 'status');
                    const controls = el('div', undefined, 'dlg-foot');
                    async function save(remove) {
                        const text = input.value.trim();
                        if (!remove && !text) { feedback.textContent = '请输入记录内容。'; return; }
                        for (const b of controls.children) b.disabled = true;
                        try {
                            await edit({chat_id:chat, base_version:memory.version, override_revision:memory.override_revision,
                                group:entry?.group ?? group.value, item_id:entry?.id || '', text, remove});
                        } catch {
                            feedback.textContent = '保存失败，请刷新并核对当前版本后再试。';
                            for (const b of controls.children) b.disabled = false;
                            return;
                        }
                        if (token === generation && state.chat === chat && state.tab === 'chat') {
                            dismiss(); await reload();
                        }
                    }
                    controls.append(button('取消', dismiss, 'btn-ghost'));
                    if (entry?.removable) controls.append(button('删除此条', () => save(true), 'btn-ghost'));
                    controls.append(button('保存', () => save(false), 'btn-solid'));
                    const content = el('div', undefined, 'dlg-body');
                    content.append(category, input, feedback); dialog.append(content, controls);
                    input.focus();
                }
            } catch {
                loaded = false; body.replaceChildren(el('p', '暂时无法读取，请收起后重试。'));
            }
        };
        return drawer;
    }
    return {openReport, workPage, memoryDrawer, dismiss};
}
