// Tiny DOM helpers + shared UI components (tables, badges, modals, toasts, charts, indicators).
export function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'html') el.innerHTML = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'value') el.value = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const clear = (el) => { el.replaceChildren(); return el; };
// Element.append(array) would stringify the array ("[object HTMLDivElement],..."), so anything dynamic goes through put(), which flattens and skips empties.
export const put = (el, ...kids) => { el.replaceChildren(...kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false).map(k => (k.nodeType ? k : document.createTextNode(String(k))))); return el; };

// Crisp shared inline SVG icons (decorative, aria-hidden="true")
export const ICONS = {
  courses: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/></svg>',
  mess: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/><path d="M21 15V2v0a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7"/></svg>',
  sports: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8"/><path d="M3.6 15h16.8"/><path d="M12 3a14.5 14.5 0 0 0 0 18"/><path d="M12 3a14.5 14.5 0 0 1 0 18"/></svg>',
  bell: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg>',
  req: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>',
  equipment: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>',
  calendar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>',
  award: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="6"/><path d="M15.477 12.89 17 22l-5-3-5 3 1.523-9.11"/></svg>',
  clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 15"/></svg>',
  shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
  empty: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18"/><path d="M8 15h4"/></svg>',
  chevron: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>',
  moon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
  sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>',
};

export function getTheme() {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

export function applyTheme(theme) {
  const isDark = theme === 'dark';
  if (isDark) document.documentElement.dataset.theme = 'dark';
  else delete document.documentElement.dataset.theme;
  try { localStorage.setItem('gcortex_theme', isDark ? 'dark' : 'light'); } catch (_) {}
  document.querySelectorAll('.theme-toggle-btn').forEach(syncThemeButton);
}

function syncThemeButton(btn) {
  const isDark = getTheme() === 'dark';
  btn.innerHTML = isDark ? ICONS.sun : ICONS.moon;
  const label = isDark ? 'Switch to light mode' : 'Switch to dark mode';
  btn.setAttribute('aria-label', label);
  btn.setAttribute('aria-pressed', String(isDark));
  btn.setAttribute('title', label);
  btn.setAttribute('data-tooltip', isDark ? 'Light mode' : 'Dark mode');
}

export function themeToggleButton(cls = 'iconbtn theme-btn') {
  const btn = h('button', {
    type: 'button',
    class: `${cls} theme-toggle-btn`,
    'data-tooltip-pos': 'bottom',
    onclick: () => applyTheme(getTheme() === 'dark' ? 'light' : 'dark'),
  });
  syncThemeButton(btn);
  return btn;
}

export function iconSpan(name, cls = 'stat-icon') {
  return h('span', { class: cls, html: ICONS[name] || ICONS.empty });
}

export function actionLink(href, label, { accent, onclick, className = '' } = {}) {
  const clean = String(label).replace(/\s*→\s*$/, '');
  return h('a', {
    href,
    class: `action-pill${className ? ' ' + className : ''}`,
    'data-accent': accent || null,
    onclick: onclick || null,
  }, clean, h('span', { class: 'arrow', 'aria-hidden': 'true' }, '→'));
}

export function emptyState(message, { icon = 'empty', action = null } = {}) {
  return h('div', { class: 'empty' },
    h('span', { class: 'empty-icon', html: ICONS[icon] || ICONS.empty }),
    h('div', { class: 'empty-msg' }, message),
    action ? h('div', { style: 'margin-top:6px' }, action) : null);
}

export function progressBar(pct, { tooltip } = {}) {
  const clamped = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
  return h('div', {
    class: 'progress-track',
    role: 'progressbar',
    'aria-valuenow': clamped,
    'aria-valuemin': 0,
    'aria-valuemax': 100,
    'data-tooltip': tooltip || null,
    tabindex: tooltip ? '0' : null,
  }, h('span', { class: 'progress-fill', style: `width:${clamped}%` }));
}

export function progressRing(pct, label, { tooltip } = {}) {
  const clamped = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
  const r = 18;
  const c = 2 * Math.PI * r;
  const offset = c * (1 - clamped / 100);
  return h('div', {
    class: 'kpi-ring',
    'data-tooltip': tooltip || null,
    tabindex: tooltip ? '0' : null,
    'aria-label': tooltip || `${clamped}%`,
  },
    h('div', {
      html: `<svg viewBox="0 0 44 44" aria-hidden="true"><circle class="ring-bg" cx="22" cy="22" r="${r}"/><circle class="ring-fg" cx="22" cy="22" r="${r}" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"/></svg>`,
    }),
    h('span', { class: 'kpi-ring-txt' }, label ?? `${clamped}%`));
}

export function strikeDots(used, total, { tooltip } = {}) {
  const n = Math.max(0, Number(total) || 0);
  const u = Math.max(0, Math.min(n, Number(used) || 0));
  if (!n) return null;
  return h('span', {
    class: 'strike-dots',
    'data-tooltip': tooltip || null,
    tabindex: tooltip ? '0' : null,
    'aria-label': `${u} of ${n} strikes`,
  }, Array.from({ length: n }, (_, i) => h('span', { class: `strike-dot${i < u ? ' used' : ''}` })));
}

// Show/hide password control. The same <input> is kept (only its type flips) so what the user typed is never cleared.
export function passwordInput(attrs = {}) {
  const input = h('input', { type: 'password', autocomplete: 'current-password', ...attrs });
  const btn = h('button', { type: 'button', class: 'pw-toggle', 'aria-label': 'Show password', 'aria-pressed': 'false', title: 'Show password',
    onmousedown: (e) => e.preventDefault(),
    onclick: () => { const show = input.type === 'password'; input.type = show ? 'text' : 'password'; btn.textContent = show ? 'Hide' : 'Show';
      btn.setAttribute('aria-pressed', String(show)); const l = show ? 'Hide password' : 'Show password'; btn.setAttribute('aria-label', l); btn.title = l; } }, 'Show');
  return h('div', { class: 'pw-wrap' }, input, btn);
}

// Inline, plain-language field errors. `fields` maps input names to messages (from the API's `fields`).
export function clearFieldErrors(scope) {
  scope.querySelectorAll('.field-error').forEach(n => n.remove());
  scope.querySelectorAll('.has-error').forEach(n => n.classList.remove('has-error'));
}
export function showFieldErrors(scope, fields) {
  let unmatched = false, first = null;
  for (const [name, msg] of Object.entries(fields || {})) {
    const input = scope.querySelector(`[name="${CSS.escape(name)}"]`);
    const box = input && (input.closest('.field') || input.parentElement);
    if (!box) { unmatched = true; continue; }
    box.classList.add('has-error'); input.setAttribute('aria-invalid', 'true');
    box.append(h('div', { class: 'field-error', role: 'alert' }, msg)); first = first || input;
  }
  if (first) first.focus();
  return !unmatched;
}

export function toast(msg, kind = 'info', ms = 4500) {
  const t = h('div', { class: `toast ${kind}` }, msg);
  document.getElementById('toasts').append(t);
  setTimeout(() => t.remove(), ms);
}

const BADGE = {
  approved: 'ok', registered: 'ok', available: 'ok', checked_in: 'ok', active: 'ok', completed: 'info', success: 'ok', good: 'ok', done: 'ok', consumed: 'ok',
  pending: 'warn', pending_advisor_approval: 'warn', pending_admin_approval: 'warn', in_custody: 'warn', ongoing: 'info', upcoming: 'info', fair: 'warn', full: 'warn',
  rejected: 'bad', failed: 'bad', denied: 'bad', blocked_prerequisites: 'bad', damaged: 'bad', 'auto-released': 'bad', under_repair: 'bad', overdue: 'bad', cancelled: 'mute',
  dropped: 'mute', rebated: 'info', reversed: 'mute', retired: 'mute', past: 'mute',
};
export function badge(text, kind, tooltip) {
  const label = String(text ?? '').replace(/_/g, ' ');
  return h('span', {
    class: `badge b-${kind || BADGE[String(text)] || 'mute'}`,
    'data-tooltip': tooltip || null,
    tabindex: tooltip ? '0' : null,
  }, label);
}

export function fmtDate(v) { if (!v) return '—'; const d = new Date(v); return isNaN(d) ? String(v) : d.toLocaleDateString(undefined, { day: '2-digit', month: 'short', year: 'numeric' }); }
export function fmtDateTime(v) { if (!v) return '—'; const d = new Date(v); return isNaN(d) ? String(v) : d.toLocaleString(undefined, { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }); }
export const money = (n) => `PKR ${Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
export const isoDate = (d) => { const x = new Date(d); x.setMinutes(x.getMinutes() - x.getTimezoneOffset()); return x.toISOString().slice(0, 10); };
export const addDays = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return isoDate(d); };

export function table(cols, rows, opts = {}) {
  if (!rows || !rows.length) return h('div', { class: 'tbl-wrap' }, emptyState(opts.empty || 'Nothing to show yet.', { icon: opts.emptyIcon || 'empty' }));
  // On narrow screens rows stack into labelled blocks (CSS .tbl-stack), so no column is pushed off-screen; opts.stack === false keeps a grid.
  return h('div', { class: `tbl-wrap${opts.stack === false ? '' : ' tbl-stack'}` }, h('table', null,
    h('thead', null, h('tr', null, cols.map(c => h('th', null, c.label)))),
    h('tbody', null, rows.map(r => h('tr', null, cols.map(c => h('td', { class: c.class, 'data-label': c.label || null }, c.render ? c.render(r) : (r[c.key] ?? '—'))))))));
}

export function tabs(container, items, initial) {
  const bar = h('div', { class: 'tabs', role: 'tablist' });
  const body = h('div');
  let latest = 0;   // a slower, earlier tab must not overwrite the tab the user picked afterwards
  const show = async (key) => {
    const mine = ++latest;
    bar.querySelectorAll('button').forEach(b => {
      const active = b.dataset.k === key;
      b.classList.toggle('active', active);
      b.setAttribute('aria-selected', String(active));
    });
    const loadTimer = setTimeout(() => { if (mine === latest) clear(body).append(h('div', { class: 'muted', style: 'padding:12px 4px' }, 'Loading…')); }, 80);
    try { const node = await items.find(i => i.key === key).render(); clearTimeout(loadTimer); if (mine === latest) clear(body).append(node); }
    catch (e) { clearTimeout(loadTimer); if (mine === latest) clear(body).append(errorBox(e)); }
  };
  items.forEach(i => bar.append(h('button', { type: 'button', role: 'tab', 'data-k': i.key, onclick: () => show(i.key) }, i.label)));
  container.append(bar, body);
  show(initial || items[0].key);
  return { show };
}

export function modal({ title, body, actions = [], wide = false }) {
  const root = document.getElementById('modal-root');
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  const close = () => { document.removeEventListener('keydown', onKey); back.remove(); };
  document.addEventListener('keydown', onKey);
  const back = h('div', { class: 'modal-back', onclick: (e) => { if (e.target === back) close(); } },
    h('div', { class: `modal ${wide ? 'wide' : ''}`, role: 'dialog', 'aria-modal': 'true' },
      h('header', null, h('h2', null, title), h('button', { type: 'button', class: 'x', 'aria-label': 'Close', onclick: close }, '×')),
      h('div', { class: 'body' }, body),
      actions.length ? h('footer', null, actions.map(a => h('button', {
        type: 'button',
        class: `btn ${a.kind || ''}`, onclick: async (e) => {
          e.target.disabled = true;
          try { const keep = await a.onClick(close); if (keep === false) e.target.disabled = false; }
          catch (err) { e.target.disabled = false; toast(err.message, 'bad', 6500); }
        } }, a.label))) : null));
  root.append(back);
  return { close };
}

export function confirmDialog(title, message, confirmLabel = 'Confirm', kind = 'primary') {
  return new Promise((resolve) => {
    let done = false;
    const m = modal({ title, body: typeof message === 'string' ? h('p', null, message) : message, actions: [
      { label: 'Cancel', onClick: (close) => { done = true; close(); resolve(false); } },
      { label: confirmLabel, kind, onClick: (close) => { done = true; close(); resolve(true); } }] });
    new MutationObserver((_, o) => { if (!document.body.contains(document.querySelector('.modal-back')) && !done) { done = true; resolve(false); o.disconnect(); } })
      .observe(document.getElementById('modal-root'), { childList: true });
  });
}

let fieldSeq = 0;
export function field(label, input, hint) {
  const ctl = input && input.matches && input.matches('input,select,textarea') ? input : (input && input.querySelector ? input.querySelector('input,select,textarea') : null);
  let forId = ctl ? ctl.id : null;
  if (ctl && !forId) { forId = `gc-f-${++fieldSeq}`; ctl.id = forId; }
  return h('div', { class: 'field' }, h('label', forId ? { for: forId } : null, label), input, hint ? h('div', { class: 'hint' }, hint) : null);
}
export function select(options, value, attrs) { return h('select', attrs, options.map(o => { const [v, t] = Array.isArray(o) ? o : [o, o]; return h('option', { value: v, selected: String(v) === String(value) }, t); })); }

export function barChart(rows, { label, value, max, suffix = '' }) {
  const m = max ?? Math.max(1, ...rows.map(r => Number(r[value]) || 0));
  if (!rows.length) return emptyState('No data yet.');
  return h('div', { class: 'bars' }, rows.map(r => h('div', { class: 'br' },
    h('div', { class: 'lab', title: String(r[label]) }, String(r[label])),
    h('div', { class: 'bar' }, h('i', { style: `width:${Math.min(100, 100 * (Number(r[value]) || 0) / m)}%` })),
    h('div', { class: 'small muted tnum' }, `${r[value]}${suffix}`))));
}
export function stackBar(parts) {
  const total = parts.reduce((a, p) => a + p.n, 0) || 1;
  const colors = ['#4F46E5', '#0EA5E9', '#059669', '#D97706', '#DC2626', '#64748B'];
  return h('div', null, h('div', { class: 'stack' }, parts.map((p, i) => h('i', { style: `width:${100 * p.n / total}%;background:${colors[i % colors.length]}`, title: `${p.label}: ${p.n}` }))),
    h('div', { class: 'row small muted tnum', style: 'margin-top:8px' }, parts.map((p, i) => h('span', null, h('span', { style: `display:inline-block;width:9px;height:9px;border-radius:3px;background:${colors[i % colors.length]};margin-right:5px` }), `${p.label} ${p.n}`))));
}
export function statCard(label, value, sub, opts = {}) {
  const cls = `card stat${opts.interactive ? ' interactive' : ''}`;
  const attrs = { class: cls, id: opts.id || null, 'data-accent': opts.accent || null, ...(opts.attrs || {}) };
  return h('div', attrs,
    opts.icon ? h('div', { class: 'stat-top' }, h('div', { class: 'l' }, label), iconSpan(opts.icon)) : h('div', { class: 'l' }, label),
    opts.ring ? h('div', { class: 'stat-val-row' }, h('div', { class: 'v' }, value), opts.ring) : h('div', { class: 'v' }, value),
    opts.progress || null,
    sub ? h('div', { class: 's' }, sub) : null,
    opts.footer ? h('div', { class: 'stat-footer' }, opts.footer) : null);
}
export const pageHead = (title, sub, ...actions) => h('div', { class: 'page-head' },
  h('div', { class: 'page-head-inner' },
    h('div', null, h('h1', null, title), sub ? h('p', null, sub) : null),
    actions.length ? h('div', { class: 'right row' }, actions) : null));
export function errorBox(e) { return h('div', { class: 'alert bad', role: 'alert' }, e && e.friendly ? e.message : (e && e.message) || 'Something went wrong. Please try again.'); }
export function form(fields, onSubmit, submitLabel = 'Submit', extra) {
  const banner = h('div');
  const f = h('form', { novalidate: true, onsubmit: async (ev) => {
    ev.preventDefault(); const btn = f.querySelector('button[type=submit]'); btn.disabled = true; clearFieldErrors(f); clear(banner);
    try { await onSubmit(Object.fromEntries(new FormData(f).entries())); }
    catch (e) {
      const named = e.fields && Object.keys(e.fields).length;
      const allShown = named && showFieldErrors(f, e.fields);
      if (!named) banner.append(h('div', { class: 'alert bad', role: 'alert' }, e.message));
      else if (!allShown || e.fields && Object.keys(e.fields).length > 1) banner.append(h('div', { class: 'alert bad', role: 'alert' }, 'Please correct the highlighted fields and try again.'));
    } finally { btn.disabled = false; }
  } }, banner, h('div', { class: 'form-grid' }, fields), extra, h('button', { class: 'btn primary', type: 'submit' }, submitLabel));
  return f;
}
