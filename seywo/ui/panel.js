import {chatSettings} from './chat-settings.js';
import {evidenceMarkdown} from '../../tools/seywo-ui/evidence-markdown.js';
import {artifactControls} from './artifacts.js';
import {chrome} from './chrome.js';
import {workControls} from './work.js';
import {progressPage} from './progress.js';
/** Project panel controller. Transport is supplied by the MCP Apps entrypoint. */
export async function mountPanel(root, call, initial = {}, actions = {}) {
    const doc = root.ownerDocument;
    const state = { chat: initial.chat_id || '', chats: [], version: null, phase: null, branch: null, offset: 0, epoch: 0, chatEpoch: 0, bootstrapEpoch: 0, data: null, chatPage: null };
    const labels = { open: '进行中', resolved: '已记录结果', active: '进行中', waiting: '等待中', abandoned: '已放弃', added: '新增', updated: '更新', merged: '合并', hidden: '隐藏', removed: '移除' };
    const el = (tag, text, cls) => { const n = doc.createElement(tag); if (text !== undefined)
        n.textContent = text; if (cls)
        n.className = cls; return n; };
    const button = (text, fn, cls = '') => { const b = el('button', text, cls); b.type = 'button'; b.onclick = fn; return b; };
    root.innerHTML = chrome;
    const content = root.querySelector('[data-content]'), notice = root.querySelector('[data-notice]');
    const chatSwitcher = root.querySelector('[data-chat-switcher]');
    const drawer = root.querySelector('[data-drawer]'), detail = root.querySelector('[data-detail]');
    const phaseDialog = root.querySelector('[data-phase-dialog]');
    // The host can move focus outside the panel iframe, beyond its modal backdrop.
    let focusedDialog = null;
    root.addEventListener('focusin', event => {
        focusedDialog = event.target.closest('dialog[open]');
    });
    doc.defaultView.addEventListener('blur', () => {
        if (focusedDialog?.open) focusedDialog.close();
    });
    const recordsBody = phaseDialog.querySelector('[data-records]');
    let recordsEpoch = 0;
    root.querySelector('[data-close-phase]').onclick = () => phaseDialog.close();
    root.querySelector('[data-close]').onclick = () => drawer.close();
    function dismissReaders() {
        if (drawer.open) drawer.close();
        if (phaseDialog.open) phaseDialog.close();
    }
    const settings = root.querySelector('[data-settings]'), settingsBody = root.querySelector('[data-settings-body]');
    const tabs = root.querySelector('[data-tabs]'), exportButton = root.querySelector('[data-export]');
    const work = workControls({root, el, button, call, showNode, state, edit:actions.editContinuation, reload:() => loadView(true)});
    const artifacts = artifactControls({root, content, el, button, call, act:actions.artifactAction, state, error});
    const tabButtons = tabs.querySelectorAll('[data-tab]');
    const setTab = active => tabButtons.forEach(b => {
        b.setAttribute('aria-pressed', String(b.dataset.tab === active));
        b.setAttribute('aria-selected', String(b.dataset.tab === active));
    });
    const chatTrigger = root.querySelector('[data-open-chats]');
    chatTrigger.onclick = () => chatSwitcher.showModal();
    for (const control of chatSwitcher.querySelectorAll('[data-close-chats]')) control.onclick = () => chatSwitcher.close();
    function selectTab(tab) {
        work.dismiss(); artifacts.dismiss();
        exportButton.hidden = tab === 'artifacts';
        state.tab = tab;
        if (tab!=='chat') controls.render('',null);
        dismissReaders();
        setTab(tab);
        if (chatSwitcher.open) chatSwitcher.close();
        if (tab === 'chat') return selectChat(state.chat);
        if (tab === 'artifacts') {clearNotice(); empty('正在读取产物…'); return artifacts.load();}
        clearNotice(); empty('正在读取项目进展…');
        return loadWork();
    }
    const goalDisclosure = new Map();
    async function loadWork() {
        const token = ++state.epoch;
        try {
            const data = await call({view:'work'});
            if (token !== state.epoch) return;
            const legacy = work.workPage(data);
            const page = data.progress ? progressPage(data, legacy, {el, button, showNode, goalDisclosure, showFile:artifacts.details, actions, reload:loadWork}) : legacy;
            content.replaceChildren(page);
            root.querySelector('[data-work-count]').textContent = String(data.progress?.work_goals?.length || data.progress?.nodes.length || data.rows.length);
            clearNotice();
        } catch { if (token === state.epoch) error(loadWork); }
    }
    for (const b of tabButtons) b.onclick = () => selectTab(b.dataset.tab);
    exportButton.onclick = () => work.openReport(state.tab === 'chat');
    let settingsRequest = 0;
    let pendingModelAction = null;
    const settingsTrigger = root.querySelector('[data-open-settings]');
    const settingsActions = settings.querySelector('[data-settings-actions]');
    const clearNotice = () => notice.replaceChildren();
    function error(retry) { notice.replaceChildren(el('p', '暂时无法读取这部分记录。你可以重试。')); const b = button('重试', retry); b.dataset.retry = ''; notice.append(b); }
    // Maintenance has its own lifecycle: a failed update must never replace a published view.
    const maintenanceBox = root.querySelector('[data-maintenance]');
    const controls=chatSettings({el,button,actions,submit:configureChat});
    maintenanceBox.before(controls.bar,controls.scope);
    const maintenanceLabels = {idle: '暂时无需整理', queued: '等待整理', running: '正在整理', done: '整理完成', partial: '整理部分完成', failed: '整理失败', blocked: '整理暂受阻', interrupted: '整理已中断', disabled: '自动整理已停用'};
    let maintenanceTarget = '', maintenanceStatus = null, maintenanceGeneration = 0, maintenanceRead = 0;
    let maintenanceTimer, maintenanceUntil = 0, maintenanceSubmitting = false, maintenanceProblem = '';
    let maintenanceCompletionReloaded = false;
    const maintenanceActive = () => ['queued', 'running'].includes(maintenanceStatus?.state) || Boolean(maintenanceStatus?.waiting_for_turn);
    const storageFailed = () => maintenanceStatus?.storage?.state === 'failed';
    const maintenanceVisible = () => storageFailed() || Boolean(maintenanceProblem) || ['queued', 'running', 'failed', 'partial', 'blocked', 'interrupted'].includes(maintenanceStatus?.state);
    function clearMaintenanceTimer() {
        clearTimeout(maintenanceTimer); maintenanceTimer = undefined;
    }
    function resetMaintenance() {
        clearMaintenanceTimer(); maintenanceGeneration++; maintenanceRead++;
        maintenanceTarget = ''; maintenanceStatus = null; maintenanceSubmitting = false;
        maintenanceProblem = ''; maintenanceUntil = 0; maintenanceCompletionReloaded = false;
        root.querySelector('[data-sync]').textContent = '';
        controls.render('',null);
        maintenanceBox.hidden = true; maintenanceBox.replaceChildren();
        maintenanceBox.removeAttribute('aria-busy');
    }
    function renderEmptyMainline() {
        const status = maintenanceTarget === state.chat ? maintenanceStatus : null;
        if (!status?.waiting_for_turn && ['failed', 'partial', 'blocked', 'interrupted'].includes(status?.state)) {
            empty('主线整理失败', '这段对话还没有发布主线。失败原因和重试入口见上方整理状态，原始对话仍可搜索读取。');
        } else {
            empty('这段对话还没有发布主线', '原始对话可通过 Seywo 搜索读取；主线将在整理后显示。');
        }
    }
    async function configureChat(action,model='') {
        if (maintenanceSubmitting || !maintenanceTarget) return;
        const generation=maintenanceGeneration, chat=maintenanceTarget;
        clearMaintenanceTimer(); maintenanceRead++;
        maintenanceSubmitting=true; maintenanceProblem=''; renderMaintenance();
        try {
            const result=await actions.chatSettings({chat_id:chat,action,model});
            if (generation!==maintenanceGeneration) return;
            maintenanceSubmitting=false;
            maintenanceUntil=Date.now()+300000;
            controls.close();
            await acceptMaintenance(result.maintenance,generation,action==='stop');
            if (result.choice_required && generation===maintenanceGeneration) controls.choose();
        } catch {
            if (generation!==maintenanceGeneration) return;
            maintenanceSubmitting=false;
            if (controls.scope.open) controls.close();
            maintenanceProblem='未能更新此会话，请刷新状态后重试。';
            renderMaintenance(); scheduleMaintenance();
        }
    }
    function renderMaintenance() {
        controls.render(state.tab==='chat'?maintenanceTarget:'',maintenanceStatus,maintenanceSubmitting,
            state.chats.find(c=>c.chat_id===maintenanceTarget)?.title);
        const inProgress = maintenanceActive();
        root.querySelector('[data-sync]').textContent = maintenanceProblem || storageFailed() ? '状态异常' : inProgress || (maintenanceStatus?.chat_settings && ['idle','disabled'].includes(maintenanceStatus.state)) ? '' : (maintenanceStatus?.title || maintenanceLabels[maintenanceStatus?.state] || '');
        if (!maintenanceVisible()) {
            maintenanceBox.hidden = true;
            maintenanceBox.replaceChildren();
            maintenanceBox.removeAttribute('data-state');
            maintenanceBox.removeAttribute('aria-busy');
            return;
        }
        if (state.tab === 'chat' && state.data && !state.data.version) renderEmptyMainline();
        maintenanceBox.hidden = false; maintenanceBox.replaceChildren();
        maintenanceBox.dataset.state = maintenanceStatus?.state || 'unavailable';
        maintenanceBox.setAttribute('aria-busy', String(maintenanceSubmitting));
        const statusState = maintenanceStatus?.state || 'unavailable';
        maintenanceBox.classList.toggle('is-progress', inProgress);
        const mark = el('span', inProgress ? '' : ['failed', 'partial', 'blocked', 'interrupted'].includes(statusState) ? '!' : '…', 'maintenance-mark');
        mark.setAttribute('aria-hidden', 'true');
        maintenanceBox.append(mark);
        const copy = el('div', undefined, 'maintenance-copy');
        if (!state.chat) copy.append(el('small', '当前对话', 'muted'));
        const onlyStorage = storageFailed() && !['queued', 'running', 'failed', 'partial', 'blocked', 'interrupted'].includes(statusState);
        copy.append(el('span', onlyStorage ? '存储回收暂未完成' : maintenanceStatus?.title || maintenanceLabels[maintenanceStatus?.state] || '整理状态暂不可用'));
        if (storageFailed()) copy.append(el('small', '已发布主线正常可用；存储回收会在下次整理完成后重试。'));
        if (maintenanceStatus?.message) copy.append(el('small', maintenanceStatus.message));
        if (!inProgress && (maintenanceStatus?.stale_view || ['failed', 'partial', 'blocked', 'interrupted'].includes(statusState)))
            copy.append(el('small', '整理成功后会更新主线。'));
        if (maintenanceProblem) copy.append(el('small', maintenanceProblem));
        maintenanceBox.append(copy);
        if (maintenanceStatus?.retryable && maintenanceStatus.chat_settings?.enabled!==false && actions.maintenanceRetry) {
            const retry = button(maintenanceSubmitting ? '正在提交…' : maintenanceStatus.waiting_for_turn ? '检查新进展' : '重试整理', retryMaintenance, 'more');
            retry.dataset.maintenanceRetry = ''; retry.disabled = maintenanceSubmitting;
            maintenanceBox.append(retry);
        }
        if (maintenanceProblem || (maintenanceActive() && Date.now() >= maintenanceUntil)) {
            const refresh = button('刷新状态', () => {
                maintenanceUntil = Date.now() + 300000;
                return readMaintenance();
            }, 'more');
            refresh.dataset.maintenanceRefresh = ''; refresh.disabled = maintenanceSubmitting;
            maintenanceBox.append(refresh);
        }
    }
    function scheduleMaintenance() {
        clearMaintenanceTimer();
        if (!maintenanceTarget || doc.hidden || maintenanceSubmitting || (!maintenanceActive() && maintenanceStatus)) return;
        if (Date.now() >= maintenanceUntil) { renderMaintenance(); return; }
        const generation = maintenanceGeneration;
        maintenanceTimer = setTimeout(() => {
            maintenanceTimer = undefined;
            if (generation !== maintenanceGeneration || doc.hidden) return;
            if (Date.now() >= maintenanceUntil) { renderMaintenance(); return; }
            void readMaintenance();
        }, 4000);
        // Node's tests should not wait on a background UI poll.
        maintenanceTimer.unref?.();
    }
    async function acceptMaintenance(data, generation, stopping=false) {
        if (!data || data.chat_id !== maintenanceTarget || !Object.hasOwn(maintenanceLabels, data.state))
            throw Error('maintenance_unavailable');
        // Closing stops scheduling. A publication can win the race with the stop receipt.
        const completed = maintenanceActive() && data.state === 'done';
        const newer = data.chat_settings?.enabled === false && data.published_version > (state.version ?? 0)
            && (state.chat ? !!state.data : stopping || maintenanceActive());
        maintenanceStatus = data; maintenanceProblem = '';
        renderMaintenance(); scheduleMaintenance();
        if ((completed || newer) && generation === maintenanceGeneration) {
            maintenanceCompletionReloaded = true;
            if (state.tab === 'artifacts') await artifacts.load();
            else if (state.tab === 'work') await loadWork();
            else if (state.chat) await loadView(true);
            else await bootstrap(); // The exact host Chat may now have been imported.
        }
    }
    async function readMaintenance() {
        if (!maintenanceTarget || maintenanceSubmitting || doc.hidden) return;
        clearMaintenanceTimer();
        const generation = maintenanceGeneration, request = ++maintenanceRead, chat = maintenanceTarget;
        try {
            const data = await call({view: 'maintenance', chat_id: chat});
            if (generation !== maintenanceGeneration || request !== maintenanceRead) return;
            await acceptMaintenance(data, generation);
        } catch {
            if (generation !== maintenanceGeneration || request !== maintenanceRead) return;
            maintenanceProblem = '暂时无法读取整理状态。可以刷新状态重试。';
            renderMaintenance();
        }
    }
    async function retryMaintenance() {
        if (!maintenanceTarget || maintenanceSubmitting || !actions.maintenanceRetry) return;
        clearMaintenanceTimer(); maintenanceRead++;
        const generation = maintenanceGeneration, chat = maintenanceTarget;
        maintenanceSubmitting = true; maintenanceProblem = ''; renderMaintenance();
        try {
            const result = await actions.maintenanceRetry(chat);
            if (generation !== maintenanceGeneration) return;
            maintenanceSubmitting = false; maintenanceUntil = Date.now() + 300000;
            await acceptMaintenance(result?.maintenance, generation);
        } catch {
            if (generation !== maintenanceGeneration) return;
            maintenanceSubmitting = false;
            maintenanceProblem = '未能提交重试，请稍后再试。'; renderMaintenance();
        }
    }
    async function startMaintenance(chat) {
        resetMaintenance(); maintenanceTarget = chat;
        maintenanceUntil = Date.now() + 300000;
        await readMaintenance();
    }
    doc.addEventListener('visibilitychange', () => {
        clearMaintenanceTimer(); maintenanceRead++;
        if (!doc.hidden) scheduleMaintenance();
    });
    function renderSettingsStatus(data) {
        const usageLine = el('div', undefined, 'model-usage');
        const renderUsage = usage => {
            usageLine.replaceChildren();
            for (const [key, label] of [['project', '当前项目'], ['chat', '当前 Chat']]) {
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
        const effortLabels = {auto:'自动', none:'关闭', minimal:'最低', low:'低', medium:'中',
            high:'高', xhigh:'更高', max:'最高', ultra:'极高'};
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
        const save = button('保存到所有项目', undefined, 'btn-solid'); save.dataset.modelSave = ''; save.type = 'submit'; save.setAttribute('form', form.id);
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
                else { status.textContent = '已更新本机所有项目的默认模型。单独设置的会话不受影响。'; void readMaintenance(); key.value = ''; key.placeholder = '已保存，留空沿用'; }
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
    function empty(text, subtitle = '') { content.replaceChildren(el('div', text, 'empty')); if (subtitle)
        content.append(el('p', subtitle, 'muted center')); }
    function nodeButton(item, cls = 'node') {
        const b = button('', () => showNode(item.object_id), cls);
        b.dataset.node = item.object_id;
        b.append(el('span', item.title || '未命名节点', 'node-title'));
        const meta = el('span', undefined, 'node-meta');
        meta.append(el('span', labels[item.status] || '记录', 'status ' + (item.status === 'resolved' ? 'done' : '')), el('span', `${item.evidence_count ?? 0} 处来源 ↗`));
        b.append(meta);
        return b;
    }
    function chatNode(item, cls, title = item.title) {
        if (!item.object_id) return el('span', title, cls);
        const b = button(title, () => showNode(item.object_id), cls);
        b.dataset.node = item.object_id;
        b.title = `查看来源与详情 · ${item.title}`;
        return b;
    }
    function renderQueue(data, now) {
        const fallback = [...(data.next_steps || []), ...(data.open_questions || [])];
        const queue = data.queue ?? [...new Map(fallback.map(i => [i.id, {...i, resolved:i.status === 'resolved'}])).values()];
        const questions = new Set((data.open_questions || []).map(i => i.id));
        const primary = queue.find(i => !i.resolved && !questions.has(i.id));
        if (!queue.length || queue.every(i => i.resolved)) now.append(el('div', queue.length ? '当前会话待办已全部闭环' : '当前会话暂无待办', 'queue-done-banner'));
        if (!queue.length) return;
        const list = el('div', undefined, 'queue-list');
        const feedback = el('div'); feedback.setAttribute('role', 'status');
        const chat = state.chat, epoch = state.chatEpoch;
        const current = () => state.chat === chat && state.chatEpoch === epoch && state.tab === 'chat';
        async function toggle(item) {
            for (const b of list.querySelectorAll('[data-chk]')) b.disabled = true;
            let failed = false;
            try {
                const result = await actions.toggleQueue({chat_id:chat, item_id:item.id, resolved:!item.resolved,
                    base_version:data.version, override_revision:data.override_revision});
                if (result?.error || result?.isError) throw Error('queue_write_failed');
            } catch { failed = true; }
            if (!current()) return;
            await loadView(true);
            if (failed && current()) {
                notice.append(el('p','未能确认队列更改，请核对当前状态后重试。'));
            }
        }
        const draft = chat === state.currentChat && actions.fillComposer;
        const transfer = draft || actions.copyTask;
        async function fill(item, b) {
            b.disabled = true;
            try {
                await transfer(item.title);
                feedback.textContent = draft ? '已填入当前对话草稿' : '已复制到剪贴板';
            } catch {
                feedback.textContent = draft ? '未能确认草稿已填入，请检查输入框。' : '未能复制待办。';
            } finally { b.disabled = false; }
        }
        for (const item of queue) {
            const block = el('div', undefined, 'queue-item' + (item === primary ? ' is-primary' : '') + (item.resolved ? ' is-done' : ''));
            const row = el('div', undefined, 'queue-row'), main = el('div', undefined, 'queue-main');
            const check = button('', () => toggle(item), 'chk');
            check.dataset.chk = item.id; check.disabled = !actions.toggleQueue || !Number.isInteger(data.override_revision);
            check.setAttribute('aria-pressed', String(item.resolved));
            check.setAttribute('aria-label', `${item.resolved ? '恢复未完成' : '标为已完成'} · ${item.title}`);
            if (item === primary) main.append(el('div', '下一步', 'queue-kicker'));
            else if (questions.has(item.id)) main.append(el('div', '待解决', 'queue-kicker'));
            main.append(chatNode(item, 'queue-title'));
            if (item.note && !item.resolved) main.append(el('div', item.note, 'queue-sub'));
            row.append(check, main);
            if (item === primary && transfer) {
                const go = button(draft ? '↗' : '复制', () => fill(item, go), 'queue-go'); go.dataset.fill = item.id;
                go.title = draft ? '填入当前对话草稿' : '复制到剪贴板';
                go.setAttribute('aria-label', go.title); row.append(go);
            }
            block.append(row); list.append(block);
        }
        now.append(list, feedback);
    }
    function chatStep(phase, details, active) {
        const step = el('details', undefined, 'step' + (active ? ' is-active' : ''));
        const summary = el('summary'), body = el('div', undefined, 'step-body'), top = el('div', undefined, 'step-top');
        const date = Number.isFinite(details.time) ? new Date(details.time * 1000) : null;
        const stamp = date ? date.toLocaleString('zh-CN', {year:'numeric', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit'}) : '';
        top.append(el('span', phase.title, 'step-title'), el('span', [stamp, active ? '当前' : ''].filter(Boolean).join(' · '), 'time-stamp'));
        body.append(top);
        if (details.summary) body.append(el('div', details.summary, 'step-sub'));
        if (details.rule) {
            const rule = el('div', undefined, 'rule-line');
            rule.append(el('span', '约定', 'rule-pill'), el('span', details.rule.title)); body.append(rule);
        }
        const chev = el('span', '›', 'chev'); chev.setAttribute('aria-hidden', 'true'); summary.append(body, chev);
        const evidence = el('div', undefined, 'evidence-line');
        const refs = [...(details.evidence || [])];
        if (details.rule && !refs.some(i => i.id === details.rule.id)) refs.push(details.rule);
        for (const item of refs) {
            if (evidence.childNodes.length) evidence.append(el('span', '·', 'ev-sep'));
            evidence.append(chatNode(item, 'ev-chip'));
        }
        step.append(summary);
        if (refs.length) {
            evidence.setAttribute('role', 'group');
            evidence.setAttribute('aria-label', '阶段要点');
            step.append(evidence);
        }
        const actions = el('div', undefined, 'phase-actions');
        const records = button('查看阶段明细', () => openRecords(phase.id), 'phase-link');
        records.dataset.phase = phase.id;
        records.setAttribute('aria-haspopup', 'dialog');
        actions.append(records);
        step.append(actions);
        return step;
    }
    function chatBranches(phase, branches) {
        const group = el('div'), boxes = el('div'); boxes.hidden = true;
        const label = () => `${boxes.hidden ? '▸ 展开' : '▾ 收起'} ${branches.length} 条支线`;
        const toggle = button(label(), () => {
            boxes.hidden = !boxes.hidden; toggle.textContent = label(); toggle.setAttribute('aria-expanded', String(!boxes.hidden));
        }, 'branch-btn'); toggle.setAttribute('aria-expanded', 'false');
        for (const branch of branches) {
            const box = el('div', undefined, 'branch-box');
            const b = button(branch.title, () => openRecords(phase.id, branch.id), 'branch-title'); b.dataset.branch = branch.id;
            box.append(b);
            if (branch.goal) box.append(el('div', branch.goal, 'branch-note'));
            if (branch.resolve_when) box.append(el('div', `结束条件 · ${branch.resolve_when}`, 'branch-note'));
            boxes.append(box);
        }
        group.append(toggle, boxes); return group;
    }
    function renderMainline(data) {
        const now = el('section', undefined, 'now-section');
        const goal = el('div', undefined, 'goal-line'), text = el('div', undefined, 'goal-text');
        for (const item of data.goals || []) {
            if (text.childNodes.length) text.append(' · ');
            text.append(chatNode(item, 'goal-link'));
        }
        if (!text.childNodes.length) text.textContent = '尚未记录目标';
        goal.append(el('span','目标','micro-label'), text); now.append(goal); renderQueue(data, now);
        const section = el('section'), heading = el('div', undefined, 'sec-head'), phases = data.phases || [];
        heading.append(el('span', '对话主线', 'sec-title'), el('span', `${phases.length} 阶段`, 'sec-meta'));
        const spine = el('div', undefined, 'spine mainline'), hidden = Math.max(0, phases.length - 3);
        const byPhase = new Map();
        for (const branch of data.branches || []) {
            if (!byPhase.has(branch.phase_id)) byPhase.set(branch.phase_id, []);
            byPhase.get(branch.phase_id).push(branch);
        }
        function draw(expanded) {
            spine.replaceChildren();
            if (hidden) {
                const fold = button('', () => draw(!expanded), 'fold-btn'); fold.id = 'btn-fold';
                fold.append(el('span', `${expanded ? '收起' : '展开'}更早的 ${hidden} 个阶段`), el('span', expanded ? '↑' : '↓'));
                fold.setAttribute('aria-expanded', String(expanded)); spine.append(fold);
            }
            for (const phase of phases.slice(expanded ? 0 : hidden)) {
                spine.append(chatStep(phase, data.phase_details?.[phase.id] || {}, data.focus?.phase_id === phase.id));
                if (byPhase.has(phase.id)) spine.append(chatBranches(phase, byPhase.get(phase.id)));
            }
            if (!phases.length) spine.append(el('p', '暂无阶段记录', 'muted'));
        }
        draw(false);
        section.append(heading, spine, work.memoryDrawer(data)); content.replaceChildren(now, section);
    }
    async function openRecords(phase, branch = null) {
        state.phase = phase; state.branch = branch; state.offset = 0;
        phaseDialog.querySelector('#phase-dialog-title').textContent = branch
            ? state.data.branches.find(item => item.id === branch)?.title || '支线明细' : '阶段明细';
        if (!phaseDialog.open) phaseDialog.showModal();
        await loadRecords();
    }
    async function loadRecords() {
        if (!state.chat || !phaseDialog.open) return;
        const box = recordsBody;
        const token = ++recordsEpoch;
        const current = () => token === recordsEpoch && phaseDialog.open;
        box.setAttribute('aria-busy', 'true');
        box.replaceChildren(el('p', '正在读取阶段明细…', 'muted'));
        try {
            const data = await call({ view: 'narrative', chat_id: state.chat, version: state.version,
                phase_id: state.phase, branch_id: state.branch, offset: state.offset, limit: 20 });
            if (!current()) return;
            if (data.error) throw Error('records_unavailable');
            box.replaceChildren();
            for (const item of data.results) box.append(nodeButton(item));
            if (!data.results.length) box.append(el('p', '此处还没有节点', 'muted'));
            if (state.offset || data.retrieval?.has_more) {
                const row = el('div', undefined, 'pagination');
                const prev = button('上一页', () => { state.offset = Math.max(0, state.offset - 20); loadRecords(); });
                prev.disabled = state.offset === 0;
                const next = button('下一页', () => { state.offset = data.retrieval.next_offset; loadRecords(); });
                next.disabled = !data.retrieval?.has_more;
                row.append(prev, el('span', `第 ${Math.floor(state.offset / 20) + 1} 页`, 'muted'), next);
                box.append(row);
            }
        } catch {
            if (current()) {
                box.replaceChildren(el('p', '暂时无法读取阶段明细。', 'muted'));
                box.append(button('重试', loadRecords, 'more'));
            }
        } finally {
            if (current()) box.removeAttribute('aria-busy');
        }
    }
    async function showNode(objectId, chat = state.chat, pinned = null) {
        const token = ++state.drawerEpoch;
        if (!drawer.open) drawer.showModal();
        const current = () => token === state.drawerEpoch && drawer.open;
        detail.replaceChildren(el('p', '正在定位来源…', 'muted'));
        try {
            const data = pinned ? {results:[{item:pinned}]} : await call({ view: 'node', object_id: objectId });
            if (!current())
                return;
            const node = data.results?.[0]?.item;
            if (!node)
                throw Error('not_found');
            detail.replaceChildren(el('h2', node.title || '记录'));
            if (node.content && node.content !== node.title)
                detail.append(el('p', node.content, 'node-content'));
            const refs = node.evidence || [];
            if (!refs.length)
                detail.append(el('p', '此节点暂未关联可读取来源。', 'muted'));
            for (const [index, ref] of refs.slice(0, 12).entries()) {
                const section = el('details', undefined, 'source-section');
                section.open = index === 0;
                section.append(el('summary', `来源 ${index + 1}`));
                const box = el('blockquote');
                section.append(box);
                detail.append(section);
                let loaded = false, loading = false, next = ref.start, excerpt = '';
                async function readPart() {
                    if (loading || !current())
                        return;
                    loading = true;
                    box.replaceChildren(el('p', '正在读取原文…', 'muted'));
                    try {
                        const source = await call({ view: 'source', chat_id: chat, event_id: ref.event_id, snapshot_id: ref.snapshot_id, start: next, end: Math.min(ref.end, next + 4000) });
                        if (!current())
                            return;
                        if (source.error || typeof source.text !== 'string')
                            throw Error('source_unavailable');
                        loaded = true;
                        excerpt += source.text;
                        box.replaceChildren(evidenceMarkdown(doc, excerpt));
                        if (source.source_current === false)
                            box.append(el('small', '历史快照 · 当前来源可能已变化', 'muted'));
                        if (source.next_start != null && source.next_start < ref.end && source.next_start > next) {
                            next = source.next_start;
                            box.append(button('继续读取', readPart, 'more'));
                        }
                    }
                    catch {
                        if (current()) {
                            box.replaceChildren(el('p', '这处原文暂时无法读取。'));
                            box.append(button('重试', readPart, 'more'));
                        }
                    }
                    finally {
                        loading = false;
                    }
                }
                section.ontoggle = () => { if (section.open && !loaded)
                    readPart(); };
                if (section.open)
                    readPart();
            }
            if (refs.length > 12)
                detail.append(el('p', `另有 ${refs.length - 12} 处来源，可通过 Seywo 来源工具继续定位。`, 'muted'));
        }
        catch {
            if (current())
                detail.replaceChildren(el('p', '暂时无法读取这个节点的来源。'));
        }
    }
    state.drawerEpoch = 0;
    async function loadView(preserve = false) {
        if (!state.chat) return;
        const token = ++state.epoch;
        clearNotice();
        content.setAttribute('aria-busy', 'true');
        try {
            const data = await call({ view: 'mainline', chat_id: state.chat });
            if (token !== state.epoch) return;
            if (data.error) throw Error('mainline_unavailable');
            if (state.version !== data.version) dismissReaders();
            state.version = data.version;
            state.data = data;
            root.querySelector('[data-phase-count]').textContent = String(data.phases?.length ?? 0);
            root.querySelector('[data-compacts]').textContent = Number.isInteger(data.compact_count) ? `已记录 ${data.compact_count} 次压缩` : '';
            if (!data.version) {
                renderEmptyMainline();
                return;
            }
            renderMainline(data);
        } catch {
            if (token === state.epoch) {
                if (!preserve || !state.data?.version) empty('主线暂时不可用');
                error(() => loadView(preserve));
            }
        } finally {
            if (token === state.epoch) content.removeAttribute('aria-busy');
        }
    }
    async function switchChat(chat) {
        if (state.tab !== 'artifacts') return selectChat(chat);
        artifacts.reset();
        resetMaintenance();
        state.chat = chat;
        state.data = null;
        state.version = null;
        state.chatEpoch++;
        chatSwitcher.close();
        populateChats();
        for (const key of ['phase-count','compacts','artifact-count']) root.querySelector(`[data-${key}]`).textContent = '';
        await Promise.all([artifacts.load(), startMaintenance(chat)]);
    }
    function populateChats() {
        const list = root.querySelector('[data-chat-list]');
        list.replaceChildren();
        const chats = [...state.chats];
        if (state.currentChat && !chats.some(c=>c.chat_id===state.currentChat))
            chats.unshift({chat_id:state.currentChat,title:'当前对话',unpublished:!state.currentImported});
        if (state.chat && !chats.some(c => c.chat_id === state.chat)) chats.unshift({chat_id:state.chat, title:'指定对话'});
        for (const chat of chats) {
            const active = chat.chat_id === state.chat;
            const row = button('', () => chat.unpublished ? selectChat('') : switchChat(chat.chat_id), 'conv-opt' + (active ? ' active' : ''));
            row.dataset.chatId = chat.chat_id;
            row.setAttribute('aria-pressed', String(active));
            row.append(el('span',chat.title || '未命名对话'));
            if (active) row.append(el('small','当前'));
            list.append(row);
        }
        if (!chats.length) list.append(el('p','暂无已收录的对话','muted'));
        root.querySelector('[data-more-chats]').hidden = !state.chatPage?.has_more;
    }
    async function loadMoreChats() {
        const token = state.bootstrapEpoch, b = root.querySelector('[data-more-chats]');
        b.disabled = true;
        clearNotice();
        try {
            const data = await call({ view: 'chats', offset: state.chatPage.next_offset, limit: 20 });
            if (token !== state.bootstrapEpoch)
                return;
            if (data.error)
                throw Error('chats_unavailable');
            const ids = new Set(state.chats.map(c => c.chat_id));
            state.chats.push(...data.results.filter(c => !ids.has(c.chat_id)));
            state.chatPage = data.retrieval;
            populateChats();
        }
        catch {
            if (token === state.bootstrapEpoch)
                error(loadMoreChats);
        }
        finally {
            if (token === state.bootstrapEpoch)
                b.disabled = false;
        }
    }
    async function selectChat(chat) {
        artifacts.dismiss(); exportButton.hidden = false;
        state.tab = 'chat';
        setTab('chat');
        work.dismiss(); resetMaintenance();
        state.chat = chat;
        state.version = null; state.phase = null; state.branch = null; state.offset = 0;
        state.data = null;
        if (chatSwitcher.open) chatSwitcher.close();
        root.querySelector('[data-compacts]').textContent = '';
        root.querySelector('[data-phase-count]').textContent = '';
        root.querySelector('[data-artifact-count]').textContent = '';
        dismissReaders();
        state.chatEpoch++; state.epoch++;
        content.removeAttribute('aria-busy'); clearNotice(); populateChats();
        if (!chat) {
            empty('选择一个 Chat', '选择对话，查看主线与当前重点。');
            await startMaintenance(state.currentChat || ''); return;
        }
        empty('正在读取主线…');
        const chatToken = state.chatEpoch;
        await Promise.all([startMaintenance(chat), loadView()]);
        if (chatToken !== state.chatEpoch || maintenanceCompletionReloaded) return;
        if (maintenanceStatus?.state !== 'done' && !(maintenanceStatus?.published_version > (state.data?.version ?? 0))) return;
        const publishedVersion = maintenanceStatus.published_version;
        // The first status read can observe completion after the parallel view
        // read captured an older version. Legacy receipts need one bounded reload.
        if (!Number.isInteger(publishedVersion) || (state.data?.version ?? 0) < publishedVersion) {
            maintenanceCompletionReloaded = true;
            if (state.tab === 'chat') await loadView(true);
        }
    }
    root.querySelector('[data-more-chats]').onclick = loadMoreChats;
    async function bootstrap() {
        resetMaintenance();
        root.querySelector('[data-more-chats]').disabled = false;
        const token = ++state.bootstrapEpoch;
        state.epoch++;
        state.chatEpoch++;
        dismissReaders();
        clearNotice();
        try {
            const data = await call({ view: 'chats', offset: 0, limit: 20 });
            if (token !== state.bootstrapEpoch)
                return;
            if (data.error)
                throw Error('chats_unavailable');
            state.currentChat = data.current_chat_id || state.currentChat || '';
            state.currentImported = state.currentChat && (data.default_chat_id===state.currentChat ||
                data.results.some(chat => chat.chat_id === state.currentChat));
            if (!state.chat) {
                state.chat = data.default_chat_id || (state.currentImported ? state.currentChat : '');
            }
            state.chats = data.results;
            state.chatPage = data.retrieval;
            populateChats();
            root.querySelector('[data-project]').textContent = data.project_name || '项目记忆';
            tabs.hidden = false; exportButton.hidden = false; chatTrigger.hidden = false;
            if (['work','artifacts'].includes(state.tab)) {
                await Promise.all([selectTab(state.tab), startMaintenance(state.chat || state.currentChat || '')]);
                return;
            }
            if (!state.chat && data.current_chat_id) {
                empty('当前对话尚未收录', '整理当前对话后会在这里显示。也可以从上方查看项目中的其他对话。');
                await startMaintenance(data.current_chat_id);
                return;
            }
            await selectChat(state.chat);
        }
        catch {
            if (token === state.bootstrapEpoch)
                error(bootstrap);
        }
    }
    function initializationError(info) {
        root.querySelector('[data-project]').textContent=info.project_name || '项目记忆';
        empty('项目记忆暂时无法启用', info.error || '无法初始化当前项目，请重试。');
        const retry=button('重试',()=>reopen());retry.dataset.retry='';content.append(retry);
    }
    async function reopen(initialize=false) {
        resetMaintenance();
        const token=++state.bootstrapEpoch;
        clearNotice();empty('正在初始化项目记忆');
        try {
            if(initialize)await actions.initializeProject();
            if(token!==state.bootstrapEpoch)return;
            const info=await actions.openCurrent();
            if(token!==state.bootstrapEpoch)return;
            await open(info);
        } catch (error) {
            if(token===state.bootstrapEpoch)initializationError({error:error.initializationCause || '无法连接到项目初始化服务，请重试。'});
        }
    }
    function projectPicker(){
        empty('暂时无法定位当前对话','重新读取当前对话的项目信息后，会自动显示主线。');
        if(actions.openCurrent)content.append(button('重新读取当前对话',async()=>{
            clearNotice();try{await open(await actions.openCurrent());}catch{error(projectPicker);}
        }));
        const fallback=el('details',undefined,'project-fallback');
        fallback.append(el('summary','手动选择项目'));content.append(fallback);
        const form=el('form',undefined,'project-picker'),label=el('label','项目路径');
        const input=el('input');input.type='text';input.required=true;input.placeholder='/absolute/project/path';input.dataset.projectPath='';input.id='seywo-project-path';label.htmlFor=input.id;
        const submit=button('打开项目');submit.type='submit';submit.dataset.bindProject='';
        form.append(label,input,submit);fallback.append(form);
        form.onsubmit=async event=>{
            event.preventDefault();if(!input.value.trim())return;
            resetMaintenance();submit.disabled=true;clearNotice();
            const token=++state.bootstrapEpoch;
            try{
                const result=await actions.selectProject(input.value.trim());
                if(token!==state.bootstrapEpoch)return;
                if(actions.openCurrent)await reopen();else if(result.initialized)await bootstrap();else await reopen(true);
            }catch{if(token===state.bootstrapEpoch)error(()=>{submit.disabled=false;input.focus();});}
            finally{submit.disabled=false;}
        };
    }
    async function open(info={}){
        artifacts.reset(); work.dismiss(); tabs.hidden = true; exportButton.hidden = true;
        state.tab = info.initial_view || 'chat'; state.data = null;
        resetMaintenance();state.currentChat=info.current_chat_id||'';
        state.epoch++;state.chatEpoch++;state.bootstrapEpoch++;
        state.chat=info.chat_id||'';state.version=null;dismissReaders();
        content.removeAttribute('aria-busy');clearNotice();
        const reconnect=info.state==='reconnect_required';
        root.querySelector('[data-refresh]').hidden=reconnect;
        if (chatSwitcher.open) chatSwitcher.close();
        chatTrigger.hidden = true;
        setTab(state.tab);
        for (const key of ['compacts','work-count','phase-count','artifact-count']) root.querySelector(`[data-${key}]`).textContent = '';
        if (settings.open) settings.close();
        settingsTrigger.hidden=reconnect || !actions.modelStatus;
        if(reconnect){
            root.querySelector('[data-project]').textContent='项目记忆';
            empty('需要重新连接 Seywo','项目已变更。请重新连接 Seywo 插件；也可以重启 Codex 后再打开当前项目。');
            return;
        }
        if(info.state==='project_required'){projectPicker();return;}
        if(info.state==='initialization_failed'){initializationError(info);return;}
        if(info.state==='initialization_required'){await reopen(true);return;}
        const token=state.bootstrapEpoch+1;
        await bootstrap();
        if(info.initialized && token===state.bootstrapEpoch){notice.replaceChildren(el('p','项目记忆已启用'));}
    }
    root.querySelector('[data-refresh]').onclick = () => tabs.hidden && actions.openCurrent ? reopen() : bootstrap();
    settingsTrigger.onclick = () => {
        settings.showModal();
        void loadSettings();
    };
    settings.querySelector('[data-close-settings]').onclick = () => settings.close();
    settings.addEventListener('close', () => {
        if (settings.open) return;
        settingsBody.replaceChildren();
        settingsActions.replaceChildren();
    });
    await open(initial);
    return { refresh: bootstrap, selectChat, open, state };
}
