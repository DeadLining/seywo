/** Deliverable references share the work tab's controls and dialog layout. */
export function artifactControls({root, content, el, button, call, act, state, error}) {
    const dialog = el('dialog'); dialog.setAttribute('closedby', 'any');
    const title = el('span'); title.id = 'artifact-title'; dialog.setAttribute('aria-labelledby', title.id);
    const head = el('div', undefined, 'dlg-head'), body = el('div', undefined, 'dlg-body');
    const footer = el('div', undefined, 'dlg-foot');
    const close = button('×', () => dialog.close()); close.setAttribute('aria-label', '关闭');
    head.append(title, close); dialog.append(head, body, footer); root.append(dialog);
    let project = false, generation = 0;
    const target = () => project ? {} : {chat_id:state.chat || state.currentChat};
    function dismiss() { generation++; if (dialog.open) dialog.close(); }
    function popup(label) {
        generation++; title.textContent = label; body.replaceChildren(); footer.replaceChildren(); footer.hidden = true;
        if (!dialog.open) dialog.showModal();
        return generation;
    }
    const current = token => dialog.open && token === generation && ['artifacts','work'].includes(state.tab);
    function message(text) { body.append(el('p', text, 'muted')); }
    async function action(row, kind) {
        const token = generation;
        try {
            const result = await act({action:kind, object_id:row.id, chat_id:row.chat_id,
                ...(kind === 'add' ? {event_id:row.event_id, snapshot_id:row.snapshot_id} : {})});
            if (!current(token)) return;
            if (kind === 'open' && !result.opened) { message(result.message || '打开失败'); return; }
            dismiss(); if (state.tab === 'artifacts') await load();
        } catch { if (current(token)) message('操作未完成，请重试。'); }
    }
    async function details(row, open = false) {
        const token = popup(row.name);
        try {
            const data = await call({view:open?'artifact_preview':'artifact_detail', chat_id:row.chat_id, object_id:row.id});
            if (!current(token)) return;
            const owner = state.chats.find(c => c.chat_id === row.chat_id);
            if (data.image) {
                const image = el('img',undefined,'artifact-image'); image.alt=row.name; image.src=data.image; body.append(image);
            } else if (typeof data.text === 'string') body.append(el('pre',data.text,'artifact-text'));
            else {
                body.append(el('div', `来源 Chat · ${owner?.title || row.chat_id}`));
                if (data.quote) body.append(el('blockquote', data.quote, 'artifact-quote'));
            }
            if (!data.available) message('文件已移动或删除');
            if (act) {
                footer.hidden = false;
                if (state.tab === 'artifacts') footer.append(button('移出产物', () => action(row,project?'remove_project':'remove'), 'btn-ghost artifact-remove'));
                if (data.available) footer.append(button(data.reveal ? '显示所在位置' : '打开文件', () => action(row,'open'), 'btn-solid'));
                if (open && data.available && !data.image && typeof data.text !== 'string') await action(row,'open');
            }
        } catch { if (current(token)) message('暂时无法读取文件信息。'); }
    }
    function fileButton(row, fn) {
        const b = button('', fn, 'artifact-file');
        const ext = row.name.includes('.') ? row.name.split('.').pop().toUpperCase() : 'FILE';
        b.append(el('span', ext, 'artifact-format'),el('span',row.name)); return b;
    }
    async function picker() {
        const token = popup('从任务历史加入');
        const seen = new Set();
        async function read(offset) {
            footer.replaceChildren(); footer.hidden = true;
            try {
                const data = await call({view:'artifact_history', ...target(), offset, limit:30});
                if (!current(token)) return;
                for (const row of data.items) {
                    const key = row.chat_id + ':' + row.id;
                    if (seen.has(key)) continue;
                    seen.add(key);
                    const line = el('div', undefined, 'artifact-row');
                    line.append(el('span',row.name),button('加入',()=>action(row,'add'),'btn-ghost')); body.append(line);
                }
                body.querySelector('[data-empty]')?.remove();
                if (!seen.size) {const empty=el('p',data.next == null?'没有可加入的文件':'本页没有文件','muted'); empty.dataset.empty='';body.append(empty);}
                if (data.next != null) {footer.hidden=false;footer.append(button('更早的记录',()=>read(data.next),'btn-ghost'));}
            } catch { if (current(token)) message('暂时无法读取历史。'); }
        }
        await read(0);
    }
    async function load(offset=0) {
        const epoch = ++state.epoch, visible = () => state.epoch === epoch && state.tab === 'artifacts';
        const count = root.querySelector('[data-artifact-count]');
        try {
            const emptyChat = !project && !target().chat_id;
            const data = emptyChat ? {items:[],total:0} : await call({view:'artifacts',...target(),offset,limit:30});
            if (!visible()) return;
            const bar = el('div',undefined,'artifact-tools'), scopes=el('div',undefined,'work-switch');
            for (const [label,value] of [['当前 Chat',false],['整个项目',true]]) {
                const b=button(label,()=>{project=value;void load();}); b.setAttribute('aria-pressed',String(project===value)); scopes.append(b);
            }
            bar.append(scopes);
            if (act && !emptyChat) bar.append(button('＋ 加入产物',picker,'op-btn'));
            const list=el('div',undefined,'work-list');
            for (const row of data.items) {
                const line=el('div',undefined,'artifact-row work-row');
                const more=button('···',()=>details(row),'op-btn');more.setAttribute('aria-label',row.name+' 更多操作');
                line.append(fileButton(row,()=>details(row,true)),more);list.append(line);
            }
            if (!data.items.length) list.append(el('p',emptyChat?'请选择一个 Chat':'暂无产物','muted'));
            if (offset) list.append(button('上一页',()=>load(Math.max(0,offset-30)),'btn-ghost'));
            if (offset+data.items.length<data.total) list.append(button('下一页',()=>load(offset+30),'btn-ghost'));
            content.replaceChildren(bar,list);count.textContent=String(data.total);
        } catch { if (visible()) error(()=>load()); }
    }
    return {load, dismiss, details, reset(){dismiss(); project=false;}};
}
