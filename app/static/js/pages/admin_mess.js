import { api, qs } from '../api.js';
import { h, put, clear, clearFieldErrors, showFieldErrors, table, badge, tabs, modal, confirmDialog, toast, field, select, pageHead, fmtDate, fmtDateTime, money, addDays } from '../ui.js';

export async function render(root, ctx) {
  root.append(pageHead('Mess Administration', 'Meal prices, monthly mess expenses, Cost-Per-IN finalization, payments, deposits, graduation clearance, attendance and menu.'));
  const holder = h('div'); root.append(holder);
  tabs(holder, [
    { key: 'x', label: 'Food expenditure', render: () => expenditure(ctx) },
    { key: 'r', label: 'Meal prices', render: () => mealPrices(ctx) },
    { key: 'e', label: 'Student estimates', render: estimates },
    { key: 'b', label: 'Billing & rates', render: () => billing(ctx) },
    { key: 'p', label: 'Payments to verify', render: () => payments(ctx) },
    { key: 'd', label: 'Security deposits', render: () => deposits(ctx) },
    { key: 'c', label: 'Final clearance', render: () => clearances(ctx) },
    { key: 'a', label: 'Attendance', render: attendance },
    { key: 'm', label: 'Menu & nutrition', render: menu },
    { key: 'f', label: 'Demand forecast', render: forecast },
    { key: 'g', label: 'Gate-pass sync', render: gate },
  ]);
}

async function mealPrices(ctx) {
  const rates = await api.get('/api/mess/admin/rates');
  const wrap = h('div');
  const today = new Date();
  const monthStart = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-01`;
  const eff = h('input', { type: 'date', value: monthStart, name: 'effective_from' });
  const bIn = h('input', { type: 'number', min: 0, step: '0.01', name: 'breakfast', placeholder: 'PKR', value: rates.effective_today.breakfast ?? '' });
  const lIn = h('input', { type: 'number', min: 0, step: '0.01', name: 'lunch', placeholder: 'PKR', value: rates.effective_today.lunch ?? '' });
  const dIn = h('input', { type: 'number', min: 0, step: '0.01', name: 'dinner', placeholder: 'PKR', value: rates.effective_today.dinner ?? '' });
  const card = h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, 'Meal price configuration')),
    h('p', { class: 'muted', style: 'margin-bottom:14px' }, 'Configure the per-meal prices used to calculate each student\'s dynamic Estimated Monthly Mess Bill (Σ Meal Count × Meal Price). Prices are stored persistently and never hard-coded.'),
    h('div', { class: 'grid g4', style: 'margin-bottom:14px' },
      field('Breakfast (PKR)', bIn),
      field('Lunch (PKR)', lIn),
      field('Dinner (PKR)', dIn),
      field('Effective from', eff)),
    h('button', { type: 'button', class: 'btn primary', onclick: async () => {
      const payload = {};
      for (const [k, inp] of [['breakfast', bIn], ['lunch', lIn], ['dinner', dIn]]) {
        if (inp.value !== '') {
          const val = Number(inp.value);
          if (Number.isNaN(val) || val < 0) return toast(`${k} price must be a non-negative number.`, 'bad');
          payload[k] = val;
        }
      }
      if (!Object.keys(payload).length) return toast('Enter at least one meal price.', 'bad');
      try {
        await api.put('/api/mess/admin/rates/bulk', { rates: payload, effective_from: eff.value || null });
        toast('Meal prices saved and applied to student estimates.', 'ok', 6000);
        ctx.refresh();
      } catch (e) { toast(e.message, 'bad', 7000); }
    } }, 'Save meal prices'));
  wrap.append(card);
  wrap.append(h('div', { class: 'card' },
    h('h2', null, 'Current active meal prices'),
    table([
      { label: 'Meal category', render: m => m[0].toUpperCase() + m.slice(1) },
      { label: 'Configured price (PKR)', class: 'tnum', render: m => rates.effective_today[m] == null ? badge('not configured', 'warn') : h('b', null, money(rates.effective_today[m])) },
    ], ['breakfast', 'lunch', 'dinner'])));
  if (rates.history.length) {
    wrap.append(h('div', { class: 'card' },
      h('h2', null, 'Price change history'),
      table([
        { label: 'Meal', key: 'meal_type' },
        { label: 'Price (PKR)', class: 'tnum', render: r => money(r.rate_pkr) },
        { label: 'Effective from', render: r => fmtDate(r.effective_from) },
        { label: 'Configured by', key: 'set_by' },
      ], rates.history)));
  }
  return wrap;
}

async function billing(ctx) {
  const [rates, sum, dues] = await Promise.all([api.get('/api/mess/admin/rates'), api.get('/api/mess/admin/summary'), api.get('/api/mess/admin/dues')]);
  const wrap = h('div');
  const mode = h('select', null, [['shared_cost', 'Shared cost (food expenditure shared by days in)'], ['per_meal', 'Per meal (rate for breakfast/lunch/dinner)'], ['per_day', 'Per day (one daily rate)']].map(([v, t]) => h('option', { value: v, selected: v === rates.billing_mode }, t)));
  const now = new Date();
  const monthStart = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-01`;
  const meal = select(['breakfast', 'lunch', 'dinner', 'daily'], rates.billing_mode === 'per_day' ? 'daily' : 'breakfast'); const rate = h('input', { type: 'number', min: 0, step: '0.01', placeholder: 'PKR' }); const eff = h('input', { type: 'date', value: monthStart });
  wrap.append(h('div', { class: 'grid g4' }, h('div', { class: 'card stat' }, h('div', { class: 'l' }, 'Invoiced'), h('div', { class: 'v' }, money(sum.invoiced_pkr))), h('div', { class: 'card stat' }, h('div', { class: 'l' }, 'Collected'), h('div', { class: 'v' }, money(sum.collected_pkr))),
    h('div', { class: 'card stat' }, h('div', { class: 'l' }, 'Outstanding'), h('div', { class: 'v' }, money(sum.outstanding_pkr))), h('div', { class: 'card stat' }, h('div', { class: 'l' }, 'Deposits held'), h('div', { class: 'v' }, money(sum.deposits_held_pkr)))));
  wrap.append(h('div', { class: 'card' }, h('h2', null, 'Mess charges'), rates.configured ? null : h('div', { class: 'alert warn' }, 'Rates for the current billing mode are not set yet, so invoices cannot be calculated.'),
    h('div', { class: 'row', style: 'margin-bottom:10px' }, h('div', { style: 'width:340px' }, field('Billing basis', mode)), h('button', { class: 'btn', onclick: async () => { try { await api.put('/api/admin/settings/mess_billing_mode', { value: mode.value }); toast('Billing basis updated.', 'ok'); ctx.refresh(); } catch (e) { toast(e.message, 'bad'); } } }, 'Save basis')),
    table([{ label: 'Meal', render: m => m }, { label: 'Rate in force today (PKR)', render: m => rates.effective_today[m] == null ? h('span', { class: 'muted' }, 'not set') : rates.effective_today[m] }], ['breakfast', 'lunch', 'dinner', 'daily']),
    h('div', { class: 'row', style: 'margin-top:12px;align-items:flex-end' }, h('div', { style: 'width:150px' }, field('Meal', meal)), h('div', { style: 'width:140px' }, field('Rate (PKR)', rate)), h('div', { style: 'width:170px' }, field('Effective from', eff)),
      h('button', { class: 'btn primary', style: 'margin-bottom:12px', onclick: async () => { try { await api.put('/api/mess/admin/rates', { meal_type: meal.value, rate_pkr: Number(rate.value), effective_from: eff.value }); toast('Rate saved.', 'ok'); ctx.refresh(); } catch (e) { toast(e.message, 'bad', 7000); } } }, 'Set rate')),
    h('p', { class: 'small muted' }, 'Rates are versioned by effective date and cannot be changed retroactively once invoices exist for that period. Each meal is priced at the rate in force on the day it was eaten.'),
    rates.history.length ? table([{ label: 'Meal', key: 'meal_type' }, { label: 'Rate', key: 'rate_pkr' }, { label: 'Effective', render: r => fmtDate(r.effective_from) }, { label: 'Set by', key: 'set_by' }], rates.history) : null));
  const month = h('input', { type: 'month', value: addDays(-28).slice(0, 7) });
  wrap.append(h('div', { class: 'card' }, h('h2', null, 'Monthly invoices'), h('div', { class: 'row' }, h('div', { style: 'width:190px' }, month),
    h('button', { class: 'btn primary', onclick: async () => { if (!(await confirmDialog('Generate invoices?', `Creates one immutable invoice per student who ate in ${month.value}. Existing invoices are never duplicated.`, 'Generate'))) return; try { const r = await api.post('/api/mess/admin/invoices/generate', { month: month.value }); toast(`${r.created} invoice(s) created; ${r.already_invoiced_or_no_meals} skipped.`, 'ok', 7000); ctx.refresh(); } catch (e) { toast(e.message, 'bad', 8000); } } }, 'Generate invoices for month'),
    h('span', { class: 'small muted' }, 'Also generated automatically after each month ends (once rates exist).')), h('div', { style: 'margin-top:12px', id: 'inv-list' })));
  const list = wrap.querySelector('#inv-list');
  const invs = await api.get('/api/mess/admin/invoices');
  list.append(table([{ label: 'Invoice', render: i => h('b', null, i.invoice_no) }, { label: 'Student', render: i => `${i.full_name} (${i.user_id})` }, { label: 'Days', key: 'days_count' }, { label: 'Total', render: i => money(i.total_pkr) }, { label: 'Paid', render: i => money(i.paid_pkr) }, { label: 'Balance', render: i => money(i.balance_pkr) }, { label: 'Status', render: i => badge(i.status, { unpaid: 'warn', partial: 'info', paid: 'ok' }[i.status]) },
    { label: '', render: i => h('button', { class: 'btn sm', onclick: () => adjust(i) }, 'Adjust') }], invs.slice(0, 100), { empty: 'No invoices generated yet.' }));
  wrap.append(h('div', { class: 'card' }, h('h2', null, 'Outstanding dues by student'), table([{ label: 'Student', render: d => `${d.full_name} (${d.user_id})` }, { label: 'Outstanding', render: d => money(d.outstanding_pkr) }, { label: 'Overdue', render: d => money(d.overdue_pkr) }, { label: 'Invoices', key: 'invoices' }], dues, { empty: 'No outstanding dues.' })));
  function adjust(i) {
    const amt = h('input', { type: 'number', step: '0.01', placeholder: 'e.g. -120 for a credit' }); const why = h('input', { placeholder: 'Reason (required, audited)', maxlength: 255 });
    modal({ title: `Adjust ${i.invoice_no}`, body: h('div', null, h('div', { class: 'alert warn' }, 'The original invoice stays unchanged; an authorised, audited adjustment is added. Positive = extra charge, negative = credit.'), field('Adjustment (PKR)', amt), field('Reason', why)),
      actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Apply adjustment', kind: 'primary', onClick: async (close) => { await api.post(`/api/mess/admin/invoices/${i.invoice_no}/adjust`, { amount_pkr: Number(amt.value), reason: why.value }); close(); toast('Adjustment recorded.', 'ok'); ctx.refresh(); } }] });
  }
  return wrap;
}

async function payments(ctx) {
  const rows = await api.get('/api/mess/admin/payments?status=submitted');
  return table([{ label: 'Submitted', render: p => fmtDateTime(p.submitted_at) }, { label: 'Student', render: p => `${p.full_name} (${p.user_id})` }, { label: 'Invoice', key: 'invoice_no' }, { label: 'Amount', render: p => money(p.amount_pkr) }, { label: 'Reference', key: 'reference' }, { label: 'Via', key: 'channel' },
    { label: '', render: p => h('span', { class: 'row' }, h('button', { class: 'btn sm primary', onclick: () => decide(p, true) }, 'Verify'), h('button', { class: 'btn sm danger', onclick: () => decide(p, false) }, 'Reject')) }], rows, { empty: 'No receipts awaiting verification.' });
  function decide(p, approve) { const note = h('input', { placeholder: approve ? 'Note (optional)' : 'Reason shown to the student' });
    modal({ title: `${approve ? 'Verify' : 'Reject'} receipt ${p.reference}`, body: h('div', null, h('p', null, `${money(p.amount_pkr)} against ${p.invoice_no}. Confirm only after checking the bank record.`), field('Note', note)),
      actions: [{ label: 'Cancel', onClick: c => c() }, { label: approve ? 'Verify payment' : 'Reject', kind: approve ? 'primary' : 'danger', onClick: async (close) => { await api.post(`/api/mess/admin/payments/${p.payment_id}/verify`, { approve, note: note.value }); close(); toast('Recorded.', 'ok'); ctx.refresh(); } }] }); }
}

async function deposits(ctx) {
  const [rows, pend, st] = await Promise.all([api.get('/api/mess/admin/deposits'), api.get('/api/mess/admin/deposits/pending'), api.get('/api/admin/settings')]);
  const cfg = st.find(s => s.key === 'mess_deposit_amount'); const amt = h('input', { type: 'number', min: 0, value: cfg.value, style: 'width:160px' });
  const wrap = h('div');
  wrap.append(h('div', { class: 'card' }, h('h2', null, 'Security deposit amount'), h('p', { class: 'muted' }, 'Refundable deposit held for the student\'s whole stay (not prepaid meals). 0 means not configured. Changing it does not alter existing student records.'),
    h('div', { class: 'row' }, amt, h('button', { class: 'btn primary', onclick: async () => { try { await api.put('/api/admin/settings/mess_deposit_amount', { value: amt.value }); toast('Deposit amount saved.', 'ok'); ctx.refresh(); } catch (e) { toast(e.message, 'bad'); } } }, 'Save'))));
  if (pend.length) wrap.append(h('div', { class: 'card' }, h('h2', null, 'Deposit payments awaiting verification'), table([{ label: 'Student', render: t => `${t.full_name} (${t.user_id})` }, { label: 'Amount', render: t => money(t.amount_pkr) }, { label: 'Reference', key: 'reference' }, { label: 'Recorded', render: t => fmtDateTime(t.recorded_at) },
    { label: '', render: t => h('span', { class: 'row' }, h('button', { class: 'btn sm primary', onclick: async () => { await api.post(`/api/mess/admin/deposit-txns/${t.txn_id}/verify`, { approve: true }); toast('Verified.', 'ok'); ctx.refresh(); } }, 'Verify'), h('button', { class: 'btn sm danger', onclick: async () => { await api.post(`/api/mess/admin/deposit-txns/${t.txn_id}/verify`, { approve: false }); toast('Rejected.', 'ok'); ctx.refresh(); } }, 'Reject')) }], pend)));
  wrap.append(h('div', { class: 'card' }, h('h2', null, 'Student deposit records'), table([{ label: 'Student', render: d => `${d.full_name} (${d.user_id})` }, { label: 'Status', render: d => badge(d.status.replace('_', ' '), { paid: 'ok', partial: 'info', unpaid: 'warn' }[d.status]) }, { label: 'Required', render: d => money(d.original_deposit_pkr) }, { label: 'Verified paid', render: d => money(d.verified_paid_pkr) },
    { label: 'Refundable', render: d => money(d.refundable_balance_pkr) }, { label: 'Dues', render: d => money(d.outstanding_bills_pkr) },
    { label: '', render: d => h('span', { class: 'row' }, h('button', { class: 'btn sm', onclick: () => detail(d) }, 'View'), h('button', { class: 'btn sm primary', onclick: () => record(d) }, 'Record payment')) }], rows)));
  async function detail(d) { const x = await api.get(`/api/mess/admin/deposits/${d.user_id}`);
    modal({ title: `Deposit — ${d.full_name}`, wide: true, body: table([{ label: 'Date', render: t => fmtDateTime(t.recorded_at) }, { label: 'Type', render: t => t.kind.replace('_', ' ') }, { label: 'Amount', render: t => money(t.amount_pkr) }, { label: 'Reference', render: t => t.reference || '—' }, { label: 'Status', render: t => badge(t.status) }, { label: 'Verified by', render: t => t.verified_by_name || '—' }], x.transactions, { empty: 'No transactions.' }) }); }
  function record(d) { const a = h('input', { type: 'number', step: '0.01', min: 0 }); const ref = h('input', { placeholder: 'Bank / receipt reference' }); const v = select([['false', 'Pending verification'], ['true', 'Verified']], 'false');
    modal({ title: `Record deposit payment — ${d.full_name}`, body: h('div', null, field('Amount (PKR)', a), field('Reference', ref), field('Verification', v)), actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Record', kind: 'primary', onClick: async (close) => { await api.post(`/api/mess/admin/deposits/${d.user_id}/payments`, { amount_pkr: Number(a.value), reference: ref.value, verified: v.value === 'true' }); close(); toast('Recorded.', 'ok'); ctx.refresh(); } }] }); }
  return wrap;
}

async function clearances(ctx) {
  const rows = await api.get('/api/mess/admin/clearances');
  const w = h('div');
  w.append(h('div', { class: 'alert info' }, 'Graduation & Departure Clearance (Administrator Restricted): Final mess clearance is disabled for regular enrolled students. Mess Office staff initiate, review, settle (netting unpaid dues against the security deposit), and record cash refunds for graduating or departing students here.'));
  const sid = h('input', { placeholder: 'Graduating student ID (e.g. 2024405)', maxlength: 10 });
  const note = h('input', { placeholder: 'Graduation / departure clearance note', maxlength: 255 });
  w.append(h('div', { class: 'card' },
    h('h2', null, 'Initiate graduation clearance'),
    h('div', { class: 'row', style: 'align-items:flex-end;flex-wrap:wrap;gap:10px' },
      h('div', { style: 'width:220px' }, field('Student ID', sid)),
      h('div', { style: 'flex:1;min-width:220px' }, field('Note', note)),
      h('button', { type: 'button', class: 'btn primary', style: 'margin-bottom:12px', onclick: async () => {
        if (!sid.value.trim()) return toast('Enter a student ID.', 'bad');
        try { const r = await api.post('/api/mess/admin/clearances/initiate', { student_id: sid.value.trim(), note: note.value }); toast(r.message || 'Clearance initiated.', 'ok', 6000); ctx.refresh(); }
        catch (e) { toast(e.message, 'bad', 7000); }
      } }, 'Initiate clearance'))));
  w.append(table([{ label: '#', key: 'clearance_id' }, { label: 'Student', render: c => `${c.full_name} (${c.user_id})` }, { label: 'Requested', render: c => fmtDateTime(c.requested_at) }, { label: 'Deposit', render: c => money(c.deposit_balance_pkr) }, { label: 'Dues', render: c => money(c.outstanding_pkr) }, { label: 'Refundable', render: c => money(c.refundable_pkr) }, { label: 'Additional due', render: c => money(c.additional_due_pkr) }, { label: 'Status', render: c => badge(c.status, { requested: 'warn', approved: 'info', settled: 'info', returned: 'ok', rejected: 'bad' }[c.status]) },
    { label: '', render: c => c.status === 'requested' ? h('span', { class: 'row' }, h('button', { class: 'btn sm primary', onclick: () => review(c, true) }, 'Approve'), h('button', { class: 'btn sm danger', onclick: () => review(c, false) }, 'Reject'))
      : c.status === 'approved' ? h('button', { class: 'btn sm primary', onclick: async () => { const p = await api.get(`/api/mess/admin/clearances/preview/${c.user_id}`); if (!(await confirmDialog('Process settlement?', `Deduct PKR ${(p.deposit_balance_pkr - p.refundable_pkr).toFixed(2)} of dues from the deposit; refundable PKR ${p.refundable_pkr.toFixed(2)}; student still owes PKR ${p.additional_due_pkr.toFixed(2)}.`, 'Settle'))) return; try { const r = await api.post(`/api/mess/admin/clearances/${c.clearance_id}/settle`); toast(`Settled. Refundable PKR ${r.refundable_pkr.toFixed(2)}.`, 'ok', 7000); ctx.refresh(); } catch (e) { toast(e.message, 'bad', 8000); } } }, 'Settle')
      : c.status === 'settled' && c.refundable_pkr > 0 ? h('button', { class: 'btn sm', onclick: () => returned(c) }, 'Record refund returned') : null }], rows, { empty: 'No clearance requests.' }));
  function review(c, approve) { const n = h('input', { placeholder: 'Note' }); modal({ title: `${approve ? 'Approve' : 'Reject'} clearance #${c.clearance_id}`, body: field('Note', n), actions: [{ label: 'Cancel', onClick: x => x() }, { label: approve ? 'Approve' : 'Reject', kind: approve ? 'primary' : 'danger', onClick: async (close) => { await api.post(`/api/mess/admin/clearances/${c.clearance_id}/review`, { approve, note: n.value }); close(); toast('Recorded.', 'ok'); ctx.refresh(); } }] }); }
  function returned(c) { const r = h('input', { placeholder: 'Cheque / transfer reference' }); modal({ title: `Refund returned — clearance #${c.clearance_id}`, body: field('Refund reference', r, `Refundable amount: ${money(c.refundable_pkr)}`), actions: [{ label: 'Record', kind: 'primary', onClick: async (close) => { await api.post(`/api/mess/admin/clearances/${c.clearance_id}/return`, { return_reference: r.value }); close(); toast('Refund recorded.', 'ok'); ctx.refresh(); } }] }); }
  return w;
}

async function attendance() {
  const date = h('input', { type: 'date', value: addDays(0) }); const out = h('div');
  async function load() { const r = await api.get('/api/mess/admin/attendance' + qs({ date: date.value }));
    clear(out).append(h('div', { class: 'row', style: 'margin:10px 0' }, Object.entries(r.counts).map(([k, v]) => badge(`${k}: ${v}`, 'info'))), table([{ label: 'Time', render: e => fmtDateTime(e.created_at) }, { label: 'Student', render: e => `${e.full_name} (${e.user_id})` }, { label: 'Meal', key: 'meal_type' }, { label: 'Status', render: e => badge(e.status) }, { label: 'Source', key: 'source' }], r.entries, { empty: 'No entries for this date.' })); }
  date.addEventListener('change', load); const w = h('div', null, h('div', { style: 'width:200px' }, date), out); await load(); return w;
}

async function menu() {
  const r = await api.get('/api/mess/menu');
  return h('div', { class: 'grid g3' }, r.meals.map(m => {
    const f = { items: h('textarea', null, m.items.join(', ')), calories: h('input', { type: 'number', value: m.calories }), protein_g: h('input', { type: 'number', value: m.protein_g }), carbs_g: h('input', { type: 'number', value: m.carbs_g }), fat_g: h('input', { type: 'number', value: m.fat_g }), allergens: h('input', { value: m.allergens.join(', ') }) };
    return h('div', { class: 'card' }, h('h2', null, m.meal_period), field('Items', f.items), h('div', { class: 'form-grid' }, field('kcal', f.calories), field('Protein g', f.protein_g), field('Carbs g', f.carbs_g), field('Fat g', f.fat_g)), field('Allergens', f.allergens),
      h('button', { class: 'btn primary', onclick: async () => { try { await api.put(`/api/mess/admin/menu/${m.meal_period}`, { items: f.items.value, calories: +f.calories.value, protein_g: +f.protein_g.value, carbs_g: +f.carbs_g.value, fat_g: +f.fat_g.value, allergens: f.allergens.value }); toast('Menu saved.', 'ok'); } catch (e) { toast(e.message, 'bad'); } } }, 'Save'));
  }));
}

async function forecast() {
  const date = h('input', { type: 'date', value: addDays(1) }); const out = h('div');
  async function go() { const rows = await Promise.all(['breakfast', 'lunch', 'dinner'].map(m => api.get('/api/mess/forecast' + qs({ meal: m, date: date.value }))));
    clear(out).append(table([{ label: 'Meal', key: 'meal' }, { label: 'Enrolled', key: 'enrolled_students' }, { label: 'Away', key: 'approved_mess_outs' }, { label: 'Predicted', render: r => h('b', null, r.predicted_headcount) }, { label: 'Produce', key: 'recommended_production' }, { label: 'Waste avoided', render: r => `${r.estimated_overproduction_avoided_pct}%` }, { label: 'Method', render: r => h('span', { class: 'small' }, r.method) }], rows), h('p', { class: 'small muted' }, rows[0].note)); }
  date.addEventListener('change', go); const w = h('div', null, h('div', { style: 'width:200px;margin-bottom:12px' }, date), out); await go(); return w;
}

async function gate() {
  const f = { user_id: h('input', { placeholder: 'Student ID' }), leave_start: h('input', { type: 'date', value: addDays(1) }), leave_end: h('input', { type: 'date', value: addDays(4) }), destination: h('input', { placeholder: 'Destination' }), external_ref: h('input', { placeholder: 'Gate controller reference (optional)' }) };
  return h('div', { class: 'card' }, h('h2', null, 'Gate-pass synchronisation'), h('div', { class: 'alert info' }, 'Gate-passes are received from the campus security gate system. Use this form to record one manually. They are for reference only and do not affect billing.'),
    h('div', { class: 'form-grid' }, field('Student ID', f.user_id), field('Destination', f.destination), field('Leave from', f.leave_start), field('Leave to', f.leave_end), field('External reference', f.external_ref)),
    h('button', { class: 'btn primary', onclick: async () => { try { await api.post('/api/mess/gate-pass-sync', { user_id: f.user_id.value.trim(), leave_start: f.leave_start.value, leave_end: f.leave_end.value, destination: f.destination.value || null, external_ref: f.external_ref.value || null, approved: true }); toast('Gate-pass synchronised.', 'ok'); } catch (e) { toast(e.message, 'bad'); } } }, 'Sync gate-pass'));
}


// Monthly mess expenses (numerator) and total valid meal IN count (denominator) for Cost-Per-IN finalization.
async function expenditure(ctx) {
  const rows = await api.get('/api/mess/admin/expenses-overview'); const wrap = h('div');
  const now = new Date(); const cur = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
  const month = h('input', { name: 'month', type: 'month', value: cur });
  const amount = h('input', { name: 'amount_pkr', type: 'number', min: 0, step: '0.01', placeholder: 'Total monthly mess expenses (PKR)' });
  const totalIns = h('input', { name: 'total_in_count', type: 'number', min: 0, step: '1', placeholder: 'Leave blank to use verified DB IN count' });
  const note = h('input', { name: 'description', maxlength: 200, placeholder: 'Optional expense breakdown / notes' });
  const box = h('div', { class: 'card' }, h('h2', null, 'Record monthly mess expenses'),
    h('p', { class: 'muted' }, 'Enter total monthly mess expenses and review the total valid meal IN count. Once you finalize the month, Actual Bill = (Total Expenses ÷ Total Valid Meal INs) × Student\'s Valid Meal INs. Actual bills stay hidden from students until finalized.'),
    h('div', { class: 'form-grid' }, field('Billing month', month), field('Total monthly expenses (PKR)', amount), field('Verified total meal IN count (optional)', totalIns, 'Defaults automatically to verified consumed meal INs recorded in the database'), field('Notes / breakdown', note)),
    h('button', { type: 'button', class: 'btn primary', onclick: async () => {
      clearFieldErrors(box);
      try {
        const body = { month: month.value, amount_pkr: amount.value === '' ? null : Number(amount.value), description: note.value };
        if (totalIns.value !== '') body.total_in_count = parseInt(totalIns.value, 10);
        const r = await api.post('/api/mess/admin/expenses', body);
        toast(`Recorded. Preview Cost per IN: ${r.cost_per_in_pkr == null ? 'pending (0 valid meal INs recorded)' : money(r.cost_per_in_pkr) + '/IN'}.`, 'ok', 7000); ctx.refresh();
      }
      catch (e) { if (e.fields && showFieldErrors(box, e.fields)) return; toast(e.message, 'bad', 7000); } } }, 'Record expenditure'));
  wrap.append(box);
  wrap.append(h('div', { class: 'card' }, h('h2', null, 'Monthly expenses & finalization'), table([
    { label: 'Month', render: r => h('b', null, r.label) },
    { label: 'Total expenses', class: 'tnum', render: r => r.total_food_expenditure_pkr == null ? h('span', { class: 'muted' }, 'not recorded') : money(r.total_food_expenditure_pkr) },
    { label: 'Total valid INs', class: 'tnum', render: r => h('span', null, r.total_monthly_in_count, r.custom_in_count != null && r.custom_in_count !== r.db_monthly_in_count ? h('div', { class: 'small muted' }, `DB: ${r.db_monthly_in_count}`) : null) },
    { label: 'Students', key: 'students_using_mess', class: 'tnum' },
    { label: 'Cost per IN', class: 'tnum', render: r => r.cost_per_in_pkr == null ? '—' : h('b', null, `${money(r.cost_per_in_pkr)}/IN`) },
    { label: 'Status', render: r => badge(r.status, { finalized: 'ok', recorded: 'info', 'not recorded': 'mute' }[r.status]) },
    { label: 'Recorded by', render: r => r.recorded ? h('div', null, r.recorded_by || '—', h('div', { class: 'small muted' }, fmtDateTime(r.recorded_at), r.revisions ? ` · ${r.revisions} correction(s)` : '')) : '—' },
    { label: '', class: 'nowrap', render: r => r.recorded && r.status !== 'finalized'
      ? h('span', { class: 'row' },
          h('button', { type: 'button', class: 'btn sm', onclick: () => correct(r) }, 'Correct'),
          h('button', { type: 'button', class: 'btn sm primary', onclick: () => finalize(r) }, 'Finalize month'))
      : r.status === 'finalized' ? h('span', { class: 'small muted' }, 'finalized') : null }], rows)));
  const hist = await api.get('/api/mess/admin/expenses');
  wrap.append(h('div', { class: 'card' }, h('h2', null, 'Record history (nothing is overwritten)'), table([{ label: 'Month', render: e => String(e.period).slice(0, 7) }, { label: 'Amount', render: e => money(e.amount_pkr) }, { label: 'Valid INs', class: 'tnum', render: e => e.total_in_count ?? 'DB auto' }, { label: 'State', render: e => badge(e.status, e.status === 'active' ? 'ok' : 'mute') },
    { label: 'By', render: e => e.recorded_by_name || e.recorded_by }, { label: 'When', render: e => fmtDateTime(e.recorded_at) }, { label: 'Correction reason', render: e => e.correction_reason || '—' }], hist, { empty: 'No expenditure recorded yet.' })));
  async function finalize(r) {
    if (r.total_monthly_in_count <= 0) return toast('Cannot finalize a month with 0 valid meal IN records.', 'bad', 6000);
    if (!(await confirmDialog(`Finalize ${r.label} billing?`,
      `Total Expenses: ${money(r.total_food_expenditure_pkr)} ÷ ${r.total_monthly_in_count} valid meal IN(s) = ${money(r.cost_per_in_pkr)}/IN. This creates immutable actual-bill invoices and makes the Actual Bill visible to students.`,
      'Finalize month'))) return;
    try {
      const res = await api.post(`/api/mess/admin/months/${r.month}/finalize`, {});
      toast(`Finalized ${r.label}: ${res.created} invoice(s) generated at ${money(res.cost_per_in_pkr)}/IN.`, 'ok', 7000);
      ctx.refresh();
    } catch (e) { toast(e.message, 'bad', 8000); }
  }
  function correct(r) {
    const a = h('input', { name: 'amount_pkr', type: 'number', min: 0, step: '0.01', value: r.total_food_expenditure_pkr });
    const ins = h('input', { name: 'total_in_count', type: 'number', min: 0, step: '1', value: r.custom_in_count ?? '', placeholder: `DB auto (${r.db_monthly_in_count})` });
    const why = h('input', { name: 'reason', maxlength: 300, placeholder: 'Why is the figure being corrected?' });
    const body = h('div', null, h('p', null, `The current figure for ${r.label} (${money(r.total_food_expenditure_pkr)}) will be kept in the history as superseded.`), field('Corrected total (PKR)', a), field('Verified total meal INs (optional)', ins), field('Reason', why));
    modal({ title: `Correct ${r.label}`, body, actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Save correction', kind: 'primary', onClick: async (close) => {
      clearFieldErrors(body);
      try {
        const payload = { amount_pkr: a.value === '' ? null : Number(a.value), reason: why.value };
        if (ins.value !== '') payload.total_in_count = parseInt(ins.value, 10);
        await api.put(`/api/mess/admin/expenses/${r.month}`, payload); close(); toast('Correction recorded.', 'ok'); ctx.refresh();
      }
      catch (e) { if (e.fields && showFieldErrors(body, e.fields)) return false; throw e; } } }] });
  }
  return wrap;
}


// Every student's estimated and (once finalized) actual monthly bill, computed strictly by the backend.
const EST_LABEL = { estimated: 'estimated', not_participating: 'no valid INs', unavailable: 'prices not set', finalized: 'finalized' };
const EST_KIND = { estimated: 'info', not_participating: 'mute', unavailable: 'warn', finalized: 'ok' };
async function estimates() {
  const now = new Date(); const wrap = h('div'); const head = h('div'); const list = h('div'); let data = null, seq = 0;
  const month = h('input', { name: 'estimate_month', type: 'month', value: `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`, 'aria-label': 'Billing month' });
  const search = h('input', { name: 'estimate_search', type: 'search', placeholder: 'Name or registration no.', 'aria-label': 'Search students' });
  const status = select([['', 'All students'], ['estimated', 'Estimated'], ['not_participating', 'No valid INs'], ['unavailable', 'Prices not set'], ['finalized', 'Finalized']], '');
  const sort = select([['name', 'Sort: name'], ['reg', 'Sort: registration no.'], ['days', 'Sort: most meal INs'], ['amount', 'Sort: highest amount']], 'name');
  status.setAttribute('aria-label', 'Filter by status'); sort.setAttribute('aria-label', 'Sort students');
  const estCell = r => r.estimated_bill_pkr == null ? h('span', { class: 'muted' }, 'prices not set') : r.meals_total === 0 ? h('span', { class: 'muted' }, 'no charge') : money(r.estimated_bill_pkr);
  const actCell = r => r.actual_bill_pkr == null ? h('span', { class: 'muted' }, 'pending') : h('b', null, money(r.actual_bill_pkr));
  function drawList() {
    if (!data) return;
    const q = search.value.trim().toLowerCase();
    let rows = data.students.filter(r => (!status.value || r.status === status.value) && (!q || r.full_name.toLowerCase().includes(q) || r.registration_no.toLowerCase().includes(q)));
    const by = { name: (a, b) => a.full_name.localeCompare(b.full_name), reg: (a, b) => a.registration_no.localeCompare(b.registration_no), days: (a, b) => b.meals_total - a.meals_total || b.days_consumed - a.days_consumed, amount: (a, b) => (b.amount_pkr ?? -1) - (a.amount_pkr ?? -1) }[sort.value];
    rows = rows.slice().sort(by);
    put(list, h('p', { class: 'small muted', id: 'estimate-count' }, `${rows.length} of ${data.students.length} students shown`),
      table([{ label: 'Student', render: r => h('div', null, h('b', null, r.full_name), r.program ? h('div', { class: 'small muted' }, r.program) : null) }, { label: 'Reg. no.', key: 'registration_no', class: 'tnum' },
        { label: 'Valid meal INs', class: 'tnum', render: r => r.meals_total ? `${r.meals_total} (B ${r.meals.breakfast} · L ${r.meals.lunch} · D ${r.meals.dinner})` : '0' },
        { label: 'Estimated bill', class: 'tnum', render: estCell },
        { label: 'Actual bill', class: 'tnum', render: actCell },
        { label: 'Status', render: r => badge(EST_LABEL[r.status] || r.status, EST_KIND[r.status]) }], rows, { empty: 'No students match.' }));
  }
  async function load() {
    const mine = ++seq;
    try {
      const d = await api.get('/api/mess/admin/estimates' + qs({ month: month.value }));
      if (mine !== seq) return; data = d;
      const mr = d.meal_rates || {};
      const ratesStr = ['breakfast', 'lunch', 'dinner'].map(m => `${m[0].toUpperCase()}: ${mr[m] == null ? '—' : money(mr[m])}`).join(' · ');
      const calc = d.finalized
        ? h('div', { class: 'alert ok', id: 'estimate-summary' }, h('b', null, `${d.label} (Finalized): ${money(d.total_food_expenditure_pkr)} ÷ ${d.total_monthly_in_count} valid meal IN(s) = ${money(d.cost_per_in_pkr)}/IN. `), `Meal prices: ${ratesStr}.`)
        : h('div', { class: 'alert info', id: 'estimate-summary' }, h('b', null, `${d.label} (Estimated): `), `Active meal prices — ${ratesStr}. `, d.total_food_expenditure_pkr != null ? `Recorded expenses: ${money(d.total_food_expenditure_pkr)} (not finalized yet).` : 'Monthly expenses not finalized yet.');
      put(head, calc, h('div', { class: 'row', style: 'margin:8px 0;gap:8px;flex-wrap:wrap' }, Object.entries(d.counts).filter(([, n]) => n).map(([k, n]) => badge(`${EST_LABEL[k]}: ${n}`, EST_KIND[k]))));
      drawList();
    } catch (e) { if (mine === seq) put(head, h('div', { class: 'alert warn' }, e.message)); }
  }
  month.addEventListener('change', load); search.addEventListener('input', drawList); status.addEventListener('change', drawList); sort.addEventListener('change', drawList);
  wrap.append(h('div', { class: 'card' }, h('h2', null, 'Student estimated & actual monthly bills'),
    h('div', { class: 'form-grid' }, field('Billing month', month), field('Search', search), field('Status', status), field('Sort', sort)), head, list));
  load(); return wrap;
}
