import { api } from '../api.js';
import { h, pageHead, field, form, toast, badge, passwordInput, iconSpan } from '../ui.js';

export async function render(root, { user }) {
  root.append(pageHead('Profile & Account', 'Your account details and password.'));
  root.append(h('div', { class: 'grid g2' },
    h('div', { class: 'card' },
      h('div', { class: 'card-head' }, h('h2', null, iconSpan('shield', 'card-title-icon accent-courses'), 'Account')),
      h('div', { class: 'kvs', style: 'margin-bottom:14px' },
        h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Name'), h('b', null, user.full_name)),
        h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'ID'), h('span', { class: 'tnum' }, user.user_id)),
        h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Role'), h('span', null, badge(user.role, user.role === 'admin' ? 'bad' : 'info'))),
        user.role === 'admin' ? h('div', { class: 'kv' }, h('span', { class: 'muted' }, 'Scopes'), h('span', null, user.scopes.join(', '))) : null),
      h('p', { class: 'small muted' }, 'Your role and permissions are stored on the server and cannot be changed from this page.')),
    h('div', { class: 'card' },
      h('div', { class: 'card-head' }, h('h2', null, iconSpan('shield', 'card-title-icon accent-req'), 'Change password')),
      form([field('Current password', passwordInput({ name: 'current_password', autocomplete: 'current-password' })),
            field('New password', passwordInput({ name: 'new_password', autocomplete: 'new-password' }), 'At least 8 characters with letters and digits'),
            field('Confirm new password', passwordInput({ name: 'confirm_password', autocomplete: 'new-password' }))],
        async (d) => { await api.post('/api/auth/change-password', d); toast('Password changed. Your session has been renewed.', 'ok'); }, 'Change password'))));
}
