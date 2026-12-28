export const effortLabels = {auto:'自动', none:'关闭', minimal:'最低', low:'低', medium:'中',
    high:'高', xhigh:'更高', max:'最高', ultra:'极高'};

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
    const editor=el('div',undefined,'chat-editor'), input=el('input'), choices=el('select',undefined,'chat-model-select');
    editor.hidden=true;
    input.setAttribute('aria-label','此会话整理模型');
    input.maxLength=200;
    input.placeholder='选择或输入模型';
    choices.setAttribute('aria-label','此会话整理模型');
    choices.onchange=()=>{
        input.value=choices.value;
        if (!choices.value) {
            choices.hidden=true;
            input.hidden=false;
            input.focus();
        }
        showEfforts(effort.value);
    };
    const effort=el('select'), strength=el('label','思考强度','chat-effort');
    effort.setAttribute('aria-label','此会话思考强度');
    strength.append(effort);
    let models=[], defaultModel;
    function showEfforts(value) {
        const name=input.value.trim();
        const target=models.find(m=>m.model===(name==='codex-default'?defaultModel:name));
        const supported=target?.reasoning_efforts || [];
        effort.replaceChildren();
        for (const [id,label] of Object.entries(effortLabels)) {
            if (id!=='auto' && !supported.includes(id) && (target || id!==value)) continue;
            const option=el('option',label);
            option.value=id;
            effort.append(option);
        }
        effort.value=value;
        if (!effort.value) effort.value='auto';
    }
    input.oninput=()=>showEfforts(effort.value);
    const apply=button('保存到此会话',()=>{
        const model=input.value.trim();
        if (!model) return input.focus();
        submit('model',model,effort.value || 'auto');
    },'chat-apply');
    editor.append(input,choices,strength,apply);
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
        input.value=prefs.model || prefs.effective_model || '';
        models=[]; defaultModel=null;
        strength.hidden=(prefs.source || prefs.default_source)==='responses';
        showEfforts(prefs.reasoning_effort || 'auto');
        choices.replaceChildren();
        choices.hidden=true;
        input.hidden=false;
        input.focus();
        input.select();
        const initial=input.value;
        const token=++generation;
        try {
            if (strength.hidden) return;
            const result=await actions.modelList();
            if (token!==generation) return;
            models=(result.models || []).filter(row=>row?.model);
            defaultModel=result.default_model || models.find(m=>m.is_default)?.model;
            showEfforts(effort.value);
            if (!models.length || input.value!==initial || editor.hidden) return;
            const labels=new Map(models.map(m=>[m.model,m.label || m.model]));
            if (initial && !labels.has(initial)) labels.set(initial,initial==='codex-default'?'Codex 默认模型':initial);
            labels.set('','手动输入模型');
            for (const [id,label] of labels) {
                const option=el('option',label); option.value=id; choices.append(option);
            }
            choices.value=initial;
            const focused=input===input.ownerDocument.activeElement;
            input.hidden=true;
            choices.hidden=false;
            if (focused) choices.focus();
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
        choices.disabled=input.disabled=effort.disabled=edit.disabled=busy;
        backfill.disabled=future.disabled=cancel.disabled=apply.disabled=busy;
        const model=prefs.effective_model==='codex-default'?'Codex 默认模型':prefs.effective_model || '未配置';
        const level=effortLabels[prefs.reasoning_effort];
        const summary=level?model+' · '+level:model;
        modelName.textContent=summary;
        badge.hidden=!!prefs.model;
        edit.title='整理模型'+' · '+summary;
        edit.setAttribute('aria-label','更换整理模型，当前为'+summary);
    }
    return {bar,scope,render,close,choose};
}
