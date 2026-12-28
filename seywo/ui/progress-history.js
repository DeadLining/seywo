// Dates are local calendar days, including across daylight saving boundaries.
function dayKey(date) {
    return [date.getFullYear(),date.getMonth()+1,date.getDate()].map(n=>String(n).padStart(2,'0')).join('-');
}
function dateLabel(day,short=false) {
    if (!day) return '时间待确认';
    const [year,month,date]=day.split('-').map(Number);
    const prefix=year===new Date().getFullYear()?'':year+(short?'/':' 年 ');
    return prefix+(short?month+'/'+date:month+' 月 '+date+' 日');
}
const relations=new Set(['advances','improves','verifies','finds','solves','replaces','refutes','branches']);
const labels={decision:'决策',capability:'新增能力',finding:'发现',resolution:'解决',implementation:'实施',
    verification:'验证',delivery:'交付',unblocked:'解除阻塞',issue:'问题',evaluation:'评测',change:'改动',milestone:'里程碑'};
function type(n) {
    if (n.state==='rejected') return '否决';
    if (n.state==='superseded') return '调整';
    if (n.verification_status==='failed') return '验证未通过';
    if (n.kind==='work_goal') return n.event;
    return labels[n.event] || labels[n.kind] || '变化';
}
function prepare(p) {
    const rows=(p.history ?? p.nodes).filter(n=>!['phase','direction','goal'].includes(n.kind)
        && (n.event!=='none' || ['rejected','superseded'].includes(n.state))
        && n.business_level!=='execution'
        && ((n.kind!=='artifact' && n.lane!=='artifact') || n.event==='delivery'));
    const events=[], groups=new Map(), graph=new Map();
    function connect(a,b) {
        if (a===b) return;
        graph.get(a).add(b);
        graph.get(b).add(a);
    }
    for (const n of rows) {
        const stamp='occurred_at' in n?n.occurred_at:n.last_progress_at ?? n.time;
        const day=stamp?dayKey(new Date(stamp*1000)):'';
        const ids=[...new Set([n.work_goal_id,...(n.work_goal_ids||[])].filter(Boolean))];
        const item={...n,stamp,day,ids,label:type(n),key:n.event_id || n.id,parts:[n]};
        events.push(item);
        if (!groups.has(n.id)) groups.set(n.id,[]);
        groups.get(n.id).push(item);
        graph.set(item,new Set());
    }
    const chronological=(a,b)=>(a.stamp||Infinity)-(b.stamp||Infinity);
    for (const versions of groups.values()) {
        versions.sort(chronological);
        versions.forEach((n,i)=>{
            if (i) {
                connect(versions[i-1],n);
                if (['rejected','superseded'].includes(n.state) || n.kind==='decision') versions[i-1].adjusted=true;
            }
            for (const edge of n.links || []) {
                if (!relations.has(edge.relation)) continue;
                const targets=groups.get(edge.to);
                if (!targets) continue;
                const target=targets.findLast(t=>t.stamp<=n.stamp) || targets[0];
                connect(n,target);
                if (['replaces','refutes'].includes(edge.relation)) target.adjusted=true;
            }
        });
    }
    // Only collapse adjacent small revisions of the same persistent item.
    const visible=[];
    for (const versions of groups.values()) {
        let last;
        for (const n of versions) {
            if (last && n.day && last.day===n.day && last.label===n.label && last.ids.join()===n.ids.join()
                && ['改动','实施','新增能力'].includes(n.label) && n.verification_status===last.verification_status
                && !(n.links||[]).some(e=>['replaces','refutes'].includes(e.relation))) {
                visible.pop();
                n.parts=[...last.parts,...n.parts];
            }
            visible.push(n);
            last=n;
        }
    }
    function chain(n) {
        const seen=new Set([n]);
        for (const step of seen) for (const next of graph.get(step)) seen.add(next);
        return [...seen].sort(chronological);
    }
    return {events:visible.sort((a,b)=>(b.stamp||0)-(a.stamp||0)),graph,chain};
}

export function projectHistory(p,{el,button,showNode,showFile}) {
    const {events,graph,chain}=prepare(p);
    const goals=new Map((p.work_goals || p.current_focus || []).filter(g=>g.status).map(g=>[g.id,g.title]));
    for (const n of events) if (n.kind==='work_goal') goals.set(n.id,goals.get(n.id)||n.title);
    const root=el('div',undefined,'ph-history');
    const filters=el('div',undefined,'ph-filters'), dates=el('div',undefined,'ph-dates');
    const list=el('div');
    list.setAttribute('aria-live','polite');
    function select(label,options) {
        const input=el('select');
        input.setAttribute('aria-label',label);
        for (const [value,name] of options) {
            const option=el('option',name);
            option.value=value;
            input.append(option);
        }
        input.onchange=draw;
        filters.append(input);
        return input;
    }
    const goal=select('工作目标',[['','全部工作目标'],...goals]);
    const period=select('时间范围',[['','全部时间'],['1','今天'],['7','近 7 天'],['30','近 30 天'],['custom','自定义日期']]);
    const [start,end]=['开始日期','结束日期'].map(name=>{
        const input=el('input');
        input.type='date';
        input.setAttribute('aria-label',name);
        input.value=dayKey(new Date());
        input.onchange=draw;
        dates.append(input);
        return input;
    });
    root.append(filters,dates,list);
    function sources(n) {
        const details=el('details',undefined,'ph-sources');
        const seen=new Set();
        for (const part of n.parts) {
            for (const e of part.evidence || []) {
                const key=JSON.stringify([e.chat_id,e.references]);
                if (!showNode || !e.chat_id || !e.references?.length || seen.has(key)) continue;
                seen.add(key);
                details.append(button(e.title || '原始记录',()=>showNode(e.object_id,e.chat_id,
                    {title:e.title,evidence:e.references}),'pg-source'));
            }
            for (const f of part.files || []) {
                if (!showFile || !f.id || !f.name || seen.has(f.id)) continue;
                seen.add(f.id);
                details.append(button(f.name,()=>showFile(f),'pg-source'));
            }
        }
        if (seen.size) details.prepend(el('summary','查看依据'));
        return details;
    }
    function record(n,inRange) {
        const section=el('section',undefined,'ph-event');
        section.dataset.nodeId=n.id;
        section.dataset.eventId=n.key;
        const tag=el('span',n.label,'ph-tag');
        tag.dataset.label=n.label;
        section.append(tag);
        if (n.adjusted) section.append(el('small','后续已调整'));
        if (n.ids.length>1) section.append(el('small','关联目标 · '+n.ids.map(id=>goals.get(id)).filter(Boolean).join('、')));
        section.append(el('h4',n.title));
        if (n.detail && n.detail!==n.title) section.append(el('p',n.detail));
        if (n.verification_status==='pending' && !n.detail?.includes('待验证')) section.append(el('small','待验证'));
        if (graph.get(n).size) {
            const trace=el('details',undefined,'ph-process');
            trace.append(el('summary','查看演进过程'));
            trace.addEventListener('toggle',()=>{
                if (!trace.open || trace.children.length>1) return;
                const steps=chain(n), here=steps.indexOf(n);
                let low=Math.max(0,here-2), high=here+3;
                const box=el('div',undefined,'ph-trace');
                function expand() {
                    box.replaceChildren();
                    if (low) box.append(button('查看更早记录',()=>{low=Math.max(0,low-5);expand();},'pg-source'));
                    for (const step of steps.slice(low,high)) {
                        const row=el('div',undefined,'ph-step'+(step===n?' ph-here':''));
                        row.append(el('small',[dateLabel(step.day,true),step.label,step===n?'本条记录':'',
                            !inRange(step)?'范围外':''].filter(Boolean).join(' · ')),el('strong',step.title));
                        if (step!==n && step.detail && step.detail!==step.title) row.append(el('p',step.detail));
                        if (step!==n) {
                            const refs=sources(step);
                            if (refs.children.length) row.append(refs);
                        }
                        box.append(row);
                    }
                    if (high<steps.length) box.append(button('查看更晚记录',()=>{high+=5;expand();},'pg-source'));
                }
                expand();
                trace.append(box);
            });
            section.append(trace);
        }
        const refs=sources(n);
        if (refs.children.length) section.append(refs);
        return section;
    }
    function draw() {
        dates.hidden=period.value!=='custom';
        goal.title=goal.selectedOptions[0]?.textContent || '';
        const now=new Date(), today=dayKey(now);
        if (dates.hidden && period.value) now.setDate(now.getDate()-Number(period.value)+1);
        const from=dates.hidden?dayKey(now):start.value, to=dates.hidden?today:end.value;
        const inRange=n=>(!goal.value || n.ids.includes(goal.value)) &&
            (!period.value || (n.day && n.day>=from && n.day<=to));
        const days=new Map();
        for (const n of events.filter(inRange)) {
            if (!days.has(n.day)) days.set(n.day,new Map());
            const groups=days.get(n.day), id=goal.value || n.ids[0] || '';
            if (!groups.has(id)) groups.set(id,[]);
            groups.get(id).push(n);
        }
        list.replaceChildren();
        if (!days.size) {
            const empty=el('div',!events.length?'暂时没有可回顾的项目变化':
                from>to?'开始日期不能晚于结束日期':'这段时间没有相关变化','ph-empty');
            if (goal.value || period.value) empty.append(button('清除筛选',()=>selectGoal(''),'pg-source'));
            list.append(empty);
        }
        for (const [day,groups] of days) {
            const header=el('h2',dateLabel(day));
            header.append(el('small',[...groups.values()].reduce((sum,rows)=>sum+rows.length,0)+' 条变化'));
            list.append(header);
            for (const [id,rows] of groups) {
                const group=el('div',undefined,'ph-group');
                group.append(el('h3',goal.value?'当日进展':goals.get(id)||'其他进展'));
                for (const n of rows) group.append(record(n,inRange));
                list.append(group);
            }
        }
    }
    function selectGoal(id) {
        goal.value=goals.has(id)?id:'';
        period.value='';
        draw();
    }
    draw();
    const available=new Set(events.flatMap(n=>n.ids));
    return {root,selectGoal,hasGoal:id=>available.has(id)};
}
