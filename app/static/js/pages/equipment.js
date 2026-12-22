import { api, qs } from '../api.js';
import { h, clear, table, badge, tabs, modal, confirmDialog, toast, field, select, pageHead, fmtDate } from '../ui.js';

export async function render(root, ctx) {
  root.append(pageHead('Lab Equipment', 'Borrow and return equipment by barcode. Every movement is recorded in the custody trail.'));
  const holder = h('div'); root.append(holder);
  tabs(holder, [{ key: 'mine', label: 'My equipment', render: () => mine(ctx) }, { key: 'inv', label: 'Inventory', render: () => inventory(ctx) }, { key: 'log', label: 'Custody history', render: log }]);
}

async function mine(ctx) {
  const rows = await api.get('/api/req/equipment/mine');
  return table([{ label: 'Barcode', render: r => h('code', null, r.barcode) }, { label: 'Item', key: 'name' }, { label: 'Lab', key: 'lab' }, { label: 'Since', render: r => fmtDate(r.checkout_date) },
    { label: 'Due', render: r => h('span', null, fmtDate(r.due_date), ' ', r.overdue ? badge('overdue') : null) }, { label: 'Purpose', key: 'purpose' },
    { label: '', render: r => h('button', { type: 'button', class: 'btn sm', onclick: () => ret(r, ctx) }, 'Return') }], rows, { empty: 'You are not holding any equipment.', emptyIcon: 'equipment' });
}

function ret(r, ctx) {
  const cond = select(['good', 'fair', 'damaged'], 'good'); const note = h('input', { placeholder: 'Optional note' });
  modal({ title: `Return ${r.name}`, body: h('div', null, field('Condition on return', cond, 'Damaged items are moved to repair and flagged to lab staff.'), field('Note', note)),
    actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Return item', kind: 'primary', onClick: async (close) => { const x = await api.post(`/api/req/equipment/${r.barcode}/return`, { condition: cond.value, note: note.value }); close(); toast(x.message, 'ok'); ctx.refresh(); } }] });
}

async function inventory(ctx) {
  const [sum, initialRows] = await Promise.all([api.get('/api/req/equipment/summary'), api.get('/api/req/equipment?status=available')]);
  const wrap = h('div'); const out = h('div'); const count = h('div', { class: 'small muted tnum', style: 'margin:0 0 12px' });
  const q = h('input', { type: 'search', placeholder: 'Search item, model, barcode or lab…', 'aria-label': 'Search equipment' });
  const cat = select([['', 'All categories'], ...sum.categories.map(c => [c.category, `${c.category} (${c.available} available)`])], '', { 'aria-label': 'Filter by category' });
  const lab = select([['', 'All labs'], ...sum.labs.map(l => [l, l])], '', { 'aria-label': 'Filter by lab' });
  const st = select([['available', 'Available now'], ['', 'Any status'], ['in_custody', 'Borrowed'], ['under_repair', 'Under repair']], 'available', { 'aria-label': 'Filter by status' });
  function renderRows(rows) {
    count.textContent = `${rows.length} item${rows.length === 1 ? '' : 's'} shown · ${sum.available} of ${sum.total} available across ${sum.labs.length} labs`;
    clear(out).append(table([{ label: 'Item', render: r => h('div', null, h('b', null, r.name.replace(/ \(.*\)$/, '')), h('div', { class: 'small muted' }, r.model || '')) },
      { label: 'Barcode', render: r => h('code', null, r.barcode) }, { label: 'Qty', class: 'tnum', render: r => r.quantity > 1 ? `${r.quantity} ${r.unit}` : '1' },
      { label: 'Lab', key: 'lab' }, { label: 'Category', key: 'category' }, { label: 'Condition', render: r => badge(r.condition) },
      { label: 'Status', render: r => h('span', null, badge(r.status), r.status === 'in_custody' && r.due_date ? h('div', { class: 'small muted' }, `due ${fmtDate(r.due_date)}`) : null) },
      { label: '', render: r => r.status === 'available' && r.condition !== 'damaged' ? h('button', { type: 'button', class: 'btn sm primary', onclick: () => borrow(r) }, 'Borrow') : null }], rows, { empty: 'No equipment matches.', emptyIcon: 'equipment' }));
  }
  async function load() {
    renderRows(await api.get('/api/req/equipment' + qs({ q: q.value, status: st.value, category: cat.value, lab: lab.value })));
  }
  function borrow(r) {
    const purpose = h('input', { placeholder: 'e.g. Digital design lab project', maxlength: 255 }); const days = h('input', { type: 'number', min: 1, max: 14, value: 7 });
    modal({ title: `Borrow ${r.name}`, body: h('div', null, h('p', { class: 'small muted' }, `${r.barcode} · ${r.lab}`), r.description ? h('p', null, r.description) : null, field('Purpose', purpose), field('Loan period (days)', days, 'Up to 3 items at a time, for at most 14 days.')),
      actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Borrow', kind: 'primary', onClick: async (close) => { const x = await api.post(`/api/req/equipment/${r.barcode}/checkout`, { purpose: purpose.value, days: Number(days.value) }); close(); toast(x.message, 'ok', 7000); ctx.refresh(); } }] });
  }
  q.addEventListener('input', () => { clearTimeout(q._t); q._t = setTimeout(load, 250); }); [st, cat, lab].forEach(x => x.addEventListener('change', load));
  wrap.append(h('div', { class: 'card', style: 'padding:14px 16px' }, h('div', { class: 'row' }, h('div', { style: 'flex:1;min-width:220px' }, q), cat, lab, st)), count, out); renderRows(initialRows); return wrap;
}

async function log() {
  const rows = await api.get('/api/req/equipment/log');
  return table([{ label: 'When', render: r => new Date(r.at).toLocaleString() }, { label: 'Barcode', render: r => h('code', null, r.barcode) }, { label: 'Item', key: 'name' }, { label: 'Action', render: r => badge(r.action, r.action === 'checkout' ? 'warn' : 'ok') }, { label: 'Condition', key: 'condition' }, { label: 'Via', key: 'channel' }, { label: 'Note', key: 'note' }], rows, { empty: 'No custody events yet.', emptyIcon: 'equipment' });
}
