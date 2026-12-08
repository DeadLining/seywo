/** The panel's persistent controls. Only trusted, static markup belongs here. */
export const chrome = `
<div class="sidebar" aria-label="Seywo 侧边栏插件">
  <header class="head"><div class="brand-info"><span class="brand-name">Seywo</span><span class="brand-proj" data-project></span></div>
    <div class="head-ops"><button class="op-btn" data-open-chats title="查看项目中的其他对话">+ 对话</button><button class="op-btn" data-export hidden>导出</button><button class="op-btn" data-open-settings hidden aria-haspopup="dialog" aria-controls="model-settings">模型设置</button><button class="op-btn" data-refresh aria-label="刷新记录" title="刷新记录"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg></button></div>
  </header>
  <nav class="tabs" data-tabs aria-label="视图切换" hidden><div class="tab-group"><button class="tab-btn" data-tab="chat">任务历史 <span class="tab-num" data-phase-count></span></button><button class="tab-btn" data-tab="work">项目进度 <span class="tab-num" data-work-count></span></button><button class="tab-btn" data-tab="artifacts">产物 <span class="tab-num" data-artifact-count></span></button></div><span class="sync-tag" data-sync role="status"></span></nav>
  <div data-notice role="status"></div><section class="workspace"><section data-maintenance class="maintenance" role="status" aria-live="polite" hidden></section><main data-content></main></section>
  <footer class="foot">本地记录 · 按需读取原文<span class="compact-count" data-compacts></span></footer>
</div>
<dialog closedby="any" id="model-settings" data-settings aria-labelledby="settings-title">
  <div class="dlg-head"><span id="settings-title">模型设置</span><button data-close-settings aria-label="关闭模型设置">×</button></div>
  <div class="dlg-body" data-settings-body></div><div class="dlg-foot" data-settings-actions hidden></div>
</dialog>
<dialog closedby="any" data-chat-switcher aria-labelledby="chat-list-title"><div class="dlg-head"><span id="chat-list-title">切换对话</span><button data-close-chats aria-label="关闭">✕</button></div><div class="dlg-body" data-chat-list></div><div class="dlg-foot"><button class="btn-ghost" data-more-chats hidden>更多对话</button><button class="btn-ghost" data-close-chats>关闭</button></div></dialog>
<dialog closedby="any" class="reader-dialog" data-phase-dialog aria-labelledby="phase-dialog-title"><div class="dlg-head"><span id="phase-dialog-title">阶段明细</span><button data-close-phase aria-label="关闭明细">×</button></div><div class="dlg-body records" data-records></div></dialog>
<dialog closedby="any" class="reader-dialog" data-drawer aria-labelledby="source-dialog-title"><div class="dlg-head"><span id="source-dialog-title">节点与来源</span><button data-close aria-label="关闭来源">×</button></div><div class="dlg-body" data-detail></div></dialog>`;
