import {layoutProgressGraph, layoutProgressTree, phaseResolver, isCurrent} from './progress-layout.js';

const SVG = 'http://www.w3.org/2000/svg';
const NARROW = 660;

export function drawProgressCanvas(root, nodes, {title, el, tool, button, record, kinds, states}) {
    const doc = root.ownerDocument;
    const controls = el('div', undefined, 'pg-canvas-tools');
    const stage = el('div', undefined, 'pg-stage');
    const plane = el('div', undefined, 'pg-plane');
    const svg = doc.createElementNS(SVG, 'svg');
    svg.classList.add('pg-links'); svg.setAttribute('aria-hidden','true');
    const nodeLayer = el('div', undefined, 'pg-node-layer');
    const labelLayer = el('div', undefined, 'pg-label-layer');
    const detail = el('aside', undefined, 'pg-detail');
    detail.hidden = true;
    detail.setAttribute('aria-label','节点详情');
    const detailContent = el('div', undefined, 'pg-detail-content');
    const detailHead = el('div', undefined, 'pg-detail-head');
    const close = tool('X','关闭节点详情',()=>clearSelection(true));
    detailHead.append(el('strong','节点详情'),close);
    detail.append(detailHead,detailContent);
    const stageHead = el('div', undefined, 'pg-canvas-head');
    const zoomLabel = el('span', '100%', 'pg-zoom');
    const viewToggle = button('完整演化', () => {
        full=!full;
        render(secondary,true);
        if (full) fit(); else home();
    }, 'pg-secondary-toggle');
    const secondaryToggle = button('', () => {
        const show=!secondary;
        render(show);
        if (show) frame([...current.nodes].reverse().find(item=>item.lane==='secondary'));
    }, 'pg-secondary-toggle');
    const currentButton = tool('LocateFixed','定位当前阶段',()=>{
        const phases = current.nodes.filter(b => b.active || b.lane === 'phase'
            || (b.role === 'branch' && b.node.kind === 'phase'));
        frame(phases.find(b => b.active) || phases.at(-1) || current.nodes[0]);
    });
    let secondary = false, full = false, x = 0, y = 0, zoom = 1, drag = null, selected = null;
    let current, narrow, mode, oldWidth, oldHeight;
    const phaseOf = phaseResolver(nodes);
    const filter = el('select',undefined,'pg-filter');
    filter.setAttribute('aria-label','按阶段查看演化');
    function option(value,label) {
        const item=el('option',label);
        item.value=value; filter.append(item);
    }
    option('', '全部阶段');
    for (const n of nodes) if (n.kind==='phase' && n.lane==='main' && isCurrent(n)) option(n.id,n.title);
    filter.hidden=filter.children.length < 2;
    filter.onchange=()=>{
        full=Boolean(filter.value); secondary=full;
        clearSelection(); render(secondary,true);
    };
    const minZoom = .04, maxZoom = 1.65;
    const size = () => ({w:stage.clientWidth || 720,h:stage.clientHeight || 480});
    plane.append(svg,nodeLayer,labelLayer); stage.append(plane,detail);

    function paint() {
        plane.style.transform = `translate(${x}px, ${y}px) scale(${zoom})`;
        zoomLabel.textContent = `${Math.round(zoom*100)}%`;
    }
    function setZoom(next,cx=size().w/2,cy=size().h/2) {
        const value = Math.max(Math.min(minZoom,zoom),Math.min(maxZoom,next));
        x=cx+(x-cx)*value/zoom; y=cy+(y-cy)*value/zoom; zoom=value;
        mode='manual'; paint();
    }
    function fit() {
        const {w,h}=size(), padding=16;
        // A genuine overview, even if a long graph needs a very small zoom.
        zoom=Math.min(1,Math.max(1,w-2*padding)/current.width,Math.max(1,h-2*padding)/current.height);
        x=(w-current.width*zoom)/2; y=(h-current.height*zoom)/2; mode='fit'; paint();
    }
    function frame(b) {
        if (!b) return;
        const {w,h}=size();
        zoom=Math.min(1,Math.max(1,w-32)/b.w);
        x=w/2-(b.x+b.w/2)*zoom;
        y=Math.min(52,h/4)-b.y*zoom; mode='manual'; paint();
    }
    function home() {
        const {w,h}=size();
        if ((current.tree || !narrow) && Math.min((w-32)/current.width,(h-32)/current.height)>=.68) return fit();
        zoom=Math.min(1,Math.max(1,w-32)/(current.tree ? current.width : current.nodes[0].w));
        x=narrow || current.tree ? (w-current.width*zoom)/2 : 12;
        y=12; mode='home'; paint();
    }
    const pressed = () => nodeLayer.querySelector('[aria-pressed="true"]');
    function clearSelection(restoreFocus=false) {
        const node=pressed();
        node?.setAttribute('aria-pressed','false');
        for (const path of svg.children) path.classList.remove('is-selected');
        detail.hidden=true; detailContent.replaceChildren(); selected=null;
        if (restoreFocus) (node || stage).focus({preventScroll:true});
    }
    function select(node,n) {
        pressed()?.setAttribute('aria-pressed','false');
        node.setAttribute('aria-pressed','true'); selected=n.id;
        for (const path of svg.children) path.classList.toggle('is-selected',
            path.dataset.from===n.id || path.dataset.to===n.id);
        detailContent.replaceChildren(record(n)); detail.hidden=false;
        if (n.kind==='phase' && [...filter.options].some(o=>o.value===n.id)) {
            detailContent.append(button('查看此阶段的全部事项',()=>{
                filter.value=n.id; filter.onchange();
            },'pg-source'));
        }
        detail.scrollTop=0; close.focus({preventScroll:true});
    }
    function render(showSecondary=secondary, reset=false) {
        const {w,h}=size(); oldWidth=w; oldHeight=h;
        narrow=w < NARROW; secondary=showSecondary;
        const visible=filter.value ? nodes.filter(n=>n.kind==='goal' || n.id===filter.value || phaseOf(n)===filter.value) : nodes;
        current=full ? layoutProgressGraph(visible,{title,narrow,secondary}) : layoutProgressTree(visible,{title,narrow});
        svg.setAttribute('width',current.width); svg.setAttribute('height',current.height);
        svg.setAttribute('viewBox',`0 0 ${current.width} ${current.height}`);
        svg.replaceChildren(...current.edges.map(edge=>{
            const path=doc.createElementNS(SVG,'path');
            path.setAttribute('d',edge.d); path.dataset.from=edge.from; path.dataset.to=edge.to;
            path.classList.add('pg-edge',edge.tree?'is-tree':edge.spine?'is-spine':`is-${edge.relation}`);
            return path;
        }));
        plane.style.width=`${current.width}px`; plane.style.height=`${current.height}px`;
        plane.classList.toggle('is-tree',Boolean(current.tree));
        nodeLayer.replaceChildren(); labelLayer.replaceChildren();
        for (const item of current.labels) {
            const label=el('span',item.text,'pg-lane-label');
            label.style.left=`${item.x}px`; label.style.top=`${item.y}px`; labelLayer.append(label);
        }
        if (!current.nodes.some(item=>item.node.id===selected)) clearSelection();
        for (const item of current.nodes) {
            const n=item.node;
            const node=button('',()=>select(node,n),`pg-node pg-node-${item.lane}`);
            node.classList.toggle('is-current-phase',item.active);
            if (item.star) node.classList.add('is-star');
            node.classList.toggle('is-closed',['rejected','superseded'].includes(n.state));
            node.dataset.nodeId=n.id; node.setAttribute('aria-pressed',String(selected===n.id));
            const kind=item.active?'当前阶段':kinds[n.kind] || '分组';
            node.setAttribute('aria-label',`${kind}：${n.title}`); node.title=n.title;
            Object.assign(node.style,{left:`${item.x}px`,top:`${item.y}px`,width:`${item.w}px`,height:`${item.h}px`});
            node.append(el('small',item.caption || kind,'pg-node-kind'),
                el('strong',n.title,'pg-node-title'));
            if (item.note) node.append(el('small',item.note,'pg-node-note'));
            nodeLayer.append(node);
            node.addEventListener('focus',()=>{
                if (!node.matches(':focus-visible')) return;
                const b=node.getBoundingClientRect(), r=stage.getBoundingClientRect();
                if (b.left<r.left || b.top<r.top || b.right>r.right || b.bottom>r.bottom) frame(item);
            });
        }
        viewToggle.textContent=full?'收起演化':'完整演化'; viewToggle.setAttribute('aria-pressed',String(full));
        secondaryToggle.hidden=!full || current.secondaryCount===0;
        secondaryToggle.setAttribute('aria-pressed',String(secondary));
        secondaryToggle.textContent=secondary?'隐藏支撑项':`支撑项 ${current.secondaryCount}`;
        currentButton.disabled=!current.nodes.some(b=>b.active || b.lane === 'phase'
            || (b.role === 'branch' && b.node.kind === 'phase'));
        stage.dataset.layout=narrow?'vertical':'horizontal';
        stage.dataset.view=current.tree?'tree':'full';
        if (mode==='fit') fit();
        else if (reset) home();
    }
    stageHead.append(el('strong','演化树'),el('span','拖动平移 · 滚轮缩放','pg-canvas-hint'));
    controls.append(filter,viewToggle,secondaryToggle,currentButton,tool('Scan','适应全部节点',fit),
        tool('ZoomOut','缩小',()=>setZoom(zoom*.82)),zoomLabel,tool('ZoomIn','放大',()=>setZoom(zoom*1.22)));
    stage.setAttribute('aria-label','项目演化树'); stage.setAttribute('role','region'); stage.tabIndex=0;
    stage.onpointerdown=e=>{
        if (e.button!==0 || drag || e.target.closest('button, aside')) return;
        drag={id:e.pointerId,x:e.clientX-x,y:e.clientY-y}; stage.setPointerCapture?.(e.pointerId);
    };
    stage.onpointermove=e=>{ if (drag?.id===e.pointerId) { x=e.clientX-drag.x; y=e.clientY-drag.y; mode='manual'; paint(); } };
    stage.onpointerup=stage.onpointercancel=stage.onlostpointercapture=e=>{ if (drag?.id===e.pointerId) drag=null; };
    stage.addEventListener('wheel',e=>{
        if (e.target.closest('aside')) return;
        e.preventDefault(); const r=stage.getBoundingClientRect(), delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?r.height:1);
        setZoom(zoom*Math.exp(-delta*.0015),e.clientX-r.left-stage.clientLeft,e.clientY-r.top-stage.clientTop);
    },{passive:false});
    stage.onkeydown=e=>{
        if (e.key==='Escape' && selected) { clearSelection(true); return; }
        if (e.target!==stage) return;
        const step={ArrowLeft:[70,0],ArrowRight:[-70,0],ArrowUp:[0,70],ArrowDown:[0,-70]}[e.key];
        if (step) { x+=step[0]; y+=step[1]; mode='manual'; paint(); }
        else if (['+','='].includes(e.key)) setZoom(zoom*1.22);
        else if (e.key==='-') setZoom(zoom*.82);
        else if (e.key==='0') fit();
        else if (e.key==='Home') home();
        else return;
        e.preventDefault();
    };
    const bar=el('div',undefined,'pg-canvas-bar'); bar.append(stageHead,controls);
    root.classList.add('pg-canvas'); root.append(bar,stage); render(false,true);
    if (doc.defaultView?.ResizeObserver) {
        const resize=new doc.defaultView.ResizeObserver(()=>{
            if (!stage.isConnected) { resize.disconnect(); return; }
            // Ignore zero-size notifications while the overview tab is selected.
            if (!stage.clientWidth || !stage.clientHeight) return;
            const {w,h}=size();
            if ((w<NARROW)!==narrow) render(secondary,true);
            else if (w!==oldWidth || h!==oldHeight) {
                oldWidth=w; oldHeight=h;
                if (mode==='fit') fit(); else if (mode==='home') home();
            }
        });
        resize.observe(stage);
    }
}
