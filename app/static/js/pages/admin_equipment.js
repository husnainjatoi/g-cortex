import { api, qs } from '../api.js';
import { h, clear, table, badge, tabs, modal, toast, field, select, pageHead, fmtDate } from '../ui.js';

export async function render(root, ctx) {
  root.append(pageHead('Equipment Inventory', 'Inventory, condition, custody and overdue tracking.'));
  const holder = h('div'); root.append(holder);
  tabs(holder, [{ key: 'i', label: 'Inventory & custody', render: () => inventory(ctx) }, { key: 'l', label: 'Custody log', render: log }]);
}
async function inventory(ctx) {
  const wrap = h('div'); const tbl = h('div'); const q = h('input', { type: 'search', placeholder: 'Search item, model, barcode or lab…' });
  const st = select([['', 'Any status'], 'available', 'in_custody', 'under_repair', 'retired'], '');
  function edit(e) {
    const isNew = !e;
    const f = { barcode: h('input', { value: e?.barcode || '', disabled: !isNew, placeholder: 'BAR-XXX-000' }), name: h('input', { value: e?.name || '' }), lab: h('input', { value: e?.lab || '' }), category: h('input', { value: e?.category || '' }), model: h('input', { value: e?.model || '' }), quantity: h('input', { type: 'number', min: 1, value: e?.quantity || 1 }), unit: h('input', { value: e?.unit || 'unit' }), description: h('textarea', null, e?.description || ''), condition: select(['good', 'fair', 'damaged'], e?.condition || 'good'), status: select(['available', 'under_repair', 'retired'], e && e.status !== 'in_custody' ? e.status : 'available') };
    modal({ title: isNew ? 'Add equipment' : `Edit ${e.barcode}`, body: h('div', { class: 'form-grid' }, field('Barcode', f.barcode), field('Name', f.name), field('Lab', f.lab), field('Category', f.category), field('Model', f.model), field('Quantity in this asset', f.quantity, 'e.g. 100 for an LED pack'), field('Unit', f.unit), field('Condition', f.condition), isNew || e.status === 'in_custody' ? h('div') : field('Status', f.status), h('div', { style: 'grid-column:1/-1' }, field('Description', f.description))),
      actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Save', kind: 'primary', onClick: async (close) => {
        const more = { model: f.model.value, quantity: Number(f.quantity.value) || 1, unit: f.unit.value || 'unit', description: f.description.value };
        if (isNew) await api.post('/api/req/equipment', { barcode: f.barcode.value, name: f.name.value, lab: f.lab.value, category: f.category.value, condition: f.condition.value, ...more });
        else await api.put(`/api/req/equipment/${e.barcode}`, { name: f.name.value, lab: f.lab.value, category: f.category.value, condition: f.condition.value, ...more, ...(e.status === 'in_custody' ? {} : { status: f.status.value }) }); close(); toast('Saved.', 'ok'); ctx.refresh(); } }] });
  }
  async function force(e) { const note = h('input', { placeholder: 'Condition note' }); modal({ title: `Record return of ${e.barcode}`, body: field('Note', note), actions: [{ label: 'Record return', kind: 'primary', onClick: async (close) => { await api.post(`/api/req/equipment/${e.barcode}/return`, { condition: 'good', note: note.value }); close(); toast('Return recorded.', 'ok'); ctx.refresh(); } }] }); }
  async function load() {
    const rows = await api.get('/api/req/equipment' + qs({ q: q.value, status: st.value }));
    clear(tbl).append(table([{ label: 'Barcode', render: r => h('code', null, r.barcode) }, { label: 'Item', key: 'name' }, { label: 'Qty', render: r => r.quantity > 1 ? `${r.quantity} ${r.unit}` : '1' }, { label: 'Lab', key: 'lab' }, { label: 'Condition', render: r => badge(r.condition) }, { label: 'Status', render: r => badge(r.status) },
      { label: 'Custodian', render: r => r.custodian_id ? h('span', null, `${r.custodian_name} (${r.custodian_id})`, h('div', { class: 'small muted' }, `due ${fmtDate(r.due_date)}`, r.overdue ? ' · overdue' : '')) : '—' },
      { label: '', render: r => h('span', { class: 'row' }, h('button', { class: 'btn sm', onclick: () => edit(r) }, 'Edit'), r.status === 'in_custody' ? h('button', { class: 'btn sm', onclick: () => force(r) }, 'Record return') : null) }], rows, { empty: 'No equipment matches.' }));
  }
  q.addEventListener('input', () => { clearTimeout(q._t); q._t = setTimeout(load, 250); }); st.addEventListener('change', load);
  wrap.append(h('div', { class: 'row', style: 'margin-bottom:12px' }, h('div', { style: 'flex:1;min-width:220px' }, q), st, h('button', { class: 'btn primary', onclick: () => edit(null) }, '+ Add equipment')), tbl);
  await load(); return wrap;
}
async function log() {
  const rows = await api.get('/api/req/equipment/log');
  return table([{ label: 'When', render: r => new Date(r.at).toLocaleString() }, { label: 'Barcode', key: 'barcode' }, { label: 'Item', key: 'name' }, { label: 'Student', render: r => r.full_name ? `${r.full_name} (${r.user_id})` : '—' }, { label: 'Action', render: r => badge(r.action, 'info') }, { label: 'Condition', key: 'condition' }, { label: 'Via', key: 'channel' }, { label: 'Note', key: 'note' }], rows, { empty: 'No custody events yet.' });
}
