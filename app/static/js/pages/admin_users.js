import { api, qs } from '../api.js';
import { h, clear, table, badge, modal, confirmDialog, toast, field, select, pageHead } from '../ui.js';

const SCOPES = ['super', 'academic', 'mess', 'requisition'];
export async function render(root, ctx) {
  root.append(pageHead('Users & Roles', 'Accounts, roles, administrative scopes and passwords.'));
  const out = h('div'); const q = h('input', { type: 'search', placeholder: 'Search by ID, name or email…' }); const role = select([['', 'All roles'], 'student', 'faculty', 'admin'], '');
  const picked = new Set();
  const resetBtn = h('button', { class: 'btn', disabled: true, onclick: () => (picked.size === 1 ? resetOne(rowsById[[...picked][0]]) : previewFlow('selected', [...picked])) }, 'Reset passwords');
  let rowsById = {};
  const syncBtn = () => { resetBtn.disabled = !picked.size; resetBtn.textContent = picked.size ? `Reset passwords (${picked.size})` : 'Reset passwords'; };
  const resettable = (u) => u.role === 'student' || u.role === 'faculty';
  const STATE = { none: ['no password', 'warn'], temporary: ['temporary', 'info'], personal: ['own password', 'ok'] };
  const provisionBtn = h('button', { class: 'btn', id: 'provision-needed', onclick: () => previewFlow('needs_provisioning') }, 'Provision accounts');
  async function load() {
    const rows = await api.get('/api/admin/users' + qs({ q: q.value, role: role.value })); rowsById = Object.fromEntries(rows.map(u => [u.user_id, u]));
    picked.clear(); syncBtn();
    clear(out).append(table([
      { label: '', render: u => resettable(u) ? h('input', { type: 'checkbox', class: 'pick', style: 'width:auto', 'data-user': u.user_id, 'aria-label': `Select ${u.user_id}`, onchange: (e) => { e.target.checked ? picked.add(u.user_id) : picked.delete(u.user_id); syncBtn(); } }) : null },
      { label: 'ID', render: u => h('b', null, u.user_id) }, { label: 'Name', key: 'full_name' }, { label: 'Email', key: 'email' }, { label: 'Role', render: u => badge(u.role, u.role === 'admin' ? 'bad' : u.role === 'faculty' ? 'info' : 'mute') },
      { label: 'Scopes', render: u => u.scopes || '—' }, { label: 'Password', render: u => badge(...(STATE[u.credential_state] || STATE.none)) }, { label: 'Active', render: u => badge(u.is_active ? 'active' : 'cancelled') },
      { label: '', class: 'nowrap', render: u => h('span', { class: 'row' }, h('button', { type: 'button', class: 'btn sm', onclick: () => edit(u) }, 'Edit'),
        resettable(u) ? h('button', { type: 'button', class: 'btn sm', onclick: () => resetOne(u) }, 'Reset password') : h('button', { type: 'button', class: 'btn sm', onclick: () => reset(u) }, 'Set password'),
        u.role === 'student' ? h('button', { type: 'button', class: 'btn sm danger', onclick: () => removeStudent(u) }, 'Delete') : null) }], rows));
  }
  async function removeStudent(u) {
    if (!(await confirmDialog(`Delete student ${u.user_id}?`, `This permanently removes ${u.full_name} (${u.email}) and their enrollments, mess records, bookings, and requisitions from G-Cortex. This cannot be undone.`, 'Delete student', 'danger'))) return;
    try { const r = await api.del(`/api/admin/users/${encodeURIComponent(u.user_id)}`); toast(r.message || 'Student deleted.', 'ok'); load(); }
    catch (e) { toast(e.message, 'bad', 7000); }
  }
  function edit(u) {
    const r = select(['student', 'faculty', 'admin'], u.role); const act = select([['true', 'Active'], ['false', 'Deactivated']], String(u.is_active));
    const enr = select([['active', 'Active student'], ['graduating', 'Graduating (eligible for final clearance)'], ['graduated', 'Graduated'], ['withdrawn', 'Withdrawn']], u.enrollment_status || 'active');
    const sc = SCOPES.map(s => h('label', { style: 'display:inline-flex;gap:6px;margin-right:14px;font-weight:500' }, h('input', { type: 'checkbox', value: s, checked: (u.scopes || '').split(',').includes(s), style: 'width:auto' }), s));
    modal({ title: `Edit ${u.user_id}`, body: h('div', null, field('Role', r), field('Administrative scopes (admins only)', h('div', null, sc), 'super = everything; others are limited to one area of responsibility'),
      u.role === 'student' ? field('Student graduation / enrollment status', enr, 'Final mess clearance is restricted to graduating or departed students') : null,
      field('Account', act)),
      actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Save', kind: 'primary', onClick: async (close) => { await api.put(`/api/admin/users/${u.user_id}`, { role: r.value, scopes: sc.map(l => l.firstChild).filter(i => i.checked).map(i => i.value), is_active: act.value === 'true', ...(u.role === 'student' ? { enrollment_status: enr.value } : {}) }); close(); toast('User updated. Their sessions were signed out.', 'ok'); load(); } }] });
  }
  function reset(u) {
    const pw = h('input', { type: 'text', autocomplete: 'off', placeholder: 'Temporary password' });
    modal({ title: `Set temporary password for ${u.user_id}`, body: field('Temporary password', pw, 'Min 8 characters with letters and digits. The user must change it at next sign-in.'), actions: [{ label: 'Set password', kind: 'primary', onClick: async (close) => { await api.post(`/api/admin/users/${u.user_id}/password`, { password: pw.value }); close(); toast('Password set.', 'ok'); load(); } }] });
  }
  async function resetOne(u) {
    const own = u.credential_state === 'personal';
    if (!(await confirmDialog(`Reset the password of ${u.user_id}?`, (own ? `${u.full_name} has already chosen their own password; it will stop working. ` : '')
      + 'The account gets a new random temporary password and is signed out. The user must choose a new password at next sign-in.', 'Reset', own ? 'danger' : 'primary'))) return;
    try { const r = await api.post('/api/admin/users/reset-initial-passwords', { user_ids: [u.user_id] }); showCredentials(r.credentials); load(); }
    catch (e) { toast(e.message, 'bad', 7000); }
  }
  // Bulk runs: the server previews exactly which accounts change, and only runs with that preview's confirmation.
  async function previewFlow(mode, ids) {
    let p;
    try { p = await api.post('/api/admin/users/provisioning/preview', { mode, user_ids: ids || null }); } catch (e) { return toast(e.message, 'bad', 7000); }
    if (!p.count && !p.excluded.length) return toast('Every student and faculty account already has a password of its own.', 'ok', 6000);
    const ack = h('input', { type: 'checkbox', id: 'ack-personal', style: 'width:auto' });
    const body = h('div', { id: 'provision-preview' },
      h('p', null, mode === 'needs_provisioning' ? 'Active students and faculty without a password of their own get a new random temporary password. Accounts whose owners have chosen a password are left alone.'
        : 'The selected accounts get a new random temporary password.', ' Everyone affected is signed out and must choose a new password at next sign-in.'),
      h('div', { class: 'row', style: 'gap:8px;flex-wrap:wrap;margin-bottom:8px' }, badge(`${p.count} account(s)`, 'info'), p.counts.none ? badge(`${p.counts.none} without password`, 'warn') : null,
        p.counts.temporary ? badge(`${p.counts.temporary} unused temporary`, 'info') : null, p.counts.personal ? badge(`${p.counts.personal} own password`, 'bad') : null),
      p.excluded.length ? h('div', { class: 'alert warn' }, 'Cannot be reset here: ', p.excluded.map(e => `${e.user_id} (${e.reason})`).join(', '), '. Remove them from the selection.') : null,
      p.counts.personal ? h('label', { class: 'alert bad', style: 'display:flex;gap:8px;align-items:flex-start' }, ack, `${p.counts.personal} of these users chose their own password. I understand those passwords will stop working.`) : null,
      h('div', { style: 'max-height:260px;overflow:auto' }, table([{ label: 'ID', render: a => h('b', null, a.user_id) }, { label: 'Name', key: 'full_name' }, { label: 'Role', key: 'role' },
        { label: 'Password now', render: a => badge(...(STATE[a.credential_state] || STATE.none)) }], p.accounts, { empty: 'No account to change.' })));
    const go = p.count && !p.excluded.length;
    modal({ title: mode === 'needs_provisioning' ? 'Provision accounts' : `Reset ${p.count} passwords`, wide: true, body, actions: [{ label: 'Cancel', onClick: c => c() },
      ...(go ? [{ label: `Generate ${p.count} password${p.count === 1 ? '' : 's'}`, kind: p.counts.personal ? 'danger' : 'primary', onClick: async (close) => {
        if (p.counts.personal && !ack.checked) { toast('Please confirm that the users\' own passwords will be replaced.', 'bad'); return false; }
        try { const r = await api.post('/api/admin/users/provisioning', { mode, user_ids: ids || null, confirmation: p.confirmation, overwrite_personal: !!p.counts.personal && ack.checked });
          close(); showCredentials(r.credentials); load(); }
        catch (e) { if (e.code === 'preview_stale') { close(); toast(e.message, 'bad', 6000); previewFlow(mode, ids); return; } throw e; } } }] : [])] });
  }
  function create() {
    const f = { user_id: h('input', { maxlength: 10 }), full_name: h('input'), email: h('input', { type: 'email' }), role: select(['student', 'faculty', 'admin'], 'student'), password: h('input', { type: 'text', autocomplete: 'off' }) };
    const sc = SCOPES.map(s => h('label', { style: 'display:inline-flex;gap:6px;margin-right:14px;font-weight:500' }, h('input', { type: 'checkbox', value: s, style: 'width:auto' }), s));
    modal({ title: 'Add user', body: h('div', { class: 'form-grid' }, field('User ID / reg. no.', f.user_id), field('Full name', f.full_name), field('Email', f.email), field('Role', f.role), field('Temporary password (administrators)', f.password, 'Students and faculty get a random temporary password, shown once'), field('Scopes (admins)', h('div', null, sc))),
      actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Create', kind: 'primary', onClick: async (close) => {
        const admin = f.role.value === 'admin';
        const r = await api.post('/api/admin/users', { user_id: f.user_id.value, full_name: f.full_name.value, email: f.email.value, role: f.role.value, password: admin ? (f.password.value || null) : null, scopes: sc.map(l => l.firstChild).filter(i => i.checked).map(i => i.value) });
        close(); load();
        if (r.temporary_password) showCredentials([{ user_id: r.user_id, email: f.email.value, role: r.role, temporary_password: r.temporary_password }]); else toast('User created.', 'ok'); } }] });
  }
  q.addEventListener('input', () => { clearTimeout(q._t); q._t = setTimeout(load, 250); }); role.addEventListener('change', load);
  root.append(h('div', { class: 'card', style: 'padding:14px 16px' }, h('div', { class: 'row' }, h('div', { style: 'flex:1;min-width:220px' }, q), h('div', null, role), provisionBtn, resetBtn, h('button', { type: 'button', class: 'btn primary', onclick: create }, '+ Add user'))), out); await load();
}

// Temporary passwords exist only in this dialog: they are not stored in readable form and cannot be retrieved later.
function showCredentials(creds) {
  const text = creds.map(c => `${c.user_id}\t${c.email}\t${c.temporary_password}`).join('\n');
  modal({ title: creds.length === 1 ? 'Temporary password' : `${creds.length} temporary passwords`, wide: true, body: h('div', { id: 'one-time-credentials' },
    h('div', { class: 'alert warn' }, 'Shown only once. Give each password to its owner; they must change it at first sign-in.'),
    table([{ label: 'ID', render: c => h('b', null, c.user_id) }, { label: 'Email', key: 'email' }, { label: 'Temporary password', render: c => h('code', { class: 'temp-pw' }, c.temporary_password) }], creds)),
    actions: [{ label: 'Copy all', onClick: async () => { try { await navigator.clipboard.writeText(text); toast('Copied.', 'ok'); } catch (_) { toast('Copy failed; select the text instead.', 'bad'); } } },
              { label: 'Done', kind: 'primary', onClick: c => c() }] });
}
