import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {workControls} from './work.js';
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
    return {root,calls,opened,controls};
}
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
