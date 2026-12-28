import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {workControls} from './work.js';
import {progressPage} from './progress.js';
import {layoutProgressGraph, layoutProgressTree} from './progress-layout.js';
const {JSDOM} = createRequire(new URL('../../tools/seywo-ui/package.json', import.meta.url))('jsdom');
const row = (title, time, other={}) => ({title, time, chat_id:'B', group:'done', object_id:title, basis:'助手记录', ...other});
const recent = {goals:['项目目标'], rows:[row('启动',0,{group:'working'}), ...[1,2,3,4].map(n=>row(`近期${n}`, n)), row('未定日期',null,{object_id:null})]};
const today = new Date();
const midnight = offset => new Date(today.getFullYear(), today.getMonth(), today.getDate() + offset).getTime() / 1000;
const past = {goals:['项目目标'], rows:[
    row('跨周旧成果', midnight(-6)-1), row('七日边界', midnight(-6)),
    ...[1,2,3,4].map(i => row(`归档成果${i}`,midnight(-1)+i)),
    row('今日末尾', midnight(1)-1), row('明日记录', midnight(1)),
    row('无时间无证据',null,{evidence_count:0})]};
const wait = () => new Promise(r=>setTimeout(r, 5));
function fixture(){
    const {document:doc} = new JSDOM('<div id="root"><b data-project>项目 P</b></div>').window;
    Object.assign(doc.defaultView.HTMLDialogElement.prototype, {showModal(){this.open=true;},close(){this.open=false;}});
    const root=doc.querySelector('#root'), calls=[], opened=[];
    const el=(tag,text,cls)=>{const e=doc.createElement(tag); if(text!=null)e.textContent=text; if(cls)e.className=cls; return e;};
    const button=(text,fn,cls)=>{const e=el('button',text,cls);e.onclick=fn;return e;};
    const state={chat:'A',tab:'chat',chats:[{chat_id:'A',title:'对话 A'}]};
    const controls=workControls({root,el,button,state,showNode:(...args)=>opened.push(args),call:async args=>{
        calls.push(args);
        if(args.view==='continuation') return {preview:'后端正文\n逐字一致', decisions:['约定 A'],files:[],excluded:[]};
        if(args.view==='mainline') return {chat_id:'A', goals:[{title:'对话目标'}], phases:[{id:'P',title:'第一阶段'},{id:'Q',title:'第二阶段'}],
            phase_details:{P:{summary:'阶段结果',time:midnight(0),rule:{title:'约定 A'},evidence:[{object_id:'source-A',title:'核验原文',evidence_count:1}]}},
            queue:[{title:'已勾选', resolved:true},{title:'下一步 A',resolved:false}], next_steps:[{title:'过期下一步'}]};
        if(args.view==='work_history') return args.chat_id ? {rows:[row('本次成果',1,{chat_id:'A'})]} : past;
        if(args.view==='work') return recent;
        throw Error(args.view);
    }});
    return {root,calls,opened,controls,el,button};
}
test('project separates supporting work, follows original chat evidence and locks a goal', async()=>{
    const {root,controls,el,button}=fixture(), edits=[], seen=[];
    const first={id:'a',title:'识别效果',kind:'change',state:'active',lane:'main',detail:'漏判增加',links:[],evidence:[{chat_id:'B',title:'对照实验',object_id:'B1',references:[]}]};
    const nodes=[first,{...first,id:'b',title:'演示材料',lane:'artifact',links:[{relation:'belongs',to:'a'}]}];
    const progress={revision:3,goal:'视频识别',chats:2,version:2,previous_version:1,state:'ready',nodes};
    root.append(progressPage({...recent,progress},controls.workPage(recent),{el,button,showNode:(...a)=>seen.push(a),
        actions:{editProgress:async a=>edits.push(a)},reload:async()=>{}}));
    assert.deepEqual([...root.querySelectorAll('.pg-tools button')].map(b=>b.getAttribute('aria-label')),
        ['编辑项目目标','刷新进度','重新归纳']);
    assert.equal(root.querySelector('details.pg-group').open,false);
    assert.equal(root.querySelector('.pg-legacy').open,false);
    root.querySelector('.pg-source').click(); assert.equal(seen[0][1],'B');
    root.querySelector('.work-switch button:last-child').click();
    assert.equal(root.querySelector('.pg-canvas'),null);
    assert.match(root.querySelector('.ph-history').textContent,/时间待确认/);
    root.querySelector('[aria-label="编辑项目目标"]').click();
    root.querySelector('.pg-editor textarea').value='新目标'; root.querySelector('.pg-editor button').click(); await wait();
    assert.deepEqual(edits,[{revision:3,goal:'新目标',action:'lock'}]);
});
test('project graph lays out a readable spine and dedicated lanes without overlap',()=>{
    const nodes=[
        {id:'goal',title:'训练模型实现视频识别',kind:'goal',state:'active',lane:'main',time:1,links:[],detail:''},
        {id:'phase-a',title:'数据与基线',kind:'phase',state:'done',lane:'main',time:2,links:[],detail:''},
        {id:'phase-b',title:'模型优化',kind:'phase',state:'active',lane:'main',time:3,links:[],detail:''},
        {id:'eval',title:'完成对照评测',kind:'evaluation',state:'done',lane:'main',time:4,links:[{relation:'belongs',to:'phase-b'}],detail:''},
        {id:'issue',title:'误报仍然偏高',kind:'issue',state:'active',lane:'main',time:5,links:[{relation:'finds',to:'phase-b'}],detail:''},
        {id:'next',title:'补充困难样本',kind:'direction',state:'pending',lane:'main',time:6,links:[{relation:'belongs',to:'phase-b'}],detail:''},
        {id:'branch',title:'放弃旧采样策略',kind:'decision',state:'rejected',lane:'branch',time:7,links:[{relation:'refutes',to:'phase-b'}],detail:''},
    ];
    nodes.push({...nodes[3],id:'eval-2'}, {...nodes[3],id:'eval-3'}, {...nodes[3],id:'artifact',lane:'artifact'});
    for (const narrow of [false,true]) {
    const graph=layoutProgressGraph(nodes,{narrow}), items=graph.nodes;
    assert.deepEqual(graph.mainline,['goal','phase-a','phase-b']);
    const byId=new Map(items.map(b=>[b.node.id,b]));
    assert.equal(byId.has('artifact'),false);
    assert.ok(items.every(b=>[b.x,b.y,b.w,b.h].every(Number.isFinite)));
    assert.ok(narrow ? byId.get('phase-a').y < byId.get('phase-b').y : byId.get('phase-a').x < byId.get('phase-b').x);
    assert.ok(byId.get('branch').y > byId.get('next').y);
    for (let i=0;i<items.length;i++) for (let j=i+1;j<items.length;j++) {
        const a=items[i],b=items[j];
        assert.ok(a.x+a.w<=b.x || b.x+b.w<=a.x || a.y+a.h<=b.y || b.y+b.h<=a.y,
            `${a.node.id} overlaps ${b.node.id}`);
    }
    assert.equal(graph.edges.filter(e=>e.spine).length,2);
    assert.ok(graph.edges.some(e=>e.from==='eval' && e.to==='phase-b' && e.relation==='belongs'));
    for (const {d,from,to} of graph.edges) {
        const coords=d.match(/-?\d+(?:\.\d+)?/g).map(Number);
        const onBorder=(b,x,y)=>((x===b.x || x===b.x+b.w) && y>=b.y && y<=b.y+b.h)
            || ((y===b.y || y===b.y+b.h) && x>=b.x && x<=b.x+b.w);
        assert.ok(onBorder(byId.get(from),...coords.slice(0,2)));
        assert.ok(onBorder(byId.get(to),...coords.slice(-2)));
    }
    }
});
test('current work has three latest completed rows, owner-scoped drawer, and lazy dated history', async()=>{
    const {root,calls,opened,controls}=fixture(); root.append(controls.workPage(recent));
    assert.deepEqual([...root.querySelectorAll('.sec-title')].slice(0,2).map(n=>n.textContent),['正在做','已完成']);
    assert.deepEqual([...root.querySelectorAll('.work-row:not(.more-work .work-row) .step-title')].map(n=>n.textContent), ['启动','近期4','近期3','近期2']);
    assert.doesNotMatch(root.querySelector('.work-row summary').textContent, /助手记录/);
    assert.match(root.querySelector('.work-row .evidence-line').textContent, /助手记录/);
    root.querySelector('.work-item').click(); assert.deepEqual(opened,[['启动','B']]);
    assert.equal(calls.length,0);
    const [byStatus,byDate]=root.querySelectorAll('.work-switch button');
    const history=root.querySelector('.work-history'), status=root.querySelector('.work-status');
    assert.ok(history.hidden); byDate.click(); await wait();
    assert.ok(status.hidden); assert.equal(history.hidden,false);
    byStatus.click(); assert.ok(history.hidden); assert.equal(status.hidden,false);
    byDate.click(); assert.equal(byDate.getAttribute('aria-pressed'),'true');
    assert.deepEqual(calls,[{view:'work_history'}]); assert.match(history.textContent,/归档成果/); assert.match(history.textContent,/时间未记录/);
    assert.match(history.textContent,/暂无可读依据/); assert.equal(history.querySelectorAll('.work-item').length,past.rows.length-1);
});
test('export loads seven local dates of history, current project state, or the selected chat mainline',async()=>{
    const {root,calls,controls}=fixture(); controls.openReport(false); await wait();
    const [scope,tone]=root.querySelectorAll('select'), text=()=>root.querySelector('textarea').value;
    assert.deepEqual([...scope.options].map(o=>o.value),['session','recent','all']);
    assert.deepEqual(calls,[{view:'work_history'}]);
    for (const title of ['七日边界','归档成果1','归档成果4','今日末尾']) assert.ok(text().includes(title));
    assert.doesNotMatch(text(),/跨周旧成果|明日记录|无时间无证据|近期4|助手记录/);
    tone.value='handoff'; tone.onchange(); await wait(); assert.match(text(),/助手记录/); assert.match(text(),/来源对话 B/);
    scope.value='all'; scope.onchange(); await wait(); assert.deepEqual(calls.at(-1),{view:'work'});
    assert.match(text(),/近期1/); assert.match(text(),/未定日期/); assert.doesNotMatch(text(),/归档成果/);
    calls.length=0; scope.value='session'; scope.onchange(); await wait();
    assert.deepEqual(calls,[{view:'mainline',chat_id:'A'}]);
    assert.match(text(),/第一阶段[\s\S]*阶段结果[\s\S]*第二阶段/); assert.match(text(),/下一步 A/);
    assert.match(text(),/约定 A/); assert.match(text(),/source-A/); assert.match(text(),/暂无可读依据/);
    assert.doesNotMatch(text(),/过期下一步|已勾选|归档成果|近期4/);
    tone.value='report'; tone.onchange(); await wait(); assert.doesNotMatch(text(),/约定 A|source-A|助手记录/);
    assert.equal(calls.length,1);
});
test('export dialog uses the prototype header, body, filters and footer',()=>{
    const {root,controls}=fixture(); controls.openReport(true);
    const dialog=root.querySelector('dialog[open]');
    for(const selector of ['.dlg-head button','.dlg-body > .dlg-row select','.dlg-body textarea[readonly]','.dlg-foot .btn-ghost','.dlg-foot .btn-solid']) assert.ok(dialog.querySelector(selector),selector);
    assert.equal(dialog.querySelector('select').value,'session');
});
test('drawer displays only verbatim shared preview',async()=>{
    const {root,controls}=fixture(); const drawer=controls.memoryDrawer({goals:[{title:'过期文本'}]});root.append(drawer);drawer.open=true; await wait();
    [...drawer.querySelectorAll('button')].find(b=>b.textContent.includes('预览')).click();
    assert.equal(root.querySelector('textarea').value,'后端正文\n逐字一致');
});
test('graph keeps a phase lane and excludes non-main work from phase result columns',()=>{
    const nodes=[
        {id:'goal',title:'目标',kind:'goal',state:'active',lane:'main',time:1,links:[],detail:''},
        {id:'phase-a',title:'阶段一',kind:'phase',state:'done',lane:'main',time:2,links:[],detail:''},
        {id:'phase-b',title:'阶段二',kind:'phase',state:'active',lane:'main',time:3,links:[],detail:''},
        {id:'support-phase',title:'独立核查',kind:'phase',state:'active',lane:'support',time:4,links:[],detail:''},
        {id:'main-change',title:'主线改动',kind:'change',state:'done',lane:'main',time:5,links:[{relation:'belongs',to:'phase-b'}],detail:''},
        {id:'moved-support',title:'支撑核查',kind:'issue',state:'active',lane:'support',time:6,links:[],detail:''},
    ];
    const graph=layoutProgressGraph(nodes,{narrow:false,secondary:false}), byId=new Map(graph.nodes.map(b=>[b.node.id,b]));
    assert.deepEqual(graph.mainline,['goal','phase-a','phase-b']);
    assert.equal(byId.has('support-phase'),false);
    assert.deepEqual([...new Set(graph.nodes.filter(b=>b.lane==='phase').map(b=>b.node.id))].sort(),
        ['phase-a','phase-b']);
    assert.equal(byId.get('main-change').lane,'core');
    assert.equal(graph.nodes.some(b=>b.node.id==='moved-support'),false);
});


test('default project tree stays compact and keeps the complete graph expandable',()=>{
    const nodes=[
        {id:'goal',title:'训练模型实现视频识别',kind:'goal',state:'active',lane:'main',time:1,links:[],detail:''},
        {id:'phase-a',title:'数据与基线',kind:'phase',state:'done',lane:'main',time:2,links:[{relation:'belongs',to:'goal'}],detail:''},
        {id:'phase-b',title:'模型优化',kind:'phase',state:'active',lane:'main',time:3,links:[{relation:'belongs',to:'goal'}],detail:''},
        {id:'eval',title:'完成对照评测',kind:'evaluation',state:'active',lane:'main',time:4,links:[{relation:'belongs',to:'phase-b'}],detail:''},
        {id:'issue',title:'误报仍然偏高',kind:'issue',state:'active',lane:'main',time:5,links:[{relation:'belongs',to:'phase-b'}],detail:''},
        {id:'next',title:'补充困难样本',kind:'direction',state:'pending',lane:'main',time:6,links:[{relation:'belongs',to:'phase-b'}],detail:''},
        {id:'branch',title:'放弃旧采样策略',kind:'decision',state:'rejected',lane:'branch',time:7,links:[{relation:'refutes',to:'phase-b'}],detail:''},
    ];
    for (const narrow of [false,true]) {
        const tree=layoutProgressTree(nodes,{title:'训练模型实现视频识别',narrow});
        assert.equal(tree.tree,true);
        assert.ok(tree.nodes.length>=3 && tree.nodes.length<=4, `tree has ${tree.nodes.length} nodes`);
        assert.equal(tree.nodes[0].node.id,'goal');
        assert.equal(new Set(tree.nodes.map(b=>b.node.id)).size,tree.nodes.length);
        assert.ok(tree.nodes.every(b=>[b.x,b.y,b.w,b.h].every(Number.isFinite)));
        for (const edge of tree.edges) {
            assert.ok(tree.nodes.some(b=>b.node.id===edge.from));
            assert.ok(tree.nodes.some(b=>b.node.id===edge.to));
            assert.match(edge.d,/^M /);
        }
        const branchItems=tree.nodes.filter(b=>b.role==='branch');
        assert.equal(branchItems.length,2);
        for (let i=0;i<tree.nodes.length;i++) for (let j=i+1;j<tree.nodes.length;j++) {
            const a=tree.nodes[i],b=tree.nodes[j];
            assert.ok(a.x+a.w<=b.x || b.x+b.w<=a.x || a.y+a.h<=b.y || b.y+b.h<=a.y,
                `${a.node.id} overlaps ${b.node.id}`);
        }
    }
    const full=layoutProgressGraph(nodes,{narrow:false,secondary:false});
    assert.ok(full.nodes.length>3);
});

test('goal, dated events and phase filter share the same evidence and file links',()=>{
    const {root,controls,el,button}=fixture(), files=[];
    const base={kind:'phase',state:'active',lane:'main',links:[],time:midnight(0)};
    const file={name:'result.md',chat_id:'A',id:'file'};
    const nodes=[{...base,id:'p',title:'记录与恢复'}, {...base,id:'q',title:'项目归纳'},
        {...base,id:'issue',kind:'issue',title:'缺失记录',links:[{relation:'belongs',to:'p'}]},
        {...base,id:'report',kind:'artifact',lane:'artifact',title:'核验报告',files:[file],
            links:[{relation:'documents',to:'issue'}]},
        {...base,id:'other',kind:'decision',title:'未定日期',time:null,links:[]}];
    root.append(progressPage({...recent,progress:{nodes,goal:'开发项目记忆插件',state:'ready',chats:2}},
        controls.workPage(recent),{el,button,actions:{},showFile:f=>files.push(f)}));
    const page=root.querySelector('.progress-page');
    assert.equal(page.dataset.view,'overview');
    const phase=page.querySelector('.pg-group');
    assert.match(phase.textContent,/1 待解决.*1 文件/);
    assert.match(phase.querySelector(".pg-entry").textContent,/处理记录.*核验报告/);
    assert.doesNotMatch(phase.textContent,/未定日期/);
    phase.querySelector('.pg-file').click();
    assert.deepEqual(files,[file]);
    page.querySelector('.pg-status-list .pg-jump').click();
    assert.equal(phase.open,true);
    const tabs=page.querySelectorAll(':scope > .work-switch button');
    assert.deepEqual([...tabs].map(n=>n.textContent),['当前进展','项目历程']);
    for (const view of ['timeline','tree']) {
        page.dispatchEvent(new page.ownerDocument.defaultView.CustomEvent('progress-navigate',{detail:{view,node_id:'other'}}));
        assert.equal(page.dataset.view,'history');
        assert.match(page.querySelector('.ph-history').textContent,/时间待确认/);
        assert.doesNotMatch(page.querySelector('.ph-history').textContent,/记录与恢复|核验报告|0 条依据/);
    }
});

test('business overview uses published order, expandable goals, evidence and jumps',()=>{
    const {root,controls,el,button}=fixture(), seen=[];
    const decision={id:'d',kind:'decision',state:'active',title:'确定预筛选方案',lane:'main',
        verification_status:'pending',work_goal_id:'g0',links:[]};
    const goals=[0,1,2,3].map(i=>({id:'g'+i,status:i?'pending':'active',title:'匹配优化'+i,
        detail:'实际效果需要复测',evidence:[{title:'用户要求',object_id:'a',chat_id:'A',references:[{event_id:'e'}]}]}));
    const progress={nodes:[{...decision,id:'p',kind:'phase',title:'奖项匹配'},decision,
        {...decision,id:'z',kind:'artifact',state:'done',title:'重复打包',time:100,business_level:'execution'}],
        current_focus:goals,recent_progress:[decision],state:'ready',chats:2};
    root.append(progressPage({...recent,goals:[],progress},controls.workPage(recent),
        {el,button,actions:{},showNode:(...args)=>seen.push(args)}));
    const view=root.querySelector('.pg-overview');
    assert.deepEqual([...view.querySelectorAll('h3')].map(h=>h.textContent),['当前工作 · 4','项目组成']);
    assert.equal(view.querySelectorAll(':scope > .pg-focus').length,3);
    assert.match(view.querySelector('.pg-focus summary').textContent,/匹配优化0.*进行中.*复测/);
    assert.match(view.querySelector('.pg-more').textContent,/另有 1 项/);
    view.querySelector('.pg-focus .pg-source').click();
    assert.deepEqual(seen[0].slice(0,2),['a','A']);
    const first=view.querySelector('.pg-focus');
    assert.ok(first.open);
    assert.equal(first.querySelector('.pg-body > .pg-jump').textContent,'确定预筛选方案 · 待验证');
    first.querySelector('.pg-body > .pg-jump').click();
    assert.match(view.querySelector('.pg-entry[open]').textContent,/确定预筛选方案/);
});

test('goals remain visible without project nodes, empty sections stay hidden',()=>{
    for (const focus of [[],[{id:'w',status:'pending',title:'验证分析方法',detail:'尚未复算'}]]) {
        const {root,controls,el,button}=fixture();
        const progress={nodes:[],current_focus:focus,recent_progress:[],state:'ready',chats:1};
        root.append(progressPage({...recent,progress,goals:[]},controls.workPage(recent),{el,button,actions:{}}));
        assert.equal(root.querySelectorAll('.pg-focus').length,focus.length);
        assert.equal(root.querySelector('.pg-legacy').open,!focus.length);
        assert.equal(root.querySelector('.progress-page header h2'),null);
        if (focus.length) assert.match(root.querySelector('.pg-focus').textContent,/验证分析方法.*待验证.*尚未复算/);
    }
});

test('goal cards isolate project state, actions and completion dates',async()=>{
    const {root,controls,el,button}=fixture(),goalDisclosure=new Map();
    const g={id:'a',title:'匹配',status:'active',detail:'待复核',progress_ids:[]};
    const b={...g,id:'b',title:'详情',status:'pending'};
    const evidence=[{chat_id:'A',references:[{event_id:'e'}]}];
    const nodes=['甲','乙','丙'].map((title,i)=>({title,id:String(i),kind:'direction',lane:'main',
        work_goal_id:'b',state:'pending',links:[],evidence}));
    nodes.push({...nodes[0],id:'dup',kind:'issue'},{...nodes[1],id:'file',kind:'artifact',state:'done'});
    function render(project_key,goals) {
        const progress={nodes,work_goals:goals,current_focus:goals.filter(x=>['active','pending'].includes(x.status)),
            project_key,state:'failed',chats:1};
        root.replaceChildren(progressPage({...recent,progress},controls.workPage(recent),{el,button,actions:{},goalDisclosure}));
        return [...root.querySelectorAll('.pg-focus')];
    }
    const first=render('x',[g,b]);
    assert.deepEqual(first.map(n=>n.open),[true,false]);
    assert.doesNotMatch(first[0].textContent,/下一步/);
    assert.doesNotMatch(first[1].textContent,/待解决问题/);
    assert.match(first[1].textContent,/下一步.*另有 1 项/);
    first[0].open=false;
    await new Promise(r=>setTimeout(r,10));
    assert.deepEqual(render('x',[g,b]).map(n=>n.open),[false,false]);
    assert.deepEqual(render('y',[g,b]).map(n=>n.open),[true,false]);
    const done=render('x',[{...g,status:'done',completed_at:10},{...b,status:'done',completed_at:20},
        {...g,id:'c',status:'paused'}]);
    assert.equal(done.length,2);
    assert.ok(root.querySelector('.pg-finished').open);
    assert.equal(done[0].querySelector('strong').textContent,'详情');
    render('x',[g,b]);
    assert.equal(root.querySelector('.pg-finished'),null);
});

test('history filters keep explicit cross-day traces and pinned evidence separate',async()=>{
    const {root,controls,el,button}=fixture(),seen=[];
    const item=(id,day,title,to,extra={})=>({id,title,occurred_at:new Date(2026,11,day,12).getTime()/1000,
        lane:'main',kind:'decision',event:'decision',state:'done',work_goal_id:'g',
        links:to?[{relation:'finds',to}]:[],...extra});
    const history=[item('a',21,'耗时问题'),item('b',23,'耗时定位','a'),
        item('c',24,'预筛选','b',{evidence:[{chat_id:'A',title:'原话',references:[{event_id:'e'}]}]}),
        item('d',24,'无关决定','a',{links:[{relation:'belongs',to:'a'}]}),
        item('e',24,'报告体验',null,{work_goal_id:'h'})];
    const g={id:'g',status:'active',title:'匹配优化',detail:'实施待验证'};
    const progress={nodes:[],current_focus:[g],work_goals:[g,{...g,id:'h',title:'体验优化'}],history,state:'ready',chats:1};
    root.append(progressPage({...recent,progress},controls.workPage(recent),
        {el,button,actions:{},showNode:(...args)=>seen.push(args)}));
    root.querySelector('.ph-open').click();
    const view=root.querySelector('.ph-history');
    assert.equal(view.hidden,false);
    const [goal,period]=view.querySelectorAll('select');
    assert.equal(goal.value,'g');
    period.value='custom';period.onchange();
    for (const input of view.querySelectorAll('input')) {input.value='2026-12-24';input.onchange();}
    assert.equal(view.querySelectorAll('.ph-group').length,1);
    assert.match(view.querySelector('h2').textContent,/2 条变化/);
    const trace=view.querySelector('.ph-process');
    trace.open=true; await wait();
    assert.match(trace.textContent,/范围外.*耗时问题.*范围外.*耗时定位.*本条记录.*预筛选/);
    assert.doesNotMatch(trace.textContent,/无关决定/);
    assert.equal(view.querySelectorAll('.ph-process').length,1);
    assert.equal(view.querySelectorAll('.ph-sources').length,1);
    view.querySelector('.pg-source').click();
    assert.equal(seen[0][2].evidence[0].event_id,'e');
    for(const tab of root.querySelectorAll('.progress-page > .work-switch button')) tab.click();
    assert.ok(trace.open);
    assert.equal(period.value,'custom');
    view.querySelector('input').value='2026-12-25';view.querySelector('input').onchange();
    view.querySelector('.ph-empty button').click();
    assert.equal(view.querySelectorAll('.ph-event').length,5);
});
