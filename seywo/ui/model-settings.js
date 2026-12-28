// Standalone provider configuration. The conversation panel does not mount it.
import {effortLabels} from './chat-settings.js';

export function mountModelSettings(root, call, state, actions) {
    const doc = root.ownerDocument;
    const tabs = root.querySelector('[data-tabs]');
    root.insertAdjacentHTML('beforeend', `<dialog closedby="any" id="model-settings" data-settings aria-labelledby="settings-title">
  <div class="dlg-head"><span id="settings-title">默认模型设置</span><button data-close-settings aria-label="关闭默认模型设置">×</button></div>
  <div class="dlg-body" data-settings-body></div><div class="dlg-foot" data-settings-actions hidden></div>
</dialog>
`);
    const settings = root.querySelector('[data-settings]'), settingsBody = root.querySelector('[data-settings-body]');
    const el = (tag, text, cls) => { const n = doc.createElement(tag); if (text !== undefined)
        n.textContent = text; if (cls)
        n.className = cls; return n; };
    const button = (text, fn, cls = '') => { const b = el('button', text, cls); b.type = 'button'; b.onclick = fn; return b; };
    let settingsRequest = 0;
    let pendingModelAction = null;
    const settingsActions = settings.querySelector('[data-settings-actions]');
    function renderSettingsStatus(data) {
        const usageLine = el('div', undefined, 'model-usage');
        const renderUsage = usage => {
            usageLine.replaceChildren();
            for (const [key, label] of [['project', '当前项目'], ['chat', '当前会话']]) {
                const count = usage?.[key];
                const value = count ? `${count.total.toLocaleString('zh-CN')} tokens` : (usage && key === 'chat' ? '未选择 Chat' : '暂不可用');
                const row = el('div');
                row.append(el('span', label), el('strong', value));
                if (count?.unreported) row.append(el('small', `${count.unreported} 次请求未返回用量`));
                usageLine.append(row);
            }
        };
        renderUsage(data.token_usage);
        if (actions.readOnly) {
            const model = data.effective_model || data.model;
            const selection = data.backend === 'codex' && (!model || model === 'codex-default') ? 'Codex 默认模型' : model;
            const values = el('dl', undefined, 'settings-values');
            const row = (label, value) => values.append(el('dt', label), el('dd', value));
            row('模型来源', data.backend === 'codex' ? 'Codex 当前配置' : '自定义模型 API');
            row('模型', selection || '尚未配置');
            if (data.backend === 'codex') row('思考强度', data.reasoning_effort === 'auto' || !data.reasoning_effort ? '自动' : data.reasoning_effort);
            settingsBody.replaceChildren(usageLine, values, el('p', '只读预览', 'muted'));
            return;
        }
        const source = el('select'); source.dataset.modelBackend = '';
        for (const [value, label] of [['codex', '使用 Codex 当前配置'], ['responses', '自定义模型 API']]) {
            const option = el('option', label); option.value = value; source.append(option);
        }
        source.value = data.backend || 'responses';
        const endpoint = el('input'); endpoint.type = 'url'; endpoint.placeholder = 'http://127.0.0.1:4317/openai/v1'; endpoint.value = data.endpoint || ''; endpoint.dataset.modelEndpoint = '';
        const model = el('input'); model.type = 'text'; model.placeholder = '模型名称'; model.value = data.backend === 'codex' ? '' : data.model || ''; model.dataset.modelName = '';
        const key = el('input'); key.type = 'password'; key.autocomplete = 'off'; key.placeholder = data.credential_configured ? '已保存，留空沿用' : 'API KEY'; key.dataset.modelKey = '';
        const form = el('form', undefined, 'model-settings-form');
        form.id = 'seywo-model-form';
        const sourceLabel = el('label', '模型来源'); sourceLabel.append(source);
        const fields = el('div', undefined, 'model-settings-fields'); fields.dataset.apiFields = '';
        for (const [label, input] of [['端点', endpoint], ['模型', model], ['API KEY', key]]) { const l = el('label', label); l.append(input); fields.append(l); }
        const nativeFields = el('div', undefined, 'model-settings-fields');
        const nativeModel = el('select'); nativeModel.dataset.codexModel = '';
        const inherit = el('option', '跟随 Codex 默认模型'); inherit.value = 'codex-default'; nativeModel.append(inherit);
        const savedModel = data.backend === 'codex' && data.model ? data.model : 'codex-default';
        if (savedModel !== 'codex-default') {
            const saved = el('option', savedModel + '（已保存）'); saved.value = savedModel; nativeModel.append(saved);
        }
        nativeModel.value = savedModel;
        const nativeLabel = el('label', '模型'); nativeLabel.append(nativeModel);
        const nativeReasoning = el('select'); nativeReasoning.dataset.codexReasoning = '';
        const reasoningLabel = el('label', '思考强度'); reasoningLabel.append(nativeReasoning);
        const reasoningInfo = el('p', '', 'muted'); reasoningInfo.dataset.reasoningStatus = '';
        const savedEffort = data.backend === 'codex' ? data.reasoning_effort || 'auto' : 'auto';
        let modelRows = [], catalogLoading = false, catalogLoaded = false;
        let defaultModel = savedModel === 'codex-default' ? data.effective_model : null;
        function updateEfforts(resetUnsupported = false) {
            let selected = nativeReasoning.value || savedEffort;
            const targetModel = nativeModel.value === 'codex-default' ? defaultModel : nativeModel.value;
            const target = targetModel ? modelRows.find(row => row.model === targetModel)
                : modelRows.find(row => row.is_default);
            const supported = Object.keys(effortLabels).filter(value => value !== 'auto' && target?.reasoning_efforts?.includes(value));
            let reset = false;
            if (resetUnsupported && selected !== 'auto' && !supported.includes(selected)) {
                selected = 'auto'; reset = true;
            }
            nativeReasoning.replaceChildren();
            for (const value of ['auto', ...supported]) {
                const option = el('option', effortLabels[value]); option.value = value; nativeReasoning.append(option);
            }
            if (selected !== 'auto' && !supported.includes(selected)) {
                const option = el('option', `${effortLabels[selected] || selected}（待确认支持）`);
                option.value = selected; nativeReasoning.append(option);
            }
            nativeReasoning.value = selected;
            reasoningInfo.textContent = reset ? '已切换为自动。'
                : selected !== 'auto' && !supported.includes(selected) ? '当前模型未确认支持此档位。' : '';
        }
        nativeModel.onchange = () => updateEfforts(true);
        nativeReasoning.onchange = () => updateEfforts();
        updateEfforts();
        const catalogStatus = el('p', '', 'muted'); catalogStatus.dataset.modelListStatus = '';
        const refreshModels = button('刷新模型列表', () => void loadModels());
        refreshModels.dataset.modelListRefresh = '';
        refreshModels.hidden = true;
        nativeFields.append(nativeLabel, reasoningLabel, reasoningInfo, catalogStatus, refreshModels);
        async function loadModels() {
            if (!actions.modelList || catalogLoading) return;
            catalogLoading = true; refreshModels.disabled = true;
            catalogStatus.textContent = '正在读取本机 Codex 模型列表…';
            try {
                const result = await actions.modelList();
                if (result.error) { catalogStatus.textContent = result.message || '模型列表暂不可用，可继续测试默认模型。'; return; }
                if (Object.hasOwn(result, 'default_model')) defaultModel = result.default_model;
                modelRows = Array.isArray(result.models) ? result.models.filter(row => row && typeof row.model === 'string') : [];
                const selected = nativeModel.value;
                nativeModel.replaceChildren(inherit);
                const seen = new Set(['codex-default']);
                for (const row of result.models || []) {
                    if (!row || typeof row.model !== 'string' || !row.model || seen.has(row.model)) continue;
                    seen.add(row.model);
                    const option = el('option', row.label && row.label !== row.model ? `${row.label} · ${row.model}` : row.model);
                    option.value = row.model; nativeModel.append(option);
                }
                if (!seen.has(selected)) {
                    const saved = el('option', selected + '（未在当前列表中）'); saved.value = selected; nativeModel.append(saved);
                }
                nativeModel.value = selected;
                catalogLoaded = true; updateEfforts();
                catalogStatus.textContent = seen.size > 1 ? '' : '仅默认模型可用。';
            } catch { catalogStatus.textContent = '读取模型列表失败，请重试；仍可测试默认配置。'; }
            finally { catalogLoading = false; refreshModels.disabled = false; refreshModels.hidden = !catalogStatus.textContent && !reasoningInfo.textContent; }
        }
        const showFields = () => {
            const native = source.value === 'codex';
            fields.hidden = native; nativeFields.hidden = !native;
            if (native && !catalogLoaded) void loadModels();
            endpoint.required = model.required = !native;
        };
        source.onchange = () => { showFields(); login.hidden = accountRefresh.hidden = true; }; showFields();
        const test = button('测试模型', undefined, 'btn-ghost'); test.dataset.modelTest = '';
        const save = button('保存为默认', undefined, 'btn-solid'); save.dataset.modelSave = ''; save.type = 'submit'; save.setAttribute('form', form.id);
        const login = button('连接 Codex 账号', undefined); login.dataset.codexLogin = ''; login.hidden = true;
        const accountRefresh = button('检查授权', undefined); accountRefresh.dataset.codexAccountRefresh = ''; accountRefresh.hidden = true;
        settingsActions.replaceChildren(test, save);
        settingsActions.hidden = false;
        form.append(sourceLabel, nativeFields, fields, login, accountRefresh);
        const status = el('p', data.backend === 'codex'
            ? (data.configured ? '' : '请更新并重新打开 Codex App。')
            : (data.configured ? (data.credential_configured ? '' : '请输入 API Key。') : '尚未配置模型。'), 'muted');
        status.dataset.modelStatus = ''; status.setAttribute('role', 'status');
        settingsBody.replaceChildren(usageLine, form);
        settingsActions.prepend(status);
        const accountAction = async action => {
            login.disabled = accountRefresh.disabled = true;
            try {
                const result = await actions.codexAccount?.(action);
                if (result?.state === 'login_pending') {
                    await actions.openLink?.(result.auth_url);
                    accountRefresh.hidden = false;
                    status.textContent = '请在浏览器中完成 Codex 授权，然后点击“检查授权”。';
                } else if (result?.state === 'ready') {
                    login.hidden = accountRefresh.hidden = true;
                    catalogLoaded = false;
                    await loadModels();
                    status.textContent = 'Codex 账号已连接，可以测试模型。';
                } else status.textContent = result?.message || '尚未完成授权，请在浏览器中完成后重新检查。';
            } catch { status.textContent = '无法连接账号授权服务，请稍后重试。'; }
            finally { login.disabled = accountRefresh.disabled = false; }
        };
        login.onclick = () => accountAction('login');
        accountRefresh.onclick = () => accountAction('status');
        const run = async kind => {
            if (pendingModelAction || !form.reportValidity()) return;
            const native = source.value === 'codex';
            const args = {backend:source.value, endpoint:native ? '' : endpoint.value.trim(),
                model:native ? nativeModel.value : model.value.trim(), api_key:native ? '' : key.value,
                ...(native ? {reasoning_effort:nativeReasoning.value} : {})};
            const controls = [test, save, source, nativeModel, nativeReasoning, endpoint, model, key];
            for (const control of controls) control.disabled = true;
            try {
                status.textContent = kind === 'test' ? '正在测试模型…' : '正在保存…';
                const action = kind === 'test' ? actions.modelTest : actions.modelSave;
                pendingModelAction = Promise.resolve(action(kind === 'test' && !tabs.hidden ? {...args, usage_chat:state.chat || state.currentChat || ''} : args));
                const result = await pendingModelAction;
                if (!result || (kind === 'save' && result.saved !== true)) throw Error('unconfirmed');
                if (kind === 'test') {
                    if (Object.hasOwn(result, 'token_usage')) renderUsage(result.token_usage);
                    login.hidden = accountRefresh.hidden = !(native && result.error === 'codex_auth_required' && actions.codexAccount);
                    const selected = result.model_info?.selected_model;
                    const effort = result.model_info?.reasoning_effort;
                    status.textContent = result.ok ? `连接成功${selected ? ' · ' + selected : ''}${effort ? ' · 思考强度：' + (effortLabels[effort] || effort) : ''}` : (result.message || '连接失败，请检查模型配置或 Codex 登录状态。');
                }
                else { status.textContent = '已更新本机所有项目的默认设置。'; actions.onSaved?.(); key.value = ''; key.placeholder = '已保存，留空沿用'; }
            } catch {
                status.textContent = kind === 'save' ? '保存失败，请核对配置后重试。' : '测试未完成，请检查配置后重试。';
            } finally {
                pendingModelAction = null;
                for (const control of controls) control.disabled = false;
            }
        };
        test.onclick = () => run('test');
        form.onsubmit = event => { event.preventDefault(); void run('save'); };
    }
    async function loadSettings() {
        const request = ++settingsRequest;
        const current = () => settings.open && request === settingsRequest;
        settingsActions.replaceChildren();
        settingsActions.hidden = true;
        settingsBody.replaceChildren(el('p', '正在读取模型设置…', 'muted'));
        if (pendingModelAction) {
            settingsBody.replaceChildren(el('p', '正在等待上一次操作完成…', 'muted'));
            await pendingModelAction.catch(() => {});
            if (!current()) return;
        }
        try {
            const chat = state.chat || state.currentChat;
            const [data, usage] = await Promise.all([actions.modelStatus(), tabs.hidden ? null :
                Promise.resolve().then(() => call({view:'token_usage', ...(chat ? {chat_id:chat} : {})})).catch(() => null)]);
            if (current()) renderSettingsStatus({...data, token_usage:usage});
        } catch {
            if (current()) settingsBody.replaceChildren(el('p', '暂时无法读取模型设置。', 'muted'), button('重新读取', loadSettings, 'btn-ghost'));
        }
    }
    settings.querySelector('[data-close-settings]').onclick = () => settings.close();
    settings.addEventListener('close', () => {
        if (settings.open) return;
        settingsBody.replaceChildren();
        settingsActions.replaceChildren();
    });
    return () => {
        settings.showModal();
        void loadSettings();
    };
}
