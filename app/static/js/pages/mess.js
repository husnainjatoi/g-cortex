import { api, qs } from '../api.js';
import { h, put, clear, table, badge, tabs, modal, confirmDialog, toast, field, select, form, pageHead, fmtDate, fmtDateTime, money, addDays, errorBox, actionLink, iconSpan, statCard } from '../ui.js';

export async function render(root, ctx) {
  root.append(pageHead('Mess', 'Bills, payments, dining QR, meals and your refundable security deposit.'));
  const holder = h('div'); root.append(holder);
  tabs(holder, [
    { key: 'bill', label: 'My bill', render: () => bill(ctx) },
    { key: 'inv', label: 'Invoices & payments', render: () => invoices(ctx) },
    { key: 'dep', label: 'Security deposit', render: () => deposit(ctx) },
    { key: 'qr', label: 'Dining QR', render: qr },
    { key: 'meals', label: 'Meal attendance', render: meals },
    { key: 'menu', label: 'Menu, macros & allergens', render: menu },
    { key: 'out', label: 'Mess-out', render: () => messOut(ctx) },
  ]);
}

const statusKind = { unpaid: 'warn', partial: 'info', paid: 'ok' };

async function bill(ctx) {
  const b = await api.get('/api/mess/me/bill');
  const wrap = h('div'); const body = h('div');
  const draw = (b) => {
    const fin = Boolean(b.finalized || b.kind === 'finalized');
    const inCount = Number(b.total_in_count ?? b.meals_total ?? 0);
    const mealCounts = `${b.meals.breakfast} breakfast · ${b.meals.lunch} lunch · ${b.meals.dinner} dinner`;
    const periodText = b.billing_period ? `${b.billing_period.start} to ${b.billing_period.end}` : b.month;
    const estText = b.estimated_bill_pkr == null ? 'Prices not configured' : b.estimated_bill_pkr === 0 && inCount === 0 ? 'No charge' : money(b.estimated_bill_pkr);
    const actText = fin ? (b.actual_bill_pkr != null ? money(b.actual_bill_pkr) : 'No charge') : 'Pending finalization';
    const cpiText = fin && b.cost_per_in_pkr != null ? `${money(b.cost_per_in_pkr)} / IN` : 'Pending finalization';
    const estSub = b.missing_rates && b.missing_rates.length
      ? `Waiting for Mess Office prices: ${b.missing_rates.join(', ')}`
      : inCount === 0 ? 'No recorded valid meal INs this month'
        : `Calculated from ${inCount} valid meal IN(s) at configured meal prices`;
    const actSub = fin
      ? (b.invoice ? `${b.invoice.status} · balance ${money(b.invoice.balance_pkr)}` : 'Month finalized · no meals recorded')
      : 'Actual bill is published after the Mess Office finalizes monthly expenses';

    const priceRows = (b.estimate_lines || []).map(l => ({
      meal: l.label,
      count: l.count,
      rate: l.rate_pkr == null ? 'Not configured' : money(l.rate_pkr),
      subtotal: l.amount_pkr == null ? '—' : money(l.amount_pkr),
    }));

    put(body,
      fin
        ? h('div', { class: 'alert ok', id: 'billing-status-banner' },
            h('b', null, `Finalized monthly billing for ${b.month} (${periodText}). `),
            b.invoice ? `Invoice ${b.invoice.invoice_no} · Balance ${money(b.invoice.balance_pkr)} · ${b.invoice.status}.` : 'You had 0 valid meal INs for this period.')
        : h('div', { class: 'alert info', id: 'estimate-disclaimer' },
            h('b', null, `Estimated bill for ${b.month} (${periodText}) — not a finalized bill. `),
            b.disclaimer),
      h('div', { class: 'grid g4', style: 'margin-bottom:18px' },
        h('div', { class: 'card stat', id: 'bill-card', 'data-status': b.status, 'data-accent': 'mess' },
          h('div', { class: 'stat-top' }, h('div', { class: 'l' }, 'Estimated bill'), iconSpan('mess')),
          h('div', { class: 'v', id: 'bill-amount' }, estText),
          h('div', { class: 's', id: 'bill-basis' }, estSub)),
        h('div', { class: 'card stat', id: 'actual-bill-card', 'data-finalized': String(fin), 'data-accent': 'mess' },
          h('div', { class: 'stat-top' }, h('div', { class: 'l' }, 'Actual bill'), iconSpan('shield')),
          h('div', { class: 'v', id: 'actual-bill-amount' }, actText),
          h('div', { class: 's' }, actSub)),
        h('div', { class: 'card stat', id: 'bill-attendance', 'data-accent': 'mess' },
          h('div', { class: 'stat-top' }, h('div', { class: 'l' }, 'Total meal INs'), iconSpan('calendar')),
          h('div', { class: 'v' }, inCount),
          h('div', { class: 's' }, mealCounts)),
        h('div', { class: 'card stat', id: 'cost-per-in-card', 'data-accent': 'mess' },
          h('div', { class: 'stat-top' }, h('div', { class: 'l' }, 'Cost per IN'), iconSpan('award')),
          h('div', { class: 'v' }, cpiText),
          h('div', { class: 's' }, badge(fin ? 'Finalized' : 'Estimated', fin ? 'ok' : 'info'), ' · ', b.month))),
      h('div', { class: 'grid g2' },
        h('div', { class: 'card' },
          h('div', { class: 'card-head' },
            h('h2', null, iconSpan('mess', 'card-title-icon accent-mess'), `Billing summary · ${b.month}`),
            badge(fin ? 'Finalized' : 'Estimated', fin ? 'ok' : 'info')),
          h('div', { class: 'kvs' },
            h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Billing period'), h('span', { class: 'tnum' }, periodText)),
            h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Billing status'), badge(fin ? 'Finalized' : 'Estimated', fin ? 'ok' : 'info')),
            h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Total valid meal INs'), h('b', { class: 'tnum' }, `${inCount} (${mealCounts})`)),
            h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Estimated bill'), h('b', { class: 'tnum' }, estText)),
            h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Finalized cost per IN'), h('span', { class: 'tnum' }, cpiText)),
            h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Finalized actual bill'), h('b', { class: 'tnum' }, actText)),
            h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Outstanding invoices'), h('span', { class: 'tnum' }, money(b.outstanding_total_pkr)))),
          b.outstanding_total_pkr > 0
            ? h('div', { class: 'card-actions-foot' }, actionLink('#/mess', 'Pay / submit receipt', { accent: 'mess', onclick: (e) => { e.preventDefault(); document.querySelectorAll('.tabs button')[1].click(); } }))
            : null),
        h('div', { class: 'card' },
          h('div', { class: 'card-head' }, h('h2', null, iconSpan('calendar', 'card-title-icon accent-mess'), 'Estimated bill breakdown')),
          priceRows.length
            ? table([
                { label: 'Meal category', key: 'meal' },
                { label: 'Valid INs', key: 'count', class: 'tnum' },
                { label: 'Configured price', key: 'rate', class: 'tnum' },
                { label: 'Subtotal', key: 'subtotal', class: 'tnum' },
              ], priceRows)
            : h('p', { class: 'muted' }, inCount === 0 ? 'No valid meal IN records recorded for this month yet.' : 'Meal prices have not been configured by the Mess Office yet.'))));
  };
  draw(b);
  const month = h('input', { type: 'month', value: b.month, 'aria-label': 'Billing month' });
  wrap.append(h('div', { class: 'card', style: 'padding:14px 16px' },
    h('div', { class: 'row' }, h('div', { style: 'width:190px' }, month), h('button', { type: 'button', class: 'btn', onclick: async () => { try { draw(await api.get('/api/mess/me/bill?month=' + month.value)); } catch (e) { toast(e.message, 'bad'); } } }, 'Show this month'))), body);
  return wrap;
}

function challanView(c) {
  modal({ title: `Payment challan ${c.challan_no}`, body: h('div', null,
    h('div', { class: 'card flat' }, h('p', null, h('b', null, 'Student: '), `${c.student} (${c.student_id})`), h('p', null, h('b', null, 'Invoice: '), `${c.invoice_no} (${c.month})`),
      h('p', null, h('b', null, 'Amount to pay: '), money(c.amount_pkr)), h('p', null, h('b', null, 'Due date: '), fmtDate(c.due_date)), h('p', null, h('b', null, 'Issued: '), fmtDateTime(c.issued_at))),
    h('div', { class: 'alert info' }, c.instructions)), actions: [{ label: 'Print', onClick: () => { window.print(); return false; } }, { label: 'Close', kind: 'primary', onClick: (x) => x() }] });
}

async function invoices(ctx) {
  const rows = await api.get('/api/mess/me/invoices'); const pays = await api.get('/api/mess/me/payments');
  const wrap = h('div');
  const due = rows.reduce((a, i) => a + Number(i.balance_pkr), 0), pend = rows.reduce((a, i) => a + Number(i.pending_pkr || 0), 0);
  wrap.append(h('div', { class: 'grid g3', style: 'margin-bottom:18px' },
    statCard('Outstanding', money(due), null, { accent: 'mess', icon: 'mess' }),
    statCard('Pending verification', money(pend), 'receipts awaiting the Mess Office', { accent: 'mess', icon: 'clock' }),
    statCard('Paid invoices', rows.filter(i => i.status === 'paid').length, null, { accent: 'mess', icon: 'shield' })));
  wrap.append(h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('mess', 'card-title-icon accent-mess'), 'Monthly invoices')),
    table([
      { label: 'Invoice', render: i => h('b', { class: 'tnum' }, i.invoice_no) }, { label: 'Month', key: 'billing_month_label' }, { label: 'Generated', render: i => fmtDate(i.generated_at) }, { label: 'Days', key: 'days_count', class: 'tnum' }, { label: 'Amount', render: i => money(i.total_pkr) },
      { label: 'Paid', render: i => money(i.paid_pkr) }, { label: 'Balance', render: i => money(i.balance_pkr) }, { label: 'Due', render: i => h('span', null, fmtDate(i.due_date), ' ', i.overdue ? badge('overdue') : null) },
      { label: 'Status', render: i => badge(i.status, statusKind[i.status]) },
      { label: '', render: i => h('span', { class: 'row' }, h('button', { type: 'button', class: 'btn sm', onclick: () => detail(i) }, 'Details'),
        i.balance_pkr > 0 ? h('button', { type: 'button', class: 'btn sm', onclick: async () => { try { challanView(await api.post(`/api/mess/invoices/${i.invoice_no}/challan`)); } catch (e) { toast(e.message, 'bad'); } } }, 'Challan') : null,
        i.balance_pkr - i.pending_pkr > 0 ? h('button', { type: 'button', class: 'btn sm primary', onclick: () => receipt(i) }, 'Submit receipt') : null) }], rows, { empty: 'No invoices yet. Invoices are generated after month end from the meals you ate.', emptyIcon: 'mess' })));
  wrap.append(h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('req', 'card-title-icon accent-mess'), 'Payment history')),
    table([{ label: 'Submitted', render: p => fmtDateTime(p.submitted_at) }, { label: 'Invoice', key: 'invoice_no' }, { label: 'Amount', render: p => money(p.amount_pkr) }, { label: 'Reference', key: 'reference' }, { label: 'Method', render: p => p.method.replace('_', ' ') }, { label: 'Status', render: p => badge(p.status) }, { label: 'Note', render: p => p.verify_note || '' }], pays, { empty: 'No payments submitted.', emptyIcon: 'mess' })));
  async function detail(i) {
    const d = await api.get(`/api/mess/invoices/${i.invoice_no}`);
    modal({ title: d.invoice_no, wide: true, body: h('div', null, h('p', { class: 'muted' }, `Finalized ${fmtDateTime(d.generated_at)} · ${d.billing_mode.replace('_', ' ')} billing`),
      table([{ label: 'Item', key: 'label' }, { label: 'Count', key: 'count' }, { label: 'Rate', key: 'rate_pkr' }, { label: 'Amount', render: l => money(l.amount_pkr) }], d.lines),
      h('p', { style: 'margin-top:12px' }, h('b', null, 'Invoice amount: '), money(d.amount_pkr), d.adjustments_pkr ? ` · adjustments ${money(d.adjustments_pkr)}` : '', ` · total ${money(d.total_pkr)} · paid ${money(d.paid_pkr)} · balance ${money(d.balance_pkr)}`),
      d.adjustment_history.length ? h('div', null, h('h3', null, 'Authorised adjustments'), table([{ label: 'When', render: a => fmtDateTime(a.at) }, { label: 'Amount', render: a => money(a.amount_pkr) }, { label: 'Reason', key: 'reason' }], d.adjustment_history)) : null) });
  }
  function receipt(i) {
    const ref = h('input', { placeholder: 'Bank transaction / receipt reference', maxlength: 80 }); const amt = h('input', { type: 'number', step: '0.01', value: (i.balance_pkr - i.pending_pkr).toFixed(2) });
    modal({ title: `Submit payment receipt for ${i.invoice_no}`, body: h('div', null, h('div', { class: 'alert info' }, 'G-Cortex does not take payments. Pay with the bank challan, then enter the bank\'s reference here. The Mess Office verifies it before your balance changes.'),
      field('Amount paid (PKR)', amt), field('Receipt / transaction reference', ref)),
      actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Submit receipt', kind: 'primary', onClick: async (close) => { const r = await api.post(`/api/mess/invoices/${i.invoice_no}/payments`, { amount_pkr: Number(amt.value), reference: ref.value }); close(); toast(r.message, 'ok', 7000); ctx.refresh(); } }] });
  }
  return wrap;
}

async function deposit(ctx) {
  const d = await api.get('/api/mess/me/deposit'); const wrap = h('div');
  wrap.append(h('div', { class: 'alert info' }, d.note));
  wrap.append(h('div', { class: 'grid g4', style: 'margin-bottom:18px' },
    statCard('Original deposit', d.status === 'not_configured' ? '—' : money(d.original_deposit_pkr), badge(d.status.replace('_', ' '), { paid: 'ok', partial: 'info', unpaid: 'warn', refunded: 'mute', not_configured: 'mute' }[d.status], 'Refundable mess security deposit status'), { accent: 'mess', icon: 'shield' }),
    statCard('Verified paid', money(d.verified_paid_pkr), d.pending_verification_pkr ? `${money(d.pending_verification_pkr)} awaiting verification` : 'Payment verified by the Mess Office', { accent: 'mess', icon: 'mess' }),
    statCard('Refundable balance', money(d.refundable_balance_pkr), d.deductions_pkr ? `${money(d.deductions_pkr)} deducted at settlement` : 'Held separately for your stay', { accent: 'mess', icon: 'award' }),
    statCard('Outstanding bills', money(d.outstanding_bills_pkr), 'Settle monthly via Invoices & payments', { accent: 'mess', icon: 'clock' })));
  wrap.append(h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('mess', 'card-title-icon accent-mess'), 'Deposit transactions')),
    table([{ label: 'Date', render: t => fmtDateTime(t.recorded_at) }, { label: 'Type', render: t => t.kind.replace('_', ' ') }, { label: 'Amount', render: t => money(t.amount_pkr) }, { label: 'Reference', render: t => t.reference || '—' }, { label: 'Status', render: t => badge(t.status) }, { label: 'Note', render: t => t.note || '' }], d.transactions, { empty: 'No deposit transactions recorded.', emptyIcon: 'mess' })));
  return wrap;
}

async function messOut(ctx) {
  const wrap = h('div'); const start = h('input', { type: 'date', value: addDays(1) }); const end = h('input', { type: 'date', value: addDays(3) }); const reason = h('input', { maxlength: 255, placeholder: 'Optional reason' });
  wrap.append(h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('calendar', 'card-title-icon accent-mess'), 'Declare a mess-out')),
    h('div', { class: 'alert info' }, 'A mess-out tells the kitchen you will be away so it can plan portions. It does not change your bill — you are charged only for meals you eat.'),
    h('form', { onsubmit: async (e) => { e.preventDefault(); try { const r = await api.post('/api/mess/mess-out', { start_date: start.value, end_date: end.value, reason: reason.value }); toast(r.message, 'ok', 6000); ctx.refresh(); } catch (er) { toast(er.message, 'bad', 7000); } } },
      h('div', { class: 'form-grid' }, field('From', start), field('To (inclusive)', end)), field('Reason', reason), h('button', { class: 'btn primary', type: 'submit' }, 'Record mess-out'))));
  const rows = await api.get('/api/mess/mess-out');
  wrap.append(h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('mess', 'card-title-icon accent-mess'), 'My mess-out records')),
    table([{ label: '#', key: 'request_id', class: 'tnum' }, { label: 'Dates', render: r => `${fmtDate(r.start_date)} – ${fmtDate(r.end_date)}` }, { label: 'Days', key: 'days_count', class: 'tnum' }, { label: 'Status', render: r => h('span', null, badge(r.status === 'approved' ? 'recorded' : r.status, r.status === 'approved' ? 'ok' : undefined), ' ', r.phase ? badge(r.phase) : null) }, { label: 'Via', key: 'channel' },
      { label: '', render: r => (['approved', 'pending'].includes(r.status) && new Date(r.start_date) > new Date()) ? h('button', { type: 'button', class: 'btn sm danger', onclick: async () => { try { await api.post(`/api/mess/mess-out/${r.request_id}/cancel`); toast('Cancelled.', 'ok'); ctx.refresh(); } catch (e) { toast(e.message, 'bad'); } } }, 'Cancel') : null }], rows, { empty: 'No mess-out records.', emptyIcon: 'calendar' })));
  return wrap;
}

async function qr() {
  const wrap = h('div'); const out = h('div'); let timer, seq = 0;
  const sel = select([['', 'Current meal'], 'breakfast', 'lunch', 'dinner'], '', { 'aria-label': 'Select meal' });
  const regen = h('button', { type: 'button', class: 'btn', id: 'qr-regenerate', onclick: () => load(true) }, 'Regenerate code');
  function scanned(e) {
    const d = e.details || {}; regen.disabled = true;
    clear(out).append(h('div', { class: 'alert ok', id: 'qr-state', 'data-state': 'redeemed' },
      h('b', null, `${(d.meal || 'This meal').replace(/^./, c => c.toUpperCase())} already scanned${d.scanned_at ? ' at ' + d.scanned_at : ''}. `),
      'This meal is recorded, so a new code cannot be generated for it.'));
  }
  async function load(regenerate = false) {
    clearInterval(timer); regen.disabled = false; const mine = ++seq;   // a slower earlier response must not replace the meal chosen later
    try {
      const r = regenerate ? await api.post('/api/mess/qr/regenerate', { meal: sel.value || null }) : await api.get('/api/mess/qr' + qs({ meal: sel.value }));
      if (mine !== seq) return;
      if (regenerate) toast('New code issued. The previous code no longer works.', 'ok');
      let left = r.expires_in_seconds; const cd = h('b', { class: 'tnum' }, `${left}s`); const bar = h('i', { style: 'width:100%' });
      clear(out).append(h('div', { class: 'qr-box' }, h('div', { html: r.svg }), h('div', { class: 'col' },
        h('div', { class: 'muted small', style: 'font-weight:600;letter-spacing:.04em' }, `${r.meal.toUpperCase()} · single-use code`), h('div', { class: 'code' }, r.code.replace(/(\d{4})(\d{4})/, '$1 $2')),
        h('div', { class: 'tnum' }, 'Refreshes in ', cd), h('div', { class: 'bar', style: 'width:230px' }, bar),
        h('div', { class: 'small', id: 'qr-state', 'data-state': 'issued' }, badge('not scanned', 'warn', 'Present this dynamic QR at the dining hall turnstile'), ' You can regenerate this code until it is scanned.'),
        h('p', { class: 'small muted', style: 'max-width:320px' }, 'Show this at the turnstile. The code rotates every 30 seconds and can be redeemed once, so screenshots and card-sharing do not work.'))));
      timer = setInterval(() => { left -= 1; if (!document.body.contains(out)) return clearInterval(timer); cd.textContent = `${Math.max(left, 0)}s`; bar.style.width = `${Math.max(0, 100 * left / r.step_seconds)}%`; if (left <= 0) load(); }, 1000);
    } catch (e) { if (mine !== seq) return; if (e.code === 'meal_already_redeemed') scanned(e); else clear(out).append(h('div', { class: 'alert warn' }, e.message)); }
  }
  sel.addEventListener('change', () => load());
  wrap.append(h('div', { class: 'card' },
    h('div', { class: 'row', style: 'margin-bottom:16px' }, h('div', { style: 'width:200px' }, sel), regen), out));
  load(); return wrap;
}

async function meals() {
  const wrap = h('div');
  const rangeSel = select([['90', 'Last 90 days (Oct–Dec)'], ['60', 'Last 60 days'], ['30', 'Last 30 days']], '90', { 'aria-label': 'Attendance period' });
  const body = h('div');
  async function load() {
    const days = rangeSel.value || '90';
    const r = await api.get('/api/mess/me/meals?days=' + encodeURIComponent(days));
    put(body,
      h('div', { class: 'grid g2', style: 'margin-bottom:18px' },
        statCard(`Meals eaten (${days}d)`, r.summary.meals_consumed, null, { accent: 'mess', icon: 'mess' }),
        statCard('Avg daily calories', r.summary.avg_daily_calories, null, { accent: 'mess', icon: 'award' })),
      h('div', { class: 'grid g2' },
        h('div', { class: 'card' },
          h('div', { class: 'card-head' }, h('h3', null, 'Daily nutrition (from turnstile entries)')),
          table([{ label: 'Date', render: d => fmtDate(d.date) }, { label: 'Meals', key: 'meals', class: 'tnum' }, { label: 'kcal', key: 'calories', class: 'tnum' }, { label: 'Protein g', key: 'protein_g', class: 'tnum' }, { label: 'Carbs g', key: 'carbs_g', class: 'tnum' }, { label: 'Fat g', key: 'fat_g', class: 'tnum' }], r.daily_nutrition, { empty: 'No consumed meals yet.', emptyIcon: 'mess' })),
        h('div', { class: 'card' },
          h('div', { class: 'card-head' }, h('h3', null, 'Meal log')),
          table([{ label: 'Date', render: d => fmtDate(d.meal_date) }, { label: 'Meal', key: 'meal_type' }, { label: 'Status', render: d => badge(d.status) }, { label: 'Source', key: 'source' }], r.records, { empty: 'No records.', emptyIcon: 'mess' }))));
  }
  rangeSel.addEventListener('change', () => load().catch(e => toast(e.message, 'bad')));
  wrap.append(h('div', { class: 'card', style: 'padding:14px 16px;margin-bottom:14px' }, h('div', { style: 'width:240px' }, field('Period', rangeSel))), body);
  await load();
  return wrap;
}

async function menu() {
  const r = await api.get('/api/mess/menu');
  const al = h('input', { value: r.student_allergies && r.student_allergies !== 'none' ? r.student_allergies : '', placeholder: 'e.g. dairy, eggs, gluten (comma separated)', 'aria-label': 'My dietary allergies' });
  const wrap = h('div');
  wrap.append(h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('shield', 'card-title-icon accent-mess'), 'My dietary profile')),
    h('div', { class: 'row' }, h('div', { style: 'flex:1;min-width:240px' }, al),
      h('button', { type: 'button', class: 'btn primary', onclick: async () => { try { await api.put('/api/mess/me/allergies', { allergies: al.value }); toast('Allergy profile saved.', 'ok'); const m = document.querySelector('.tabs .active'); m && m.click(); } catch (e) { toast(e.message, 'bad'); } } }, 'Save allergies')),
    h('p', { class: 'hint' }, 'The allergen shield compares each meal against this list.')));
  wrap.append(h('div', { class: 'grid g3' }, r.meals.map(m => h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('mess', 'card-title-icon accent-mess'), m.meal_period[0].toUpperCase() + m.meal_period.slice(1))),
    h('p', { style: 'margin-bottom:12px' }, m.items.join(' · ')),
    h('div', { class: 'row small', style: 'margin-bottom:10px' }, badge(`${m.calories} kcal`, 'info'), badge(`P ${m.protein_g}g`, 'mute'), badge(`C ${m.carbs_g}g`, 'mute'), badge(`F ${m.fat_g}g`, 'mute')),
    h('p', { class: 'small muted', style: 'margin-bottom:12px' }, 'Allergens: ', m.allergens.join(', ') || 'none'),
    h('div', { class: `alert ${m.allergen_shield.safe ? 'ok' : 'bad'}`, style: 'margin:0' }, m.allergen_shield.message)))));
  return wrap;
}
