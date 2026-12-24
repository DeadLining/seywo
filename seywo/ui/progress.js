import {isCurrent, phaseResolver} from './progress-layout.js';
import {drawProgressCanvas} from './progress-canvas.js';

const kinds = {goal:'目标',phase:'阶段',milestone:'里程碑',change:'优化',evaluation:'评测',decision:'决策',issue:'问题',direction:'下一步',artifact:'交付物'};
const states = {active:'进行中',pending:'待验证',done:'已完成',rejected:'未采用',superseded:'已替代'};
const relations = {belongs:'属于',advances:'推进',improves:'优化',verifies:'验证',finds:'发现',solves:'解决',replaces:'替代',refutes:'否定',branches:'分支自',documents:'说明'};

export function progressPage(data, legacy, {el, button, showNode, showFile, actions, reload}) {
    const p = data.progress, page = el('section', undefined, 'progress-page');
    const tools = el('div', undefined, 'pg-tools');
    const byId = new Map(p.nodes.map(n => [n.id, n]));
    const current = isCurrent;
    const goals = p.nodes.filter(n => n.kind === 'goal' && current(n));
    const explicit = data.goals || [];
    const title = p.goal || (explicit.length === 1 ? explicit[0] : goals[0]?.title);
    const phaseOf = phaseResolver(p.nodes);
    const phases = p.nodes.filter(n => current(n) && n.kind === 'phase' && n.lane === 'main');
    const groups = new Map([...phases.map(n => [n.id, []]), [null, []]]);
    const archived = [];
    for (const n of p.nodes) {
        if (!current(n)) archived.push(n);
        else if (!groups.has(n.id) && n.kind !== 'goal') groups.get(phaseOf(n)).push(n);
    }
    const status = el('div', undefined, 'pg-note');
    const editor = el('div', undefined, 'pg-editor');
    function tool(icon, name, fn) {
        const b = button('', fn, 'pg-tool');
        b.setAttribute('aria-label', name); b.title = name;
        b.append(actions.icon?.(icon) || name);
        return b;
    }
    async function save(action, goal='') {
        if (!page.isConnected || page.getAttribute('aria-busy') === 'true') return;
        page.setAttribute('aria-busy', 'true');
        try {
            await actions.editProgress({revision:p.revision, action, goal});
            if (page.isConnected) await reload();
        } catch { status.textContent = '未能保存，请刷新后重试。'; }
        finally { page.removeAttribute('aria-busy'); }
    }
    function edit() {
        const input = el('textarea'); input.maxLength = 240; input.value = title || '';
        input.setAttribute('aria-label', '项目目标');
        const confirm = button('确认并锁定', () => input.value.trim() && save('lock', input.value.trim()), 'ev-chip');
        editor.replaceChildren(input, confirm);
        if (p.goal) editor.append(button('解除锁定', () => save('unlock'), 'btn-ghost'));
        editor.append(button('取消', () => editor.replaceChildren(), 'btn-ghost'));
        input.focus();
    }
    const label = p.goal ? '项目目标 · 已锁定' : explicit.length === 1 ? '项目目标' : '项目目标 · 待确认';
    tools.append(el('span', label, 'micro-label'));
    if (actions.editProgress) tools.append(tool('Pencil', '编辑项目目标', edit));
    tools.append(tool('RefreshCw', '刷新进度', reload));
    if (actions.editProgress) tools.append(tool('RotateCcw', '重新归纳', () => {
        editor.replaceChildren(el('span','从任务历史重新归纳，将调用模型。'),
            button('确认重建', () => save('rebuild'), 'ev-chip'),button('取消', () => editor.replaceChildren(), 'btn-ghost'));
    }));
    const header = el('header');
    header.append(tools, el('h2',title || '尚未确定项目目标'),editor);
    const text = {empty:'暂无已整理的任务历史',pending:'等待归纳',failed:'归纳失败，等待重试',ready:'已归纳'}[p.state];
    status.append(el('span', [text, `${p.chats} 个会话`, p.version ? `v${p.version}` : '',
        p.updated ? new Date(p.updated * 1000).toLocaleDateString('zh-CN') : ''].filter(Boolean).join(' · ')));
    if (p.state === 'failed' && actions.editProgress) status.append(button('重试', () => save('retry'), 'ev-chip'));
    if (!p.goal && explicit.length > 1) {
        const options = el('details',undefined,'pg-note-options');
        options.append(el('summary','有多个目标表述，待确认'));
        for (const value of explicit) options.append(el('p',value));
        header.append(options);
    }
    header.append(status); page.append(header);
    function record(n) {
        const row = el('article', undefined, 'pg-record');
        const meta = el('div', undefined, 'pg-meta');
        meta.append(el('span', kinds[n.kind] || '分组'));
        if (n.state) meta.append(el('span', states[n.state]));
        if (n.time) meta.append(el('time', new Date(n.time*1000).toLocaleDateString('zh-CN')));
        row.append(meta, el('h4',n.title));
        if (n.detail) row.append(el('p',n.detail));
        for (const file of n.files || []) {
            row.append(showFile ? button('关联文件 · '+file.name, () => showFile(file), 'pg-source pg-file')
                : el('span',file.name));
        }
        if (n.displayOnly) return row;
        const refs = el('details', undefined, 'pg-refs');
        const evidence = n.evidence || [], links = n.links || [];
        refs.append(el('summary',`${evidence.length} 条依据`));
        for (const edge of links) {
            const target = byId.get(edge.to);
            if (target) refs.append(el('div',`${relations[edge.relation]} · ${target.title}`));
        }
        for (const e of evidence) refs.append(button(e.title, () => showNode(e.object_id, e.chat_id,
            {title:e.title, evidence:e.references}), 'pg-source'));
        row.append(refs); return row;
    }
    const overview = el('div',undefined,'pg-overview'), graph = el('div'), timeline = el('div');
    const open = n => ['active','pending'].includes(n.state);
    const rows = new Map();
    function entry(n) {
        const item = el('details',undefined,'pg-entry');
        const summary = el('summary');
        summary.append(el('span',states[n.state] || kinds[n.kind], 'pg-state pg-'+n.state),el('span',n.title));
        item.append(summary);
        item.append(record(n));
        rows.set(n.id,item);
        return item;
    }
    function jump(n) {
        const item = rows.get(n.id);
        if (!item) return;
        for (let parent=item; parent; parent=parent.parentElement) {
            if (parent.tagName === 'DETAILS') parent.open=true;
        }
        item.querySelector('summary').focus({preventScroll:true});
        item.scrollIntoView?.({block:'nearest'});
    }
    function shortcuts(name, list, target=overview) {
        if (!list.length) return;
        const box = el('section',undefined,'pg-shortcuts');
        box.append(el('h3',name));
        const link = n => button(n.title,()=>jump(n),'pg-jump');
        for (const n of list.slice(0,3)) box.append(link(n));
        if (list.length>3 && name!=='最近进展') {
            const more=el('details');
            more.append(el('summary','另有 '+(list.length-3)+' 项'));
            for (const n of list.slice(3)) more.append(link(n));
            box.append(more);
        }
        target.append(box);
    }
    const live = p.nodes.filter(n => current(n) && n.kind !== 'goal');
    const active = live.filter(n => n.state === 'active' && ['phase','change','evaluation'].includes(n.kind));
    const focus = active.filter(n=>n.lane==='main' && n.kind!=='phase');
    shortcuts('当前重点',focus.length ? focus : active.filter(n=>n.lane==='main').slice(0,1));
    const issues = live.filter(n => n.kind === 'issue' && open(n));
    const next = live.filter(n => n.kind === 'direction' && open(n));
    function section(name, list, phase) {
        if (!list.length && !phase) return;
        const block = el('details',undefined,'pg-group');
        const summary = el('summary',name);
        const pending = list.filter(n=>n.kind==='issue' && open(n)).length;
        const files = new Set([...(phase ? [phase] : []),...list].flatMap(n=>(n.files||[]).map(f=>f.id)));
        const info = [phase && states[phase.state],list.length+' 项',pending && pending+' 待解决',files.size && files.size+' 文件'];
        summary.append(el('span',info.filter(Boolean).join(' · '),'pg-count'));
        block.append(summary);
        if (phase) { rows.set(phase.id,block); block.append(record(phase)); }
        // Group a fix and its verification only when the same issue is
        // unambiguous. Cross-cutting work stays independently accessible.
        const byIssue = new Map(list.filter(n=>n.kind==='issue').map(n=>[n.id,[]]));
        const local = new Map(list.map(n=>[n.id,n]));
        const nested = new Set();
        for (const n of list) {
            if (!byIssue.size || n.kind==='issue') continue;
            const found = new Set(), seen = new Set([n.id]), queue = [n];
            for (const source of queue) for (const edge of source.links || []) {
                if (!['solves','verifies','documents','finds'].includes(edge.relation)) continue;
                if (!local.has(edge.to) || seen.has(edge.to)) continue;
                seen.add(edge.to);
                if (byIssue.has(edge.to)) found.add(edge.to);
                else queue.push(local.get(edge.to));
            }
            if (found.size===1) {
                byIssue.get([...found][0]).push(n);
                nested.add(n.id);
            }
        }
        for (const n of list) {
            if (nested.has(n.id)) continue;
            const node=entry(n), related=byIssue.get(n.id);
            if (related?.length) {
                node.append(el('strong','处理记录','pg-note'));
                for (const child of related.slice().reverse()) node.append(entry(child));
            }
            block.append(node);
        }
        overview.append(block);
    }
    if (phases.length) overview.append(el('h3','项目组成'));
    for (const phase of phases) section(phase.title,groups.get(phase.id),phase);
    section('未归入阶段',groups.get(null));
    const rest = el('div',undefined,'pg-status-list');
    shortcuts('待解决问题',issues,rest);
    shortcuts('下一步',next,rest);
    shortcuts('最近进展',live.filter(n=>n.state==='done' && n.time),rest);
    overview.append(rest);
    if (p.uncited_requests?.length) {
        const review = el('details',undefined,'pg-group');
        review.append(el('summary','未直接引用的用户要求 · '+p.uncited_requests.length),
            el('p','这些原始要求未被当前节点直接引用，可能已合并或处理，不计入待办。','pg-note'));
        for (const e of p.uncited_requests) review.append(button(e.title,
            ()=>showNode(e.object_id,e.chat_id,{title:e.title,evidence:e.references}),'pg-source'));
        overview.append(review);
    }
    section('目标依据',goals);
    section('已替代与未采用',archived);
    function drawTimeline() {
        let day;
        for (const n of p.nodes) {
            const label = n.time ? new Date(n.time*1000).toLocaleDateString('zh-CN') : '时间未记录';
            if (label !== day) { timeline.append(el('h3',label)); day=label; }
            const item = record(n), phase = byId.get(phaseOf(n));
            if (phase) item.prepend(el('small',phase.title,'pg-note'));
            timeline.append(item);
        }
    }
    if (p.nodes.length) {
        const tabs = el('div', undefined, 'work-switch');
        const modes = [['目标视图',overview,'overview'],['时间视图',timeline,'timeline'],['演化视图',graph,'tree']];
        function switchMode(selected) {
            for (const [,view,mode,control] of modes) {
                view.hidden = selected !== mode;
                control.setAttribute('aria-pressed', String(!view.hidden));
            }
            page.dataset.view = selected;
            if (!timeline.hidden && !timeline.children.length) drawTimeline();
            if (!graph.hidden && !graph.children.length) drawProgressCanvas(graph, p.nodes, {
                title, el, tool, button, record, kinds, states,
            });
        }
        for (const mode of modes) {
            const control = button(mode[0], () => switchMode(mode[2]));
            mode.push(control); tabs.append(control);
        }
        timeline.className='pg-timeline';
        page.append(tabs,overview,timeline,graph); switchMode('overview');
    }
    const details = el('details', undefined, 'pg-legacy');
    details.append(el('summary', `会话工作记录 · ${data.rows.length}`), legacy);
    details.open = !p.nodes.length; legacy.querySelector('.work-goal').hidden = true;
    page.append(details); return page;
}
