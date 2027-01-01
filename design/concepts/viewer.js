// Draws the pages in version-*/html in an ordinary browser.
// Each page holds its drawing in a <template> and its small script next to it. Nothing is loaded from elsewhere except the letters.
(() => {
  const parts = {}; let arrived = [];
  const read = (scope, path) => { path = path.trim(); if (path === 'true') return true; if (path === 'false') return false; return path.split('.').reduce((v, k) => v?.[k], scope); };
  const fill = (text, scope) => { const whole = text.match(/^\s*\{\{([^}]+)\}\}\s*$/); return whole ? read(scope, whole[1]) : text.replace(/\{\{([^}]+)\}\}/g, (_, path) => read(scope, path) ?? ''); };
  const camel = (name) => name.replace(/-(\w)/g, (_, c) => c.toUpperCase());

  class DCLogic {
    constructor(props) { this.props = props; }
    setState(change) { this.state = { ...this.state, ...(typeof change === 'function' ? change(this.state) : change) }; paint(this); }
  }

  // turns a drawing and its values into elements
  function build(from, scope, into) {
    for (const node of from.childNodes) {
      if (node.nodeType === 3) { into.append(String(fill(node.data, scope) ?? '')); continue; }
      if (node.nodeType !== 1) continue;
      const tag = node.localName;
      if (tag === 'sc-if') { if (fill(node.getAttribute('value'), scope)) build(node, scope, into); continue; }
      if (tag === 'sc-for') { for (const item of fill(node.getAttribute('list'), scope) ?? []) build(node, { ...scope, [node.getAttribute('as')]: item }, into); continue; }
      if (tag === 'dc-import') {
        const box = document.createElement('div'); box.piece = node.getAttribute('name'); box.props = {};
        for (const a of node.attributes) if (a.name !== 'name' && a.name !== 'hint-size') box.props[camel(a.name)] = fill(a.value, scope);
        into.append(box); continue;
      }
      const el = node.cloneNode(false); el.acts = {}; el.given = {};
      for (const a of [...node.attributes]) {
        const value = fill(a.value, scope);
        if (a.name.startsWith('on')) { el.removeAttribute(a.name); el.acts[a.name.slice(2)] = value; } else if (value === undefined || value === null) el.removeAttribute(a.name); else { el.given[a.name] = String(value); el.setAttribute(a.name, value); }
      }
      into.append(el); build(node, scope, el);
    }
  }
  function listen(el) { for (const type of Object.keys(el.acts ?? {})) { el.hears ??= {}; if (!el.hears[type]) { el.hears[type] = true; el.addEventListener(type, (e) => el.acts[type]?.(e)); } } }
  function arrive(node) {
    if (node.nodeType !== 1) return;
    if (node.piece) { start(node.piece, node.props, node); return; }
    listen(node); [...node.childNodes].forEach(arrive);
  }
  // changes only what is different, so moving pictures and typed text stay
  function match(old, fresh) {
    const a = [...old.childNodes], b = [...fresh.childNodes];
    b.forEach((n, i) => {
      const o = a[i];
      if (!o) { old.append(n); arrive(n); return; }
      if (o.nodeType !== n.nodeType || o.nodeName !== n.nodeName || o.piece !== n.piece) { o.replaceWith(n); arrive(n); return; }
      if (n.nodeType === 3) { if (o.data !== n.data) o.data = n.data; return; }
      if (n.piece) { o.logic.props = n.props; paint(o.logic); return; }
      for (const k of Object.keys(o.given)) if (!(k in n.given)) o.removeAttribute(k);
      for (const [k, v] of Object.entries(n.given)) if (o.given[k] !== v) { o.setAttribute(k, v); if (k === 'value') o.value = v; }
      o.given = n.given; o.acts = n.acts; listen(o); match(o, n);
    });
    a.slice(b.length).forEach((n) => n.remove());
  }
  function paint(logic) { const fresh = document.createElement('div'); build(parts[logic.piece].drawing, logic.renderVals(), fresh); match(logic.box, fresh); }
  function start(name, props, box) {
    const logic = new parts[name].Logic(props); logic.piece = name; logic.box = box; box.logic = logic; paint(logic); arrived.push(logic);
  }

  document.querySelectorAll('template[data-page]').forEach((t) => {
    const script = document.querySelector(`script[data-for="${t.dataset.page}"]`).textContent;
    parts[t.dataset.page] = { drawing: t.content, Logic: new Function('DCLogic', `${script}\nreturn Component;`)(DCLogic) };
  });
  const page = document.getElementById('page');
  start(page.dataset.start, {}, page);
  arrived.forEach((logic) => logic.componentDidMount?.()); arrived = [];
  document.addEventListener('click', (e) => { if (e.target.closest?.('a[href="#"]')) e.preventDefault(); });
})();
