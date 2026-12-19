import { api } from '../api.js';
import { h, statCard, badge, fmtDate, fmtDateTime, money, table, pageHead, actionLink, progressBar, progressRing, strikeDots, iconSpan } from '../ui.js';

export async function render(root, { user }) {
  const d = await api.get('/api/portal/dashboard');
  const deg = await api.get('/api/courses/me/degree-progress').catch(() => null);
  root.append(pageHead(`Welcome, ${user.full_name.split(' ')[0]}`, `${d.courses.term} · your campus at a glance`));
  if (d.courses.has_conflicts) {
    root.append(h('div', { class: 'alert warn' }, '⚠ Your registered courses have a timetable clash. ', h('a', { href: '#/courses' }, 'Review your timetable')));
  }

  const creditPct = (100 * (Number(d.courses.credits) || 0)) / Math.max(1, Number(d.courses.max_credits) || 1);
  const dailyLim = Number(d.quota.daily_limit_hours) || Math.max(1, Number(d.quota.daily_remaining_hours) || 1);
  const dailyPct = (100 * (Number(d.quota.daily_remaining_hours) || 0)) / dailyLim;
  const unread = Number(d.unread_notifications) || 0;

  root.append(h('div', { class: 'grid g4' },
    statCard('Registered courses', d.courses.count, `${d.courses.credits}/${d.courses.max_credits} credit hours`, {
      accent: 'courses',
      icon: 'courses',
      progress: progressBar(creditPct, { tooltip: `${d.courses.credits} of ${d.courses.max_credits} credit hours registered` }),
      footer: actionLink('#/courses', 'View courses', { accent: 'courses' }),
      interactive: true,
    }),
    messBillCard(d.mess.bill),
    statCard(
      'Sports hours left today',
      `${d.quota.daily_remaining_hours}h`,
      [
        `${d.quota.weekly_remaining_hours}h left this week · ${d.quota.no_show_strikes}/${d.quota.strike_limit} strikes`,
        strikeDots(d.quota.no_show_strikes, d.quota.strike_limit, { tooltip: `${d.quota.no_show_strikes} of ${d.quota.strike_limit} no-show strikes` }),
      ],
      {
        accent: 'sports',
        icon: 'sports',
        ring: progressRing(dailyPct, `${d.quota.daily_remaining_hours}h`, { tooltip: `${d.quota.daily_remaining_hours}h of ${dailyLim}h daily sports quota left` }),
        footer: actionLink('#/sports', 'Book a slot', { accent: 'sports' }),
        interactive: true,
      },
    ),
    statCard(
      'Unread notifications',
      unread,
      [h('span', { class: `status-dot ${unread > 0 ? 'req' : 'ok'}` }), unread > 0 ? 'Pending updates' : 'All caught up'],
      {
        accent: 'req',
        icon: 'bell',
        footer: actionLink('#/notifications', 'Open inbox', { accent: 'req' }),
        interactive: true,
      },
    )));

  root.append(h('div', { class: 'grid g2' },
    h('div', { class: 'card' },
      h('div', { class: 'card-head' }, h('h2', null, iconSpan('calendar', 'card-title-icon accent-sports'), 'Upcoming bookings')),
      table([{ label: 'Facility', render: r => r.venue_name }, { label: 'When', render: r => fmtDateTime(r.start_ts) }, { label: 'Status', render: r => badge(r.status) }], d.bookings, { empty: 'No upcoming bookings.', emptyIcon: 'calendar' }),
      h('div', { class: 'card-actions-foot' }, actionLink('#/sports', 'Book a slot', { accent: 'sports' }))),
    h('div', { class: 'card' },
      h('div', { class: 'card-head' }, h('h2', null, iconSpan('req', 'card-title-icon accent-req'), 'Open requisitions')),
      table([{ label: 'ID', key: 'requisition_id' }, { label: 'Event', key: 'event_title' }, { label: 'Waiting on', render: r => r.pending_authority || '—' }], d.requisitions, { empty: 'No requisitions awaiting approval.', emptyIcon: 'req' }),
      h('div', { class: 'card-actions-foot' }, actionLink('#/requisitions', 'Manage requisitions', { accent: 'req' })))));

  const degPct = deg && deg.program ? Math.round(100 * deg.credits.completed / Math.max(1, deg.credits.total)) : 0;
  root.append(h('div', { class: 'grid g2' },
    h('div', { class: 'card', id: 'degree-card', 'data-accent': 'courses' },
      h('div', { class: 'card-head' },
        h('h2', null, iconSpan('award', 'card-title-icon accent-courses'), 'Degree progress'),
        deg && deg.program ? badge(`${degPct}%`, 'info', `${deg.credits.completed} of ${deg.credits.total} credits completed`) : null),
      deg && deg.program
        ? [
          h('p', { style: 'margin-bottom:10px' }, h('b', null, deg.program.name), ` · semester ${deg.current_semester}`),
          progressBar(degPct, { tooltip: `${deg.credits.completed} of ${deg.credits.total} credit hours completed` }),
          h('p', { class: 'small muted tnum', style: 'margin-top:10px' }, `${deg.credits.completed} of ${deg.credits.total} credit hours completed · ${deg.credits.in_progress} in progress${deg.demo_assumption ? ' · unofficial record' : ''}`),
          h('div', { class: 'card-actions-foot' }, actionLink('#/courses', 'Open degree plan', { accent: 'courses' })),
        ]
        : h('p', { class: 'muted' }, 'Your degree programme is not set up yet.')),
    h('div', { class: 'card' },
      h('div', { class: 'card-head' }, h('h2', null, iconSpan('equipment', 'card-title-icon accent-sports'), 'Equipment in your custody')),
      table([{ label: 'Item', key: 'name' }, { label: 'Barcode', render: r => h('code', null, r.barcode) }, { label: 'Due', render: r => h('span', null, fmtDate(r.due_date), ' ', r.overdue ? badge('overdue') : null) }], d.equipment, { empty: 'You are not holding any equipment.', emptyIcon: 'equipment' }))));

  root.append(h('div', { class: 'tip-banner', style: 'margin-top:18px' },
    h('span', { class: 'tip-icon', 'aria-hidden': 'true' }, '✦'),
    h('div', null, h('b', null, 'Tip: '), 'press the ✦ button to ask the assistant to do any of this for you — it uses the same rules as these pages.')));
}

// Estimated vs finalized: an estimate is a projection (food cost shared by days in); a finalized invoice is the confirmed, payable amount.
function messBillCard(b) {
  const fin = b.kind === 'finalized' && b.invoice;
  const status = fin ? b.invoice.status : null;
  const sub = fin
    ? h('div', { class: 's' }, badge(status, { unpaid: 'warn', partial: 'info', paid: 'ok' }[status], 'Finalized monthly invoice status'), ` · balance ${money(b.invoice.balance_pkr)}${b.invoice.due_date ? ' · due ' + fmtDate(b.invoice.due_date) : ''}`)
    : h('div', { class: 's' }, badge('estimate', 'info', 'Projected from current month food expenditure and your days in'), b.amount_pkr == null ? ' not available yet' : b.status === 'not_participating' ? ' · no verified meals' : ` · ${b.days_consumed} day(s) in`);
  return h('div', { class: 'card stat interactive', id: 'mess-bill-card', 'data-accent': 'mess' },
    h('div', { class: 'stat-top' },
      h('div', { class: 'l' }, fin ? `Mess invoice · ${b.month}` : `Estimated mess bill · ${b.month}`),
      iconSpan('mess')),
    h('div', { class: 'v' }, b.amount_pkr == null ? '—' : b.status === 'not_participating' ? 'No charge' : money(b.amount_pkr)),
    sub,
    h('div', { class: 'stat-footer' }, actionLink('#/mess', 'View more', { accent: 'mess' })));
}
