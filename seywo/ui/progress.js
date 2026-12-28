import {isCurrent, phaseResolver} from './progress-layout.js';
import {projectHistory} from './progress-history.js';

const kinds = {goal:'目标',phase:'阶段',milestone:'里程碑',change:'优化',evaluation:'评测',decision:'决策',issue:'问题',direction:'下一步',artifact:'交付物'};
const states = {active:'进行中',pending:'待验证',done:'已完成',rejected:'未采用',superseded:'已替代'};
const verification = {pending:'待验证',passed:'验证通过',failed:'验证未通过'};
const relations = {belongs:'属于',advances:'推进',improves:'优化',verifies:'验证',finds:'发现',solves:'解决',replaces:'替代',refutes:'否定',branches:'分支自',documents:'说明'};

export function progressPage(data, legacy, {el, button, showNode, showFile, actions, reload, goalDisclosure=new Map()}) {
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
        editor.replaceChildren(el('span','从任务历史重新归纳会产生模型用量。成功后替换当前进度。'),
            button('确认重建', () => save('rebuild'), 'ev-chip'),button('取消', () => editor.replaceChildren(), 'btn-ghost'));
    }));
    const header = el('header');
    header.append(tools);
    if (title) {
        const heading=el('h2',title);
        heading.title=title;
        header.append(heading);
        if (title.length>20) {
            const expand=button('查看完整目标',()=>{
                const full=heading.classList.toggle('pg-full');
                expand.textContent=full?'收起':'查看完整目标';
                expand.setAttribute('aria-expanded',String(full));
            },'pg-source');
            expand.setAttribute('aria-expanded','false');
            header.append(expand);
            const Observer=heading.ownerDocument.defaultView.ResizeObserver;
            if (Observer) {
                const observer=new Observer(()=>{
                    if (!heading.isConnected) return observer.disconnect();
                    expand.hidden=!heading.classList.contains('pg-full') && heading.scrollHeight<=heading.clientHeight+1;
                });
                observer.observe(heading);
            }
        }
    }
    header.append(editor);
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
        if (verification[n.verification_status] && states[n.state] !== verification[n.verification_status])
            meta.append(el('span',verification[n.verification_status]));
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
        if (!evidence.length && !links.length) return row;
        refs.append(el('summary',evidence.length ? `${evidence.length} 条依据` : '关联记录'));
        for (const edge of links) {
            const target = byId.get(edge.to);
            if (target) refs.append(el('div',`${relations[edge.relation]} · ${target.title}`));
        }
        for (const e of evidence) refs.append(button(e.title, () => showNode(e.object_id, e.chat_id,
            {title:e.title, evidence:e.references}), 'pg-source'));
        row.append(refs); return row;
    }
    const overview = el('div',undefined,'pg-overview');
    const history=projectHistory(p,{el,button,showNode,showFile});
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
    const live = p.nodes.filter(n => current(n) && n.kind !== 'goal');
    const focus = p.current_focus || [];
    const allGoals = p.work_goals || focus.filter(g=>g.status);
    const active = focus.filter(g=>['active','pending'].includes(g.status));
    const completed = allGoals.filter(g=>g.status==='done').sort((a,b)=>
        (b.completed_at || 0)-(a.completed_at || 0) || a.id.localeCompare(b.id));
    const key = p.project_key;
    const saved = goalDisclosure.get(key) || new Map();
    if (key) goalDisclosure.set(key,saved);
    function remember(box,id,initial) {
        box.open = saved.get(id) ?? initial;
        saved.set(id,box.open);
        box.addEventListener('toggle',()=>{ if (box.isConnected) saved.set(id,box.open); });
        return box;
    }
    function limited(parent,list,count,render,id) {
        for (const n of list.slice(0,count)) parent.append(render(n));
        if (list.length<=count) return;
        const more=remember(el('details',undefined,'pg-more'),id,false);
        more.append(el('summary','另有 '+(list.length-count)+' 项'));
        for (const n of list.slice(count)) more.append(render(n));
        parent.append(more);
    }
    function line(n) {
        const check=verification[n.verification_status];
        const item=button(n.title+(check && !n.title.includes(check) ? ' · '+check : ''),()=>jump(n),'pg-jump');
        if (n.detail && n.detail!==n.title) item.append(el('span',n.detail,'pg-note'));
        return item;
    }
    function listBlock(parent,name,list,id) {
        if (!list.length) return;
        parent.append(el('h4',name));
        limited(parent,list,2,line,id+name);
    }
    function actionable(parent,list,id) {
        const plans=list.filter(n=>n.kind==='direction' && open(n) && n.evidence?.length);
        const names=new Set(plans.map(n=>n.title.trim()));
        const problems=list.filter(n=>n.kind==='issue' && open(n) && !names.has(n.title.trim()))
            .sort((a,b)=>Number(!!b.blocking)-Number(!!a.blocking));
        listBlock(parent,'待解决问题',problems,id);
        listBlock(parent,'下一步',plans,id);
    }
    const matches=(n,g)=>n.work_goal_id===g.id || n.work_goal_ids?.includes(g.id);
    const localRecords = new Set();
    function card(g) {
        const done=g.status==='done';
        const box=remember(el('details',undefined,'pg-focus'),g.id,!done && g===active[0] && firstVisit);
        const summary=el('summary'), heading=el('span',undefined,'pg-heading');
        heading.append(el('strong',g.title),el('span',states[g.status],'pg-state pg-'+g.status));
        summary.append(heading);
        const related=live.filter(n=>matches(n,g));
        const changes=(g.progress_ids ? g.progress_ids.map(id=>byId.get(id)) : p.recent_progress || [])
            .filter(n=>n && matches(n,g) && current(n));
        const brief=g.detail || changes[0]?.title;
        if (brief) summary.append(el('span',brief,'pg-brief'));
        box.append(summary);
        const body=el('div',undefined,'pg-body');
        const plans=new Set(related.filter(n=>n.kind==='direction' && open(n) && n.evidence?.length).map(n=>n.title.trim()));
        const progress=changes.filter(n=>!(n.kind==='issue' && open(n)) && !plans.has(n.title.trim())).slice(0,2);
        if (progress.length) listBlock(body,'已有进展',progress,g.id);
        else if (g.detail && !plans.has(g.detail.trim()) && !related.some(n=>open(n) && n.kind==='issue' && n.title===g.detail))
            body.append(el('h4','已有进展'),el('p',g.detail));
        if (!done) actionable(body,related,g.id);
        const refs=remember(el('details',undefined,'pg-refs'),g.id+'-refs',false);
        const files=new Map(), evidence=new Map();
        for (const n of [g,...related]) {
            for (const f of n.files || []) if (showFile && f.id && f.name) files.set(f.id,f);
            for (const e of n.evidence || []) if (e.chat_id && e.references?.length && showNode)
                evidence.set(JSON.stringify([e.chat_id,e.references]),e);
        }
        const records=related.filter(n=>!phaseOf(n) || (!progress.includes(n) && !(open(n) && ['issue','direction'].includes(n.kind))));
        if (files.size || evidence.size || records.length) {
            refs.append(el('summary',files.size?'依据与产物':'查看依据'));
            for (const e of evidence.values()) refs.append(button(e.title || '原始记录',
                ()=>showNode(e.object_id,e.chat_id,{title:e.title,evidence:e.references}),'pg-source'));
            for (const f of files.values()) refs.append(button(f.name,()=>showFile(f),'pg-source pg-file'));
            for (const n of records) {
                if (!phaseOf(n) && !localRecords.has(n.id)) {
                    localRecords.add(n.id);
                    refs.append(entry(n));
                } else refs.append(button(n.title,()=>jump(n),'pg-jump'));
            }
            body.append(refs);
        }
        if (history.hasGoal(g.id)) body.append(button('查看历程 →',()=>{
            history.selectGoal(g.id);
            offsets.set('history',0);
            switchMode('history');
            history.root.querySelector('select').focus({preventScroll:true});
        },'pg-source ph-open'));
        if (body.children.length) box.append(body);
        return box;
    }
    const firstVisit=!saved.has('visited');
    if (active.length || completed.length) saved.set('visited',true);
    if (active.length) {
        overview.append(el('h3','当前工作 · '+active.length));
        limited(overview,active,3,card,'active-more');
    } else if (completed.length) overview.append(el('p','暂无进行中的工作','pg-note'));
    if (completed.length) {
        const finished=remember(el('details',undefined,'pg-finished'),active.length?'finished':'finished-only',!active.length);
        finished.append(el('summary','最近完成 · '+completed.length));
        limited(finished,completed,3,card,'done-more');
        overview.append(finished);
    }
    if (!allGoals.length) {
        for (const [name,list] of [['当前重点',focus],['最近进展',p.recent_progress || []]]) {
            if (!list.length) continue;
            overview.append(el('h3',name));
            limited(overview,list,3,line,name);
        }
    }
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
    const rest = el('div',undefined,'pg-status-list');
    actionable(rest,live.filter(n=>!allGoals.some(g=>matches(n,g))),'other');
    const ungrouped=groups.get(null).filter(n=>!localRecords.has(n.id));
    if (rest.children.length || ungrouped.length) {
        overview.append(el('h3','其他记录'),rest);
    }
    section('未归入阶段',ungrouped);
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
    const tabs = el('div', undefined, 'work-switch');
    const modes = [['当前进展',overview,'overview'],['项目历程',history.root,'history']];
    const offsets=new Map();
    const win=page.ownerDocument.defaultView;
    function switchMode(mode,id) {
        const legacyMode=['timeline','tree','evolution'].includes(mode);
        const selected=legacyMode || mode==='history'?'history':'overview';
        if (page.dataset.view && page.isConnected) offsets.set(page.dataset.view,win.scrollY);
        if (legacyMode) history.selectGoal('');
        for (const [,view,key,control] of modes) {
            view.hidden=selected!==key;
            control.setAttribute('aria-pressed',String(!view.hidden));
        }
        page.dataset.view=selected;
        if (!page.isConnected) return;
        const anchor=id && [...history.root.querySelectorAll('[data-node-id]')].find(n=>n.dataset.nodeId===id || n.dataset.eventId===id);
        if (anchor) anchor.scrollIntoView?.({block:'center'});
        else {
            const y=legacyMode?0:offsets.get(selected) || 0;
            if (win.scrollY!==y) win.scrollTo(0,y);
        }
    }
    for (const mode of modes) {
        const control=button(mode[0],()=>switchMode(mode[2]));
        mode.push(control);
        tabs.append(control);
    }
    page.append(tabs,overview,history.root);
    const [path,params]=win.location.hash.slice(1).split('?');
    const route=new URLSearchParams(params || path);
    const initial=route.get('view') || path;
    switchMode(initial);
    page.addEventListener('progress-navigate',e=>switchMode(e.detail.view,e.detail.node_id));
    if (page.dataset.view==='history' && route.has('node_id')) {
        win.requestAnimationFrame?.(()=>switchMode(initial,route.get('node_id')));
    }
    const details = el('details', undefined, 'pg-legacy');
    details.append(el('summary', `会话工作记录 · ${data.rows.length}`), legacy);
    details.open = !p.nodes.length && !allGoals.length; legacy.querySelector('.work-goal').hidden = true;
    page.append(details); return page;
}
