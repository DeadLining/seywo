import { lexer } from 'marked';

// Evidence is read-only. Build formatting nodes from tokens so historical HTML,
// links and image references cannot introduce active content into the panel.
export function evidenceMarkdown(doc, source) {
    const body = doc.createElement('div');
    body.className = 'evidence-markdown';
    const inline = {paragraph: 'p', strong: 'strong', em: 'em', del: 'del', blockquote: 'blockquote', list_item: 'li'};
    function element(parent, tag, tokens = []) {
        const child = doc.createElement(tag);
        parent.append(child);
        append(child, tokens);
        return child;
    }
    function append(parent, tokens) {
        for (const token of tokens) {
            if (Object.hasOwn(inline, token.type)) {
                element(parent, inline[token.type], token.tokens);
                continue;
            }
            switch (token.type) {
            case 'heading': element(parent, `h${token.depth}`, token.tokens); break;
            case 'table': {
                const wrap = element(parent, 'div');
                wrap.className = 'evidence-table';
                const table = element(wrap, 'table');
                const head = element(element(table, 'thead'), 'tr');
                for (const cell of token.header) element(head, 'th', cell.tokens);
                const tbody = element(table, 'tbody');
                for (const cells of token.rows) {
                    const row = element(tbody, 'tr');
                    for (const cell of cells) element(row, 'td', cell.tokens);
                }
                break;
            }
            case 'list': {
                const list = element(parent, token.ordered ? 'ol' : 'ul', token.items);
                if (token.ordered) list.start = token.start;
                break;
            }
            case 'code': element(element(parent, 'pre'), 'code').textContent = token.text; break;
            case 'codespan': element(parent, 'code').textContent = token.text; break;
            case 'checkbox': parent.append(token.checked ? '☑ ' : '☐ '); break;
            case 'br': case 'hr': element(parent, token.type); break;
            case 'space': case 'def': break;
            default:
                if (token.tokens) append(parent, token.tokens);
                else parent.append(token.text ?? token.raw);
            }
        }
    }
    try {
        append(body, lexer(source));
    } catch {
        body.classList.add('plain-evidence');
        body.textContent = source;
    }
    return body;
}
