import { api } from '../api.js';
import { h, statCard, pageHead, badge, table, fmtDate, money } from '../ui.js';

export async function render(root, { user }) {
  const has = (s) => user.scopes.includes('super') || user.scopes.includes(s);
  root.append(pageHead('Admin Dashboard', 'Pending work for your areas of responsibility.'));
  const cards = [], lists = [];
  const tryGet = (p) => api.get(p).catch(() => null);
  const [sum, clr, reqs, kn, rep] = await Promise.all([
    has('mess') ? tryGet('/api/mess/admin/summary') : null,
    has('mess') ? tryGet('/api/mess/admin/clearances?status=requested') : null,
    has('requisition') ? tryGet('/api/req/requisitions?scope=all&status=pending_admin_approval') : null,
    has('academic') ? tryGet('/api/admin/knowledge/status') : null,
    has('super') ? tryGet('/api/admin/reports/overview') : null,
  ]);
  if (sum) cards.push(statCard('Outstanding mess dues', money(sum.outstanding_pkr), `${money(sum.collected_pkr)} collected · ${sum.invoices} invoices`), statCard('Payments to verify', sum.payments_awaiting_verification, h('a', { href: '#/admin/mess' }, 'Open Mess Administration')));
  if (clr) cards.push(statCard('Clearances to review', clr.length, 'Final mess clearance requests'));
  if (reqs) { cards.push(statCard('Requisitions awaiting Tier-2', reqs.length, h('a', { href: '#/admin/requisitions' }, 'Review'))); lists.push(h('div', { class: 'card' }, h('h2', null, 'Awaiting your approval'), table([{ label: 'ID', key: 'requisition_id' }, { label: 'Event', key: 'event_title' }, { label: 'Society', key: 'society_name' }, { label: 'Date', render: r => fmtDate(r.booking_date) }], reqs.slice(0, 6), { empty: 'Nothing pending.' }))); }
  if (kn) cards.push(statCard('Official GIKI data', `${kn.totals.sources} sources`, `${kn.totals.chunks} passages · ${kn.totals.open_flags} course flags to review`));
  if (rep && rep.activity) cards.push(statCard('Failed event handlers', rep.activity.failed_event_handlers, h('a', { href: '#/admin/audit' }, 'Audit & Events')), statCard('Active students (7d)', rep.activity.active_students_7d));
  root.append(h('div', { class: 'grid g4' }, cards), ...lists, h('p', { class: 'muted' }, 'Charts and tables: ', h('a', { href: '#/admin/reports' }, 'Reports & Analytics')));
}
