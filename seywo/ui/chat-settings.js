// Keep the editor mounted while receipts poll. Never apply a late response to another chat.
export function chatSettings({el,button,actions,submit}) {
    const bar=el('section',undefined,'chat-settings');
    bar.hidden=true;
    const name=el('strong',undefined,'chat-settings-name');
    const toggle=button('',()=>submit(enabled?'stop':'start'),'chat-toggle');
    const caption=el('span',undefined,'chat-state');
    const modelName=el('span',undefined,'chat-model-name');
    const badge=el('span','默认','chat-default');
    const edit=button('',()=>{
        if (!editor.hidden) return close();
        editor.hidden=false;
        edit.setAttribute('aria-expanded','true');
        load();
    },'chat-model');
    edit.append(modelName,badge);
    edit.setAttribute('aria-expanded','false');
    const editor=el('div',undefined,'chat-editor'), input=el('input'), choices=el('datalist');
    editor.hidden=true;
    input.setAttribute('aria-label','此会话整理模型');
    input.maxLength=200;
    input.placeholder='选择或输入模型';
    choices.id='chat-models'; input.setAttribute('list',choices.id);
    const apply=button('保存',()=>submit('model',input.value.trim()),'chat-apply');
    const reset=button('跟随默认',()=>submit('model',''));
    editor.append(input,choices,apply,reset);
    editor.onkeydown=e=>{
        if(e.isComposing) return;
        if(e.key==='Escape') {close();edit.focus();}
        if(e.key==='Enter' && e.target===input) apply.click();
    };
    const meta=el('div',undefined,'chat-meta');
    meta.append(caption,edit);
    const scope=el('dialog',undefined,'chat-scope');
    const cancel=button('取消',()=>{close();toggle.focus();},'chat-cancel');
    const backfill=button('补齐历史并继续整理',()=>submit('backfill'),'chat-backfill');
    backfill.append(el('span','推荐'));
    const future=button('仅整理今后的对话',()=>submit('future'),'chat-future');
    const heading=el('strong','有未整理的对话');
    heading.id='chat-scope-title';
    scope.setAttribute('aria-labelledby',heading.id);
    scope.append(heading,backfill,future,el('small','跳过的对话以后不会自动补齐。'),cancel);
    scope.addEventListener('cancel',e=>{
        e.preventDefault();
        if (!cancel.disabled) cancel.click();
    });
    bar.append(name,toggle,meta,editor);
    function choose() {
        close();
        scope.showModal();
    }
    function close() {
        if (scope.open) scope.close();
        editor.hidden=true;
        edit.setAttribute('aria-expanded','false');
    }
    let selected='', enabled=false, prefs, generation=0;
    async function load() {
        input.value=prefs.model;
        choices.replaceChildren();
        input.focus();
        input.select();
        const token=++generation;
        try {
            if (prefs.default_source==='responses') return;
            const result=await actions.modelList();
            if (token!==generation) return;
            for (const row of result.models || []) {
                const option=el('option'); option.value=row.model; choices.append(option);
            }
        } catch { /* Manual model entry remains available. */ }
    }
    function render(chat,status,busy=false,title='') {
        prefs=status?.chat_settings;
        bar.hidden=!chat || !prefs || !actions.chatSettings;
        if (bar.hidden && scope.open) close();
        if (chat!==selected) { selected=chat; generation++; close(); }
        if (bar.hidden) return;
        name.textContent=title || '当前对话';
        name.title=name.textContent;
        enabled=prefs.enabled;
        const disabled=status.state==='disabled';
        bar.dataset.enabled=String(enabled && !disabled);
        caption.textContent=disabled?'项目已停用':enabled?'整理已开启':'整理已关闭';
        toggle.title=enabled?'保留记录，已发送的请求可能仍会完成':'开启后持续整理，会产生模型用量';
        toggle.textContent=enabled?'关闭整理':'开始整理';
        toggle.disabled=busy || (!enabled && status.state==='disabled');
        if ((enabled || disabled) && scope.open) close();
        edit.disabled=busy;
        backfill.disabled=future.disabled=cancel.disabled=apply.disabled=reset.disabled=busy;
        const model=prefs.effective_model==='codex-default'?'Codex 默认模型':prefs.effective_model || '未配置';
        modelName.textContent=model;
        badge.hidden=!!prefs.model || prefs.effective_model==='codex-default';
        edit.title='整理模型 · '+model;
        edit.setAttribute('aria-label','更换整理模型，当前为'+model);
    }
    return {bar,scope,render,close,choose};
}
