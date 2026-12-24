// A coordinate projection of published progress, never a source of project facts.
export const isCurrent = node => !['rejected', 'superseded'].includes(node.state);
const isOpen = node => ['active', 'pending'].includes(node.state);
const chronological = (a, b) => (a.time ?? Infinity) - (b.time ?? Infinity) || a.id.localeCompare(b.id);
const extraLane = n => ['support', 'artifact'].includes(n.lane);
const main = n => n.lane === 'main' && isCurrent(n);
const roles = {core:'关键进展', issue:'当前瓶颈', direction:'下一步', branch:'探索与取舍', secondary:'支撑工作与产物'};
const PADDING = 22, GAP = 18, HEADER = 29;

// Use only published contribution paths. A decision refuting an earlier
// approach does not inherit its phase just because the two are related.
export function phaseResolver(nodes) {
    const byId = new Map(nodes.map(n => [n.id,n]));
    const paths = new Set(['belongs','advances','improves','verifies','solves','documents','finds','branches']);
    return node => {
        const seen = new Set([node.id]), queue = [node];
        for (const current of queue) {
            const edges = (current.links || []).filter(e => paths.has(e.relation))
                .sort((a,b) => Number(b.relation === 'belongs') - Number(a.relation === 'belongs'));
            for (const {to} of edges) {
                const next = byId.get(to);
                if (!next || seen.has(to) || !isCurrent(next) || next.kind === 'goal') continue;
                if (next.kind === 'phase' && main(next)) return to;
                seen.add(to); queue.push(next);
            }
        }
        return null;
    };
}

export function layoutProgressGraph(input, {title, narrow = false, secondary = false} = {}) {
    const nodes = [...input].sort(chronological);
    const goals = nodes.filter(n => n.kind === 'goal' && main(n));
    const goal = (title ? goals.find(n => n.title === title) : goals[0]) ||
        {id:'@goal', title:title || '尚未确定项目目标', kind:'goal', displayOnly:true};
    const phases = nodes.filter(n => n.kind === 'phase' && main(n));
    const phaseIds = new Set(phases.map(n => n.id));
    const active = phases.filter(n => n.lane === 'main' && isOpen(n)).at(-1);
    const linkedPhase = phaseResolver(nodes);
    const unplaced = {id:'@unplaced', title:'未归入阶段', displayOnly:true};
    const buckets = new Map([...phases, unplaced].map(n => [n.id, []]));
    const issues = [], directions = [], branches = [], extras = [];
    for (const n of nodes) {
        if (n.kind === 'goal' || phaseIds.has(n.id)) continue;
        if (extraLane(n)) extras.push(n);
        else if (!main(n) || !isCurrent(n)) branches.push(n);
        else if (n.kind === 'issue' && isOpen(n)) issues.push(n);
        else if (n.kind === 'direction' && isOpen(n)) directions.push(n);
        else buckets.get(linkedPhase(n) || unplaced.id).push(n);
    }
    const columns = [...phases];
    if (buckets.get(unplaced.id).length) columns.push(unplaced);
    const items = [], labels = [], structural = [];
    const w = narrow ? 252 : 196, step = w + 48;
    const put = (node,x,y,lane,h=84) => {
        const item = {node,x,y,w,h,lane,active:node === active};
        items.push(item); return item;
    };
    const label = (text,x,y) => labels.push({text,x,y,w,h:20});
    const stack = (list,x,y,lane) => {
        if (!list.length) return y;
        label(roles[lane],x,y); y += HEADER;
        for (const n of list) { put(n,x,y,lane); y += 84 + GAP; }
        return y;
    };
    label('项目主线',PADDING,PADDING);
    const top = PADDING + HEADER;
    const goalItem = put(goal,PADDING,top,'goal',100);
    let y = top + goalItem.h + 46, bottom = y;
    for (const [i, phase] of columns.entries()) {
        const x = narrow ? PADDING : PADDING + (i+1)*step;
        const anchor = put(phase,x,narrow ? y : top,phase.displayOnly ? 'unplaced' : 'phase',100);
        if (!phase.displayOnly) structural.push([goalItem,anchor]);
        y = stack(buckets.get(phase.id),x,anchor.y+anchor.h+22,'core') + 26;
        bottom = Math.max(bottom,y);
    }
    if (narrow) {
        y = stack(issues,PADDING,y,'issue');
        y = stack(directions,PADDING,y + (issues.length ? 18 : 0),'direction');
        y = stack(branches,PADDING,y + 16,'branch');
        if (secondary) y = stack(extras,PADDING,y + 16,'secondary');
    } else {
        let count = columns.length + 1;
        if (issues.length || directions.length) {
            const x = PADDING + count++ * step;
            const afterIssues = stack(issues,x,top,'issue');
            bottom = Math.max(bottom,stack(directions,x,afterIssues + (issues.length ? 18 : 0),'direction'));
        }
        // Wrap secondary lanes along the width of the main view rather than growing it.
        const row = (list,y,lane) => {
            if (!list.length) return y;
            label(roles[lane],PADDING,y); y += HEADER;
            list.forEach((n,i) => put(n,PADDING+(i%count)*step,y+Math.floor(i/count)*(84+GAP),lane));
            return y + Math.ceil(list.length/count)*(84+GAP);
        };
        y = row(branches,bottom,'branch');
        if (secondary) y = row(extras,y+18,'secondary');
    }
    const positions = new Map(items.map(b => [b.node.id,b]));
    const edges = [];
    const add = (a,b,relation,spine) => {
        if (!a || !b || a === b) return;
        const d = routeProgressEdge(a,b,[...items,...labels],spine);
        if (d) edges.push({from:a.node.id,to:b.node.id,relation,spine,d});
    };
    for (const [a,b] of structural) add(a,b,'',true);
    const spineIds = new Set([goal.id,...phaseIds]);
    for (const n of nodes) for (const edge of n.links || []) {
        // Don't draw a second stroke over the chronological spine. The original
        // relationship remains in the node's details.
        if (spineIds.has(n.id) && spineIds.has(edge.to)) continue;
        add(positions.get(n.id),positions.get(edge.to),edge.relation,false);
    }
    return {nodes:items,labels,edges,secondaryCount:extras.length,
        mainline:[goalItem.node.id,...phases.map(n=>n.id)],
        width:Math.max(...items.map(b=>b.x+b.w))+PADDING,
        height:Math.max(...items.map(b=>b.y+b.h))+PADDING};
}

// Route edge-to-edge through clear orthogonal corridors. Dense cross-links
// that have no clear corridor stay available in the evidence/details list.
export function routeProgressEdge(a,b,boxes,spine=false) {
    const ports = ({x,y,w,h}) => [[x,y+h/2,-1,0],[x+w,y+h/2,1,0],[x+w/2,y,0,-1],[x+w/2,y+h,0,1]];
    const extend = ([x,y,dx,dy]) => [x+dx*10,y+dy*10];
    const interior = boxes.filter(c => c !== a && c !== b);
    let best, score = Infinity;
    for (const p of ports(a)) for (const q of ports(b)) {
        const s = extend(p), t = extend(q);
        const xs = [(s[0]+t[0])/2, Math.min(a.x,b.x)-14, Math.max(a.x+a.w,b.x+b.w)+14];
        const ys = [(s[1]+t[1])/2, Math.min(a.y,b.y)-10, Math.max(a.y+a.h,b.y+b.h)+10];
        const routes = [[[s[0],t[1]]], [[t[0],s[1]]],
            ...xs.map(x=>[[x,s[1]],[x,t[1]]]), ...ys.map(y=>[[s[0],y],[t[0],y]])];
        for (const bends of routes) {
            const path = [p.slice(0,2),s,...bends,t,q.slice(0,2)];
            let distance = 0, blocked = false;
            for (let i=1;i<path.length;i++) {
                const [x,y] = path[i-1], [xx,yy] = path[i];
                distance += Math.abs(x-xx)+Math.abs(y-yy);
                if (distance + bends.length*8 >= score) { blocked = true; break; }
                const checks = i === 1 ? [b,...interior] : i === path.length-1 ? [a,...interior] : boxes;
                if (checks.some(c=> Math.max(x,xx)>c.x-3 && Math.min(x,xx)<c.x+c.w+3 &&
                    Math.max(y,yy)>c.y-3 && Math.min(y,yy)<c.y+c.h+3)) { blocked = true; break; }
            }
            if (!blocked) { score = distance + bends.length*8; best = path; }
        }
    }
    if (best) return best.map(([x,y],i)=>`${i?'L':'M'} ${x} ${y}`).join(' ');
    // Narrow spine runs through the left gutter past a phase's results.
    if (spine && a.x === b.x) return `M ${a.x} ${a.y+a.h/2} H 8 V ${b.y+b.h/2} H ${b.x}`;
    return null;
}

// A product can have several parallel phases. Draw siblings under the goal,
// never a sequence of dependencies inferred from their timestamps.
export function layoutProgressTree(input, {title, narrow = false} = {}) {
    const nodes = [...input].sort(chronological);
    const goals = nodes.filter(n => main(n) && n.kind === 'goal');
    const goal = (title ? goals.find(n => n.title === title) : goals.at(-1)) ||
        {id:'@goal', title:title || '尚未确定项目目标', kind:'goal', displayOnly:true};
    const phases = nodes.filter(n => main(n) && n.kind === 'phase');
    const phaseOf = phaseResolver(nodes);
    const active = phases.filter(isOpen).at(-1);
    const columns = narrow ? 2 : 3;
    const cell = narrow ? 172 : 232, height = 132, gap = 20;
    const width = Math.max(1,Math.min(phases.length,columns))*(cell+gap)-gap;
    const rootWidth = narrow ? 310 : 350;
    const span = Math.max(rootWidth,width)+36;
    const root = {node:goal,x:(span-rootWidth)/2,y:0,w:rootWidth,h:134,lane:'tree-goal',
        role:'goal',tree:true,caption:'项目目标',note:phases.length ? phases.length+' 个阶段与能力模块' : '阶段待归纳'};
    const items=[root], edges=[];
    const children=new Map(phases.map(p=>[p.id,[]]));
    for (const n of nodes) {
        if (isCurrent(n) && n.kind!=='phase' && n.kind!=='goal') children.get(phaseOf(n))?.push(n);
    }
    for (const [i,n] of phases.entries()) {
        const row=Math.floor(i/columns), col=i%columns;
        const count=Math.min(columns,phases.length-row*columns);
        const x=(span-count*(cell+gap)+gap)/2+col*(cell+gap), y=root.h+46+row*(height+42);
        const list=children.get(n.id);
        const problems=list.filter(c=>c.kind==='issue' && isOpen(c)).length;
        const note=[list.length+' 项',problems && problems+' 待解决'].filter(Boolean).join(' · ');
        items.push({node:n,x,y,w:cell,h:height,role:'branch',tree:true,lane:'tree-branch',
            active:n===active,caption:{active:'进行中',pending:'待开展',done:'已完成'}[n.state],note});
        const mid=span/2, target=x+cell/2;
        // Additional rows use the side gutter to avoid cutting through cards.
        const d=row===0 ? `M ${mid} ${root.h} V ${y-21} H ${target} V ${y}`
            : `M ${mid} ${root.h} V ${root.h+25} H 8 V ${y-21} H ${target} V ${y}`;
        edges.push({from:goal.id,to:n.id,tree:true,d});
    }
    return {nodes:items,edges,tree:true,labels:[],mainline:items.map(b=>b.node.id),
        secondaryCount:nodes.filter(extraLane).length,width:span,height:items.at(-1).y+items.at(-1).h};
}
