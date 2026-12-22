import { api, qs } from '../api.js';
import { h, clear, put, table, badge, tabs, modal, confirmDialog, toast, field, select, form, pageHead, fmtDate, errorBox, statCard, progressBar, emptyState, iconSpan } from '../ui.js';
import { md } from '../chat.js';

const DAYS = ['M', 'T', 'W', 'Th', 'F', 'Sa'];
const DAYN = { M: 'Mon', T: 'Tue', W: 'Wed', Th: 'Thu', F: 'Fri', Sa: 'Sat' };
const gradeTone = (g) => (g === 'F' ? 'bad' : ['W', 'I'].includes(g) ? 'mute' : ['D', 'D+', 'C-'].includes(g) ? 'warn' : 'ok');
// [{day,start,end,kind}] -> "Mon, Wed, Fri 09:00–10:00 · Lecture Room 2" (sessions at different times are listed separately)
// lab line: the course's own lab sessions or those of its separate lab course (CS221 -> CS221L), with the laboratory
function labText(o) {
  const lc = o.lab_course;
  const when = meetingText(o.meetings, 'lab', o.lab_room);
  if (when) return lc ? `${lc.course_code} · ${when}` : when;
  if (!o.lab_room) return null;
  return lc ? `${lc.course_code} · ${o.lab_room}` : o.lab_room;
}
function meetingText(meetings, kind, room) {
  const groups = new Map();
  meetings.filter(m => m.kind === kind).forEach(m => { const k = `${m.start}–${m.end}`; groups.set(k, [...(groups.get(k) || []), DAYN[m.day] || m.day]); });
  if (!groups.size) return null;
  return [...groups].map(([t, days]) => `${days.join(', ')} ${t}`).join('; ') + (room ? ` · ${room}` : '');
}

export async function render(root, ctx) {
  root.append(pageHead('Courses & Timetable', 'Browse the live catalogue, register, plan and ask GIKI.'));
  const holder = h('div'); root.append(holder);
  tabs(holder, [
    { key: 'catalog', label: 'Course catalog', render: () => catalog(ctx) },
    { key: 'mine', label: 'My registrations', render: () => mine(ctx) },
    { key: 'tt', label: 'Timetable', render: timetable },
    { key: 'degree', label: 'Degree plan', render: degree },
    { key: 'plan', label: 'Planner & what-if', render: planner },
    { key: 'ask', label: 'Ask GIKI', render: ask },
    { key: 'record', label: 'Academic record', render: record },
  ]);
}

async function catalog(ctx) {
  const wrap = h('div'); const out = h('div'); const meta = h('div', { class: 'small muted', style: 'margin-bottom:10px' });
  const q = h('input', { type: 'search', placeholder: 'Search code, title, department or topic…', 'aria-label': 'Search courses' });
  const cat = select([['', 'All categories'], 'core', 'elective', 'math', 'humanities'], '', { 'aria-label': 'Filter by category' });
  const dept = h('select', { 'aria-label': 'Filter by department' }, h('option', { value: '' }, 'All departments'));
  const scope = select([['', 'All courses'], ['offered', 'Offered this term'], ['catalog', 'Catalogue only']], '', { 'aria-label': 'Catalogue scope' });
  let allRows = null;
  let deptsLoaded = false;
  function drawRows() {
    const query = (q.value || '').trim().toLowerCase();
    const catVal = cat.value;
    const deptVal = (dept.value || '').trim().toLowerCase();
    const scopeVal = scope.value;
    const rows = (allRows || []).filter(r => {
      if (scopeVal === 'offered' && r.catalog_only) return false;
      if (scopeVal === 'catalog' && !r.catalog_only) return false;
      if (catVal && r.category !== catVal) return false;
      if (deptVal && !(r.department || '').toLowerCase().includes(deptVal)) return false;
      if (query) {
        const hay = `${r.course_code} ${r.title} ${r.department || ''} ${r.domains || ''} ${r.description || ''}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });
    const offeredCount = rows.filter(r => !r.catalog_only).length;
    meta.textContent = `Showing ${rows.length} course${rows.length === 1 ? '' : 's'} · ${offeredCount} offered this term`;
    clear(out).append(table([
      { label: 'Code', render: r => h('b', { class: 'tnum' }, r.course_code) },
      { label: 'Title', render: r => h('div', null, r.title,
        r.department ? h('div', { class: 'small muted' }, r.department) : null,
        r.description ? h('div', { class: 'desc-clamp small muted', title: r.description }, r.description) : null) },
      { label: 'Cr', key: 'credits', class: 'tnum' },
      { label: 'Timetable', render: r => h('span', { class: 'tnum' }, r.slot || (r.lab_slot ? `Lab: ${r.lab_slot}` : '—'), r.slot && r.lab_slot ? h('div', { class: 'small muted' }, `Lab: ${r.lab_slot}`) : null) },
      { label: 'Prerequisites', render: r => (r.prerequisites.length ? r.prerequisites.join(', ') : 'None') },
      { label: 'Seats', class: 'tnum', render: r => r.catalog_only ? '—' : `${r.seats_left}/${r.capacity}` },
      { label: 'Status', render: r => r.student_status === 'not_offered' ? badge('catalogue only', 'mute', 'Listed in the GIKI catalogue, not scheduled this term') : badge(r.student_status, undefined, r.student_status === 'blocked_prerequisites' ? `Missing prerequisites: ${(r.missing_prerequisites || []).join(', ')}` : null) },
      { label: '', class: 'nowrap', render: r => h('span', { class: 'row' },
        h('button', { type: 'button', class: 'btn sm', onclick: () => details(r.course_code) }, 'Details'),
        r.student_status === 'available' ? h('button', { type: 'button', class: 'btn sm primary', onclick: () => register(r) }, 'Register') : null) },
    ], rows, { empty: 'No courses match your filters.', emptyIcon: 'courses' }));
  }
  async function load(fresh = false) {
    allRows = await api.get('/api/courses?offered_only=false', fresh ? { fresh: true } : undefined);
    if (!deptsLoaded) {
      deptsLoaded = true;
      const depts = [...new Set(allRows.map(r => r.department).filter(Boolean))].sort();
      put(dept, h('option', { value: '' }, 'All departments'), depts.map(d => h('option', { value: d }, d)));
    }
    drawRows();
  }
  async function register(r) {
    let check;
    try { check = await api.get(`/api/courses/${r.course_code}/check`); } catch (e) { return toast(e.message, 'bad'); }
    const warn = [];
    if (!check.prerequisites.eligible) warn.push(h('div', { class: 'alert bad' }, '⚠ ' + check.prerequisites.message));
    if (check.schedule.has_conflicts) warn.push(h('div', { class: 'alert bad' }, '⚠ ' + check.schedule.message));
    if (!(await confirmDialog(`Register for ${r.course_code}?`, h('div', null, ...warn, h('p', null, `${r.title} · ${r.credits} credit hours · ${r.slot || r.lab_slot || 'no fixed slot'}`),
      warn.length ? h('p', { class: 'small muted' }, 'The server will reject this registration if the rules above are not met.') : null), 'Register'))) return;
    try { const res = await api.post(`/api/courses/${r.course_code}/register`); toast(res.message, 'ok'); load(true); } catch (e) { toast(e.message, 'bad', 7000); }
  }
  async function details(code) {
    const c = await api.get(`/api/courses/${code}`);
    const chain = (nodes) => h('ul', null, nodes.map(n => h('li', null, `${n.course_code} – ${n.title}`, n.prerequisites.length ? chain(n.prerequisites) : null)));
    const o = c.offering;
    const hours = [c.lecture_hours ? `${c.lecture_hours} h lecture` : null, c.lab_hours ? `${c.lab_hours} h lab` : null].filter(Boolean).join(' + ');
    const line = (label, value) => value ? h('div', { class: 'kv' }, h('span', { class: 'muted' }, label), h('span', null, value)) : null;
    const src = c.official_source;
    modal({ title: `${c.course_code} – ${c.title}`, wide: true, body: h('div', { class: 'course-details' },
      h('div', { class: 'kvs' }, line('Credit hours', `${c.credits}${hours ? ` (${hours} per week)` : ''}`), line('Department', c.department), line('Category', c.category)),
      c.description ? h('p', null, c.description) : null,
      h('h3', null, `This term · ${o.term}`),
      o.offered ? null : h('p', { class: 'muted' }, 'Not offered this term.'),
      h('div', { class: 'kvs' },
        line('Instructor', o.instructor),
        line('Lecture', o.offered ? meetingText(o.meetings, 'lecture', o.room) : o.room),
        line('Lab', labText(o)),
        o.offered ? line('Seats', `${o.seats_left} of ${o.capacity} left`) : null),
      h('h3', null, 'Prerequisites'), c.prerequisite_chain.length ? chain(c.prerequisite_chain) : h('p', { class: 'muted' }, 'None.'),
      c.student_status === 'blocked_prerequisites' ? h('div', { class: 'alert warn' }, `You still need: ${c.missing_prerequisites.join(', ')}`) : null,
      c.programmes.length ? [h('h3', null, 'In degree plans'), h('ul', { class: 'plain' }, c.programmes.map(p => h('li', null, `${p.name}${p.track ? ` (${p.track})` : ''} — semester ${p.semester}`)))] : null,
      c.my_record.length ? [h('h3', null, 'Your record'), h('ul', { class: 'plain' }, c.my_record.map(r => h('li', null, badge(r.grade, gradeTone(r.grade)), ` ${r.term || ''}`, r.counted ? '' : h('span', { class: 'small muted' }, ' · not counted (repeated)'))))] : null,
      src ? h('p', { class: 'small muted', style: 'margin-top:14px' }, h('a', { href: src.source_page ? `${src.source_url}#page=${src.source_page}` : src.source_url, target: '_blank', rel: 'noopener' }, 'Course in the official catalogue')) : null) });
  }
  q.addEventListener('input', () => { clearTimeout(q._t); q._t = setTimeout(drawRows, 120); }); cat.addEventListener('change', drawRows); dept.addEventListener('change', drawRows); scope.addEventListener('change', drawRows);
  wrap.append(h('div', { class: 'card', style: 'padding:14px 16px' },
    h('div', { class: 'row', style: 'flex-wrap:wrap;gap:10px' }, h('div', { style: 'flex:1;min-width:220px' }, q), h('div', null, dept), h('div', null, cat), h('div', null, scope))), meta, out);
  await load(); return wrap;
}

async function mine(ctx) {
  const r = await api.get('/api/courses/me/registrations');
  const wrap = h('div');
  const pct = (100 * (Number(r.total_credits) || 0)) / Math.max(1, Number(r.max_credits) || 1);
  wrap.append(h('div', { class: 'card', 'data-accent': 'courses', style: 'padding:16px 20px' },
    h('div', { class: 'row spread', style: 'margin-bottom:8px' },
      h('div', { class: 'row' }, iconSpan('courses', 'card-title-icon accent-courses'), h('b', null, `${r.term}:`), h('span', { class: 'tnum' }, `${r.total_credits} of ${r.max_credits} credit hours registered`)),
      badge(`${Math.round(pct)}% load`, 'info')),
    progressBar(pct, { tooltip: `${r.total_credits} of ${r.max_credits} credit hours registered` })));
  wrap.append(table([
    { label: 'Code', render: x => h('b', { class: 'tnum' }, x.course_code) }, { label: 'Title', key: 'title' }, { label: 'Cr', key: 'credits', class: 'tnum' }, { label: 'Lecture', class: 'tnum', render: x => x.slot || '—' }, { label: 'Lab', class: 'tnum', render: x => x.lab_slot || '—' },
    { label: 'Registered', render: x => fmtDate(x.registered_at) },
    { label: '', render: x => h('button', { type: 'button', class: 'btn sm danger', onclick: async () => {
      if (!(await confirmDialog(`Drop ${x.course_code}?`, `This removes ${x.title} from your ${r.term} registration.`, 'Drop course', 'danger'))) return;
      try { const res = await api.post(`/api/courses/${x.course_code}/drop`); toast(res.message, 'ok'); ctx.refresh(); } catch (e) { toast(e.message, 'bad', 7000); } } }, 'Drop') }], r.courses, { empty: 'You have not registered for any courses this term.', emptyIcon: 'courses' }));
  return wrap;
}

async function timetable() {
  const t = await api.get('/api/courses/me/timetable');
  const wrap = h('div');
  if (t.has_conflicts) wrap.append(h('div', { class: 'alert bad' }, h('b', null, 'Timetable clash: '), t.conflicts.map(c => `${c.course_a} vs ${c.course_b} on ${DAYN[c.day]} (${c.overlap}, ${c.kind})`).join(' · ')));
  else if (t.courses.length) wrap.append(h('div', { class: 'alert ok' }, 'No clashes between your lectures and labs.'));
  const H0 = 8, H1 = 18, PX = 44;
  const grid = h('div', { class: 'tt' }, h('div', { class: 'hd' }, ''), DAYS.map(d => h('div', { class: 'hd' }, DAYN[d])));
  const clashKeys = new Set(t.conflicts.flatMap(c => [`${c.course_a}${c.day}`, `${c.course_b}${c.day}`]));
  for (let hr = H0; hr < H1; hr++) {
    grid.append(h('div', { class: 'tm', style: `height:${PX}px` }, `${String(hr).padStart(2, '0')}:00`));
    DAYS.forEach(d => {
      const cell = h('div', { class: 'cell', style: `height:${PX}px` });
      t.entries.filter(e => e.day === d && parseInt(e.start) === hr).forEach(e => {
        const [sh, sm] = e.start.split(':').map(Number), [eh, em] = e.end.split(':').map(Number);
        cell.append(h('div', { class: `ev ${e.kind} ${clashKeys.has(e.course_code + d) ? 'clash' : ''}`, style: `top:${(sm / 60) * PX}px;height:${((eh * 60 + em) - (sh * 60 + sm)) / 60 * PX - 3}px`, title: `${e.title} (${e.kind})${e.room ? ' · ' + e.room : ''}` },
          h('b', null, e.course_code), ` ${e.start}-${e.end}`, h('div', null, e.room || (e.kind === 'lab' ? 'Lab' : e.title))));
      });
      grid.append(cell);
    });
  }
  wrap.append(t.entries.length ? h('div', { class: 'tt-scroll' }, grid) : h('div', { class: 'card empty' }, [...emptyState('Register for courses to see your timetable.', { icon: 'calendar' }).childNodes]));
  return wrap;
}

const STATUS = { completed: ['completed', 'ok'], in_progress: ['in progress', 'info'], eligible: ['eligible', 'ok'], blocked: ['blocked by prerequisites', 'bad'], open_slot: ['elective slot', 'mute'] };

// Semester-wise curriculum (official prospectus when imported, otherwise standard BSCE plan), with the student's progress.
async function degree() {
  const wrap = h('div'); const body = h('div');
  const [progs, mine] = await Promise.all([api.get('/api/courses/programs'), api.get('/api/courses/me/degree-progress')]);
  const initialCode = mine.program ? mine.program.code : progs[0].code;
  const prog = select(progs.map(p => [p.code, p.name]), initialCode, { id: 'degree-programme' }); const trackSel = h('select', { id: 'degree-track' });
  const renderDegree = (d) => {
    put(trackSel, d.tracks.map(t => h('option', { value: t, selected: t === d.selected_track }, t))); trackSel.parentElement.style.display = d.tracks.length ? '' : 'none';
    const c = d.credits;
    const donePct = Math.round((100 * (Number(c.completed) || 0)) / Math.max(1, Number(c.total) || 1));
    const hasOfficialPdf = d.program.source_kind === 'official' && d.program.source_url;
    put(body,
      d.is_students_own_programme ? null : h('div', { class: 'alert info' }, `What-if: this is ${d.program.name}, not your programme. Courses you have already passed count wherever the same course code appears. Nothing is changed.`),
      h('div', { class: 'grid g4', style: 'margin-bottom:18px' },
        statCard('Completed (credit hours)', c.completed, `${donePct}% of programme`, { accent: 'courses', icon: 'award', progress: progressBar(donePct) }),
        statCard('In progress (credit hours)', c.in_progress, d.term || null, { accent: 'courses', icon: 'clock' }),
        statCard('Remaining (credit hours)', c.remaining, null, { accent: 'courses', icon: 'courses' }),
        statCard('Programme total (credit hours)', c.total, d.program.curriculum_batch ? `Batch: ${d.program.curriculum_batch}` : null, { accent: 'courses', icon: 'shield' })),
      d.timetable_conflicts.length ? h('div', { class: 'alert warn' }, 'Timetable clashes with your registered courses: ', d.timetable_conflicts.map(x => `${x.course} vs ${x.conflicts_with}`).join(', ')) : null,
      d.semesters.map(sem => h('div', { class: 'card' },
        h('div', { class: 'card-head' },
          h('h3', null, `Semester ${sem.semester}`),
          h('span', { class: 'small muted tnum' }, `${sem.credits_completed} of ${sem.credits_total ?? sem.courses.reduce((a, x) => a + Number(x.credit_hours || 0), 0)} credit hours completed${sem.credits_in_progress ? ` · ${sem.credits_in_progress} in progress` : ''}`)),
        table([{ label: 'Code', render: x => x.course_code ? h('b', { class: 'tnum' }, x.course_code) : '—' }, { label: 'Course', key: 'title' }, { label: 'Cr', key: 'credit_hours', class: 'tnum' },
          { label: 'Prerequisites', render: x => x.prerequisites || '—' }, { label: 'Status', render: x => h('span', null, badge(...STATUS[x.status]), x.missing_prerequisites.length ? h('div', { class: 'small muted' }, `needs ${x.missing_prerequisites.join(', ')}`) : null) },
          { label: 'Offered now', render: x => x.course_code ? (x.offered_this_term ? badge('yes', 'ok') : badge('not scheduled', 'mute')) : '—' }], sem.courses))),
      h('p', { class: 'small muted' }, d.notes.join(' '), ' ',
        hasOfficialPdf ? h('a', { href: d.program.source_page ? `${d.program.source_url}#page=${d.program.source_page}` : d.program.source_url, target: '_blank', rel: 'noopener' }, 'Degree plan in the prospectus') : 'Standard programme curriculum.'));
  };
  const draw = async (code, track) => {
    try { renderDegree(await api.get('/api/courses/me/degree-progress' + qs({ program: code, track }))); }
    catch (e) { put(body, errorBox(e)); }
  };
  prog.addEventListener('change', () => draw(prog.value)); trackSel.addEventListener('change', () => draw(prog.value, trackSel.value));
  wrap.append(h('div', { class: 'card' }, h('div', { class: 'row' }, h('div', { style: 'min-width:260px;flex:1' }, field('Degree programme', prog)), h('div', { style: 'min-width:260px;flex:1' }, field('Track (semesters 5-8)', trackSel)))), body);
  if (mine.program) renderDegree(mine); else await draw(initialCode, mine.selected_track);
  return wrap;
}

async function planner() {
  const wrap = h('div');
  const recOut = h('div'); const interests = h('input', { placeholder: 'e.g. machine learning, embedded systems', 'aria-label': 'Academic interests' });
  const [prof, minors, all] = await Promise.all([api.get('/api/courses/me/record'), api.get('/api/courses/minors'), api.get('/api/courses?offered_only=false')]);
  interests.value = (prof.profile && prof.profile.interests) || '';
  async function recs(save) {
    if (save) await api.put('/api/courses/me/interests', { interests: interests.value });
    const r = await api.get('/api/courses/me/recommendations' + qs({ interests: interests.value }));
    clear(recOut).append(table([{ label: 'Course', render: x => h('b', null, `${x.course_code} – ${x.title}`) }, { label: 'Why', key: 'reason' }, { label: 'Eligible now', render: x => badge(x.eligible_now ? 'available' : 'blocked_prerequisites') }], r.recommendations, { empty: 'No matching electives found — try different interests.', emptyIcon: 'courses' }));
  }
  wrap.append(h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('courses', 'card-title-icon accent-courses'), 'Elective recommendations')),
    h('div', { class: 'row' }, h('div', { style: 'flex:1;min-width:240px' }, interests),
      h('button', { type: 'button', class: 'btn primary', onclick: () => recs(false).catch(e => toast(e.message, 'bad')) }, 'Recommend'),
      h('button', { type: 'button', class: 'btn', onclick: () => recs(true).catch(e => toast(e.message, 'bad')) }, 'Save as my interests')),
    h('div', { style: 'margin-top:14px' }, recOut)));
  recs(false);
  const official = minors.filter(m => m.status === 'official'), unverified = minors.filter(m => m.status !== 'official');
  const out = h('div'); const sel = h('select', { multiple: true, size: Math.max(2, official.length) }, official.map(m => h('option', { value: m.minor_name, selected: true }, m.minor_name)));
  const extra = h('select', { multiple: true, size: 5 }, all.filter(c => c.student_status !== 'completed').map(c => h('option', { value: c.course_code }, `${c.course_code} – ${c.title}`)));
  wrap.append(h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('award', 'card-title-icon accent-courses'), 'What-if degree & minor simulator')),
    h('div', { class: 'grid g2' }, field('Official minor(s) to evaluate', sel, unverified.length ? `Only officially published minors are listed. ${unverified.length} other minor(s) in the system are unverified and under administrator review.` : 'Hold Ctrl/Cmd to compare several minors'), field('Assume I also complete…', extra, 'Hypothetical courses — nothing is registered')),
    h('button', { type: 'button', class: 'btn primary', style: 'margin-top:8px', onclick: async () => {
      try {
        const r = await api.post('/api/courses/me/what-if', { minors: [...sel.selectedOptions].map(o => o.value), hypothetical_courses: [...extra.selectedOptions].map(o => o.value) });
        put(clear(out), r.minors.map(m => h('div', { class: 'card flat', style: 'margin-top:12px' },
          h('div', { class: 'row spread', style: 'margin-bottom:8px' }, h('h3', { style: 'margin:0' }, m.minor), m.progress_pct == null ? badge('official · no fixed requirement', 'info') : badge(`${m.progress_pct}% planned`, m.progress_pct >= 100 ? 'ok' : 'info')),
          m.progress_pct != null ? h('div', { style: 'margin-bottom:10px' }, progressBar(m.progress_pct)) : null,
          m.requirement_note ? h('div', { class: 'alert info' }, m.requirement_note) : null,
          m.course_pool ? h('p', null, h('b', null, 'Courses the prospectus lists for this minor: '), m.course_pool.join(', '), h('br'), 'You have completed: ', m.pool_completed.join(', ') || '—', h('br'), 'In progress / assumed: ', m.pool_in_progress.join(', ') || '—') : null,
          m.required_courses.length ? h('p', null, 'Completed: ', m.completed.join(', ') || '—', h('br'), 'In progress / assumed: ', m.in_progress_or_planned.join(', ') || '—', h('br'), 'Still needed: ', m.remaining.join(', ') || 'none', ` (${m.credits_remaining} credit hours)`) : null,
          m.source_url ? h('p', { class: 'small muted' }, m.offered_by ? `${m.offered_by} · ` : '', h('a', { href: m.source_url, target: '_blank', rel: 'noopener' }, 'Minor in the prospectus')) : null,
          Object.keys(m.prerequisite_blockers).length ? h('div', { class: 'alert warn' }, 'Blocked by prerequisites: ', Object.entries(m.prerequisite_blockers).map(([c, p]) => `${c} needs ${p.join(', ')}`).join(' · ')) : null,
          m.eligible_next.length ? h('p', null, h('b', null, 'You can take next: '), m.eligible_next.join(', ')) : null)),
          Object.keys(r.shared_courses_between_minors).length ? h('div', { class: 'alert info', style: 'margin-top:12px' }, 'Shared between minors: ', Object.entries(r.shared_courses_between_minors).map(([k, v]) => `${k}: ${v.join(', ')}`).join(' · ')) : null);
      } catch (e) { toast(e.message, 'bad'); } } }, 'Simulate'), h('div', { style: 'margin-top:12px' }, out)));
  return wrap;
}

async function ask() {
  const out = h('div', { class: 'ask-out', 'aria-live': 'polite' });
  const q = h('input', { placeholder: 'e.g. What is the add/drop policy?', maxlength: 500, 'aria-label': 'Your question' });
  const btn = h('button', { type: 'button', class: 'btn primary' }, 'Ask');
  const go = async () => {
    if (btn.disabled) return;
    btn.disabled = true; btn.textContent = 'Searching…';
    try {
      const r = await api.post('/api/courses/ask', { question: q.value });
      if (!r.found) { put(out, h('div', { class: 'alert warn' }, r.answer)); return; }
      const srcs = r.sources || [];
      put(out, h('div', { class: 'card flat ask-answer' }, h('div', { html: md(r.answer) }),
        srcs.length ? h('details', { class: 'ask-sources small muted' }, h('summary', null, srcs.length === 1 ? 'Source' : `Sources (${srcs.length})`),
          h('ul', null, srcs.map(s => h('li', null, h('a', { href: s.link, target: '_blank', rel: 'noopener' }, s.label), s.page ? `, p. ${s.page}` : '')))) : null));
    } catch (e) { put(out, errorBox(e)); }
    finally { btn.disabled = false; btn.textContent = 'Ask'; }
  };
  btn.addEventListener('click', go);
  q.addEventListener('keydown', e => { if (e.key === 'Enter') go(); });
  return h('div', { class: 'card' },
    h('div', { class: 'card-head' }, h('h2', null, iconSpan('courses', 'card-title-icon accent-courses'), 'Ask GIKI')),
    h('p', { class: 'muted', style: 'margin-bottom:14px' }, 'Answers from official GIKI documents.'),
    h('div', { class: 'row' }, h('div', { style: 'flex:1' }, q), btn), h('div', { style: 'margin-top:14px' }, out));
}

async function record() {
  const r = await api.get('/api/courses/me/record');
  const wrap = h('div');
  wrap.append(h('div', { class: 'grid g4', style: 'margin-bottom:18px' },
    statCard('Cumulative CGPA', r.cgpa != null ? r.cgpa.toFixed(2) : '—', r.gpa_credits ? `${r.gpa_credits} GPA credit hours` : 'No graded credits yet', { accent: 'courses', icon: 'award' }),
    statCard('Credits earned', r.credits_earned, 'Accumulated completed credits', { accent: 'courses', icon: 'courses' }),
    statCard('In progress', r.in_progress_credits || 0, r.current_term ? `${r.current_term} (ongoing)` : 'Current term', { accent: 'courses', icon: 'clock' }),
    h('div', { class: 'card stat', 'data-accent': 'courses' },
      h('div', { class: 'stat-top' }, h('div', { class: 'l' }, 'Programme'), iconSpan('shield')),
      h('div', { style: 'font-weight:700;font-size:15px;margin-top:4px' }, r.profile.program || '—'),
      h('div', { class: 's' }, [r.profile.current_semester ? `Semester ${r.profile.current_semester}` : null, r.profile.admission_batch ? `Batch ${r.profile.admission_batch}` : null].filter(Boolean).join(' · ') || '—'))));
  if (!r.terms.length) { wrap.append(h('div', { class: 'card empty' }, [...emptyState('No academic records on file.', { icon: 'courses' }).childNodes])); return wrap; }

  const sel = select([['', 'All semesters'], ...r.terms.map(t => [t.term, `Semester ${t.semester_number} · ${t.term} (${t.status === 'in_progress' ? 'In Progress' : 'Completed'})`])], '', { id: 'record-semester-filter', 'aria-label': 'Filter by semester' });
  const listHolder = h('div');
  const renderTerms = () => {
    const shown = sel.value ? r.terms.filter(t => t.term === sel.value) : [...r.terms].reverse();
    put(listHolder, shown.map(t => {
      const ongoing = t.status === 'in_progress';
      const summary = ongoing
        ? `${t.credits} credit hours registered · Grades pending`
        : [t.gpa != null ? `Semester GPA ${t.gpa.toFixed(2)}` : null, t.cumulative_cgpa != null ? `Cumulative CGPA ${t.cumulative_cgpa.toFixed(2)}` : null, `${t.earned_credits ?? t.credits} credits`].filter(Boolean).join(' · ');
      return h('div', { class: 'card record-term', style: 'margin-bottom:14px' },
        h('div', { class: 'card-head' },
          h('div', { class: 'row', style: 'gap:10px;align-items:center' },
            h('h3', { style: 'margin:0' }, t.semester_number ? `Semester ${t.semester_number} · ${t.term}` : t.term),
            badge(ongoing ? 'In Progress' : 'Completed', ongoing ? 'info' : 'ok')),
          h('span', { class: 'small muted tnum' }, summary)),
        table([
          { label: 'Code', render: x => h('b', { class: 'tnum' }, x.course_code) },
          { label: 'Course name', key: 'title' },
          { label: 'Credits', key: 'credits', class: 'tnum' },
          { label: 'Grade', render: x => x.grade ? h('span', null, badge(x.grade, gradeTone(x.grade)), x.repeated ? h('span', { class: 'small muted' }, ' repeated') : null) : h('span', { class: 'muted' }, '—') },
          { label: 'Grade points', class: 'tnum', render: x => x.grade_points != null ? Number(x.grade_points).toFixed(2) : h('span', { class: 'muted' }, '—') },
          { label: 'Status', render: x => badge(x.status === 'in_progress' ? 'In Progress' : 'Completed', x.status === 'in_progress' ? 'info' : 'ok') },
        ], t.courses));
    }));
  };
  sel.addEventListener('change', renderTerms);
  renderTerms();
  wrap.append(h('div', { class: 'card', style: 'padding:14px 16px;margin-bottom:14px' },
    h('div', { class: 'row spread', style: 'flex-wrap:wrap;gap:10px' },
      h('div', { style: 'min-width:260px;flex:1;max-width:420px' }, field('View semester', sel)),
      !r.unofficial ? badge('Registrar verified', 'ok') : null)),
    listHolder,
    h('p', { class: 'small muted' }, 'CGPA counts the latest attempt of each completed course; W, I, E, P and ongoing courses are excluded from GPA.'));
  return wrap;
}
