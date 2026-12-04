import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mountPanel} from './panel.js';
const {JSDOM} = createRequire(new URL('../../tools/seywo-ui/package.json', import.meta.url))('jsdom');
const tick = () => new Promise(resolve => setImmediate(resolve));
async function fixture(actions = {}, currentChat = 'chat') {
    const dom = new JSDOM('<div id="root"></div>', {url:'https://panel.test'});
    Object.assign(dom.window.HTMLDialogElement.prototype, {showModal(){this.open=true;}, close(){this.open=false;}});
    const root = dom.window.document.querySelector('#root');
    const queue = ['a','b'].map(id => ({id, object_id:id, title:`执行 ${id}`, resolved:false}));
    const phases = [1,2,3,4,5].map(i => ({id:`p${i}`,title:`阶段 ${i}`}));
    const data = {chat_id:'chat', version:3, override_revision:1, goals:[], phases, queue,
        focus:{phase_id:'p5'}, branches:[{id:'b5', phase_id:'p5',title:'支线标题',goal:'支线目标'}],
        phase_details:{p5:{time:1760100000, summary:'阶段摘要', evidence:[queue[0]], rule:queue[1]}}};
    const calls = [];
    const call = async arg => {
        calls.push(arg);
        if (arg.view === 'chats') return {results:[{chat_id:'chat',title:'会话'}]};
        if (arg.view === 'mainline') return structuredClone(data);
        if (arg.view === 'node') return {results:[{item:{title:'依据',evidence:[{event_id:'evt',snapshot_id:'snap',start:0,end:5}]}}]};
        if (arg.view === 'source') return {text:'原始记录',char_start:0,char_end:4};
        if (arg.view === 'narrative') return {results:[]};
        return {};
    };
    await mountPanel(root, call, {chat_id:'chat',current_chat_id:currentChat}, actions);
    return {root, calls, data, window:dom.window};
}
test('CAS and undo after the whole queue is complete, refreshing the pinned projection', async () => {
    const writes=[];
    const {root,data} = await fixture({toggleQueue: async p => {
        writes.push(p); data.queue.find(i => i.id === p.item_id).resolved = p.resolved;
        data.version++; data.override_revision++; return {version:data.version,override_revision:data.override_revision};
    }});
    const primary = () => root.querySelector('.queue-item.is-primary .queue-title')?.textContent;
    assert.equal(primary(), '执行 a');
    root.querySelector('[data-chk="a"]').click(); await tick();
    assert.deepEqual(writes[0], {chat_id:'chat',item_id:'a',resolved:true,base_version:3,override_revision:1});
    assert.equal(primary(), '执行 b');
    root.querySelector('[data-chk="b"]').click(); await tick();
    assert.ok(root.querySelector('.queue-done-banner'));
    root.querySelector('[data-chk="a"]').click(); await tick();
    assert.equal(primary(),'执行 a'); assert.equal(writes.at(-1).resolved,false);
});
test('spine folds in chronological order and the phase, branch and evidence links stay reachable',async () => {
    const {root,calls} = await fixture();
    const titles = () => [...root.querySelectorAll('.step-title')].map(x=>x.textContent);
    assert.deepEqual(titles(),['阶段 3','阶段 4','阶段 5']);
    root.querySelector('.fold-btn').click(); assert.deepEqual(titles(),[1,2,3,4,5].map(i=>`阶段 ${i}`));
    const step = root.querySelector('.step.is-active'); assert.match(step.querySelector('.time-stamp').textContent,/当前/);
    assert.match(step.querySelector('.rule-line').textContent,/执行 b/);
    assert.equal(step.querySelector('.evidence-line [data-phase]'), null);
    assert.ok(step.querySelector('.phase-actions [data-phase]'));
    step.open=true; step.querySelector('.evidence-line [data-node]').click(); await tick();
    assert.equal(calls.at(-1).view,'source'); assert.match(root.querySelector('[data-detail]').textContent,/原始记录/);
    step.querySelector('[data-phase]').click(); await tick(); assert.equal(calls.at(-1).phase_id,'p5');
    root.querySelector('.branch-btn').click(); root.querySelector('.branch-box [data-branch]').click(); await tick(); assert.equal(calls.at(-1).branch_id,'b5');
});
test('fill uses only an exposed host action, copy is explicit otherwise',async () => {
    let filled; const host = await fixture({fillComposer:async text=>{filled=text;}});
    host.root.querySelector('[data-fill]').click(); await tick(); assert.equal(filled,'执行 a');
    let copied;
    const copy = await fixture({copyTask:async text=>{copied=text;}});
    const action = copy.root.querySelector('[data-fill]'); assert.match(action.getAttribute('aria-label'),/复制/);
    action.click(); await tick(); assert.equal(copied,'执行 a'); assert.doesNotMatch(copy.root.textContent,/已填入/);
    const unsupported = await fixture(); assert.equal(unsupported.root.querySelector('[data-fill]'),null);
    const otherChat = await fixture({fillComposer:async()=>{}}, 'another');
    assert.equal(otherChat.root.querySelector('[data-fill]'),null);
    const denied = await fixture({fillComposer:async()=>{throw Error();}});
    denied.root.querySelector('[data-fill]').click(); await tick();
    assert.match(denied.root.textContent,/未能确认草稿/); assert.equal(denied.root.querySelector('.queue-list + div textarea'),null);
});
test('a stale checkbox refreshes without overwriting the winning version',async () => {
    const {root,data} = await fixture({toggleQueue:async () => {
        data.version++; data.override_revision++; data.queue[1].resolved = true;
        throw Error('narrative_version_conflict');
    }});
    root.querySelector('[data-chk="a"]').click(); await tick();
    assert.equal(root.querySelector('[data-chk="a"]').getAttribute('aria-pressed'),'false');
    assert.equal(root.querySelector('[data-chk="b"]').getAttribute('aria-pressed'),'true');
    assert.match(root.querySelector('[data-notice]').textContent,/核对当前状态/);
});
