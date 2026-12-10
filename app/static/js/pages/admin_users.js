import { api, qs } from '../api.js';
import { h, clear, table, badge, modal, confirmDialog, toast, field, select, pageHead } from '../ui.js';

const SCOPES = ['super', 'academic', 'mess', 'requisition'];
export async function render(root, ctx) {
  root.append(pageHead('Users & Roles', 'Roles and administrative scopes are stored in the database and enforced by the backend.'));
  const out = h('div'); const q = h('input', { type: 'search', placeholder: 'Search by ID, name or email…' }); const role = select([['', 'All roles'], 'student', 'faculty', 'admin'], '');
  const picked = new Set();
  const resetBtn = h('button', { class: 'btn', disabled: true, onclick: () => resetMany([...picked]) }, 'Reset passwords');
  const syncBtn = () => { resetBtn.disabled = !picked.size; resetBtn.textContent = picked.size ? `Reset passwords (${picked.size})` : 'Reset passwords'; };
  const resettable = (u) => u.role === 'student' || u.role === 'faculty';
  async function load() {
    const rows = await api.get('/api/admin/users' + qs({ q: q.value, role: role.value }));
    picked.clear(); syncBtn();
    clear(out).append(table([
      { label: '', render: u => resettable(u) ? h('input', { type: 'checkbox', class: 'pick', style: 'width:auto', 'data-user': u.user_id, 'aria-label': `Select ${u.user_id}`, onchange: (e) => { e.target.checked ? picked.add(u.user_id) : picked.delete(u.user_id); syncBtn(); } }) : null },
      { label: 'ID', render: u => h('b', null, u.user_id) }, { label: 'Name', key: 'full_name' }, { label: 'Email', key: 'email' }, { label: 'Role', render: u => badge(u.role, u.role === 'admin' ? 'bad' : u.role === 'faculty' ? 'info' : 'mute') },
      { label: 'Scopes', render: u => u.scopes || '—' }, { label: 'Password', render: u => badge(u.has_password ? 'set' : 'not set', u.has_password ? 'ok' : 'warn') }, { label: 'Active', render: u => badge(u.is_active ? 'active' : 'cancelled') },
      { label: '', render: u => h('span', { class: 'row' }, h('button', { class: 'btn sm', onclick: () => edit(u) }, 'Edit'),
        resettable(u) ? h('button', { class: 'btn sm', onclick: () => resetMany([u.user_id]) }, 'Reset password') : h('button', { class: 'btn sm', onclick: () => reset(u) }, 'Set password')) }], rows));
  }
  function edit(u) {
    const r = select(['student', 'faculty', 'admin'], u.role); const act = select([['true', 'Active'], ['false', 'Deactivated']], String(u.is_active));
    const sc = SCOPES.map(s => h('label', { style: 'display:inline-flex;gap:6px;margin-right:14px;font-weight:500' }, h('input', { type: 'checkbox', value: s, checked: (u.scopes || '').split(',').includes(s), style: 'width:auto' }), s));
    modal({ title: `Edit ${u.user_id}`, body: h('div', null, field('Role', r), field('Administrative scopes (admins only)', h('div', null, sc), 'super = everything; others are limited to one area of responsibility'), field('Account', act)),
      actions: [{ label: 'Cancel', onClick: c => c() }, { label: 'Save', kind: 'primary', onClick: async (close) => { await api.put(`/api/admin/users/${u.user_id}`, { role: r.value, scopes: sc.map(l => l.firstChild).filter(i => i.checked).map(i => i.value), is_active: act.value === 'true' }); close(); toast('User updated. Their sessions were signed out.', 'ok'); load(); } }] });
  }
  function reset(u) {
    const pw = h('input', { type: 'text', autocomplete: 'off', placeholder: 'Temporary password' });
    modal({ title: `Set temporary password for ${u.user_id}`, body: field('Temporary password', pw, 'Min 8 characters with letters and digits. The user must change it at next sign-in.'), actions: [{ label: 'Set password', kind: 'primary', onClick: async (close) => { await api.post(`/api/admin/users/${u.user_id}/password`, { password: pw.value }); close(); toast('Password set.', 'ok'); load(); } }] });
  }
  async function resetMany(ids) {
    if (!(await confirmDialog(ids.length === 1 ? `Reset the password of ${ids[0]}?` : `Reset ${ids.length} passwords?`,
      'Each account gets a new random temporary password and is signed out. The user must choose a new password at next sign-in.', 'Reset'))) return;
    try { const r = await api.post('/api/admin/users/reset-initial-passwords', { user_ids: ids }); showCredentials(r.credentials); load(); }
    catch (e) { toast(e.message, 'bad', 7000); }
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
  root.append(h('div', { class: 'row', style: 'margin-bottom:12px' }, h('div', { style: 'flex:1;min-width:220px' }, q), h('div', null, role), resetBtn, h('button', { class: 'btn primary', onclick: create }, '+ Add user')), out); await load();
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
