import { App } from '@modelcontextprotocol/ext-apps/app-with-deps';
import { mountPanel } from './panel.js';
const root = document.querySelector('#app');
import { createElement, LocateFixed, Pencil, RefreshCw, RotateCcw, ZoomIn, ZoomOut, Scan, X } from 'lucide';
const app = new App({ name: 'Seywo', version: '0.7.1' }, {});
let initial = {}, controller;
app.ontoolresult = params => { initial = params.structuredContent || {}; if (controller)
    controller.open(initial); };
app.onhostcontextchanged = ctx => { if (ctx.theme)
    document.documentElement.dataset.theme = ctx.theme; };
const serverTool = async (name,args) => {
    const result = await app.callServerTool({ name, arguments: args });
    if (result.isError) {
        const error = new Error('panel_read_failed');
        if (name === 'seywo_initialize_project')
            error.initializationCause = result.content.find(c => c.type === 'text')?.text;
        throw error;
    }
    if (result.structuredContent)
        return result.structuredContent;
    return JSON.parse(result.content.find(c => c.type === 'text').text);
};
const call=args=>serverTool('seywo_panel_data',args);
const actions={chatSettings:args=>serverTool('seywo_retry_maintenance',args),artifactAction:args=>serverTool('seywo_artifact_action',args),toggleQueue:args=>serverTool('seywo_toggle_queue',args),editContinuation:args=>serverTool('seywo_edit_continuation',args),codexAccount:action=>serverTool('seywo_codex_account',{action}),openLink:url=>app.openLink({url}),maintenanceRetry:chat_id=>serverTool('seywo_retry_maintenance',chat_id?{chat_id}:{}),initializeProject:()=>serverTool('seywo_initialize_project',{}),selectProject:project_root=>serverTool('seywo_select_project',{project_root}),openCurrent:()=>serverTool('seywo_open',{}),modelStatus:()=>serverTool('seywo_model_status',{}),modelList:()=>serverTool('seywo_model_list',{}),modelSave:args=>serverTool('seywo_model_save',args),modelTest:args=>serverTool('seywo_model_test',args)};
try {
    await app.connect();
    const theme = app.getHostContext()?.theme;
    if (theme)
        document.documentElement.dataset.theme = theme;
    const capabilities = app.getHostCapabilities();
    if (capabilities?.message?.text && capabilities.experimental?.['openai/message']) {
        actions.fillComposer = async text => {
            const result = await app.sendMessage({
                role: 'user', content: [{type: 'text', text}],
                _meta: {'openai/message': {target: 'active', send: false}},
            });
            if (result.isError) throw Error('draft_rejected');
        };
    }
    if (capabilities?.sandbox?.permissions?.clipboardWrite && navigator.clipboard?.writeText) {
        actions.copyTask = text => navigator.clipboard.writeText(text);
    }
    actions.editProgress = args => serverTool('seywo_edit_progress', args);
    const icon = name => createElement({LocateFixed, Pencil, RefreshCw, RotateCcw, ZoomIn, ZoomOut, Scan, X}[name]);
    actions.icon = icon;
    const seed = initial;
    controller = await mountPanel(root, call, seed, capabilities?.experimental?.['seywo/read-only'] ? { icon, modelStatus: actions.modelStatus, readOnly: true } : actions);
    if (initial !== seed)
        await controller.open(initial);
}
catch {
    root.replaceChildren();
    const p = document.createElement('p');
    p.className = 'empty';
    p.textContent = 'Seywo 暂未连接到宿主。请在支持 MCP Apps 的客户端中重新打开。';
    root.append(p);
}
