import { api } from './api.js';
import { h, clear, toast, put, passwordInput, field, form, ICONS, themeToggleButton } from './ui.js';

const root = document.getElementById('app');
const S = { user: null };

// Top-navigation model. A leaf is [href, label]; a group is [label, [[href, label], ...]]. Only items the user may use are listed
// (the backend still enforces every permission - hiding is convenience, not security).
function navFor(u) {
  if (u.role === 'student') return [
    ['#/dashboard', 'Dashboard'], ['#/courses', 'Courses'], ['#/mess', 'Mess'], ['#/requisitions', 'Requisitions'],
    ['Facilities', [['#/sports', 'Sports Booking'], ['#/equipment', 'Lab Equipment']]], ['#/assistant', 'AI Assistant'],
  ];
  if (u.role === 'faculty') return [['#/approvals', 'Approvals'], ['#/mess-forecast', 'Mess Forecast'], ['#/assistant', 'AI Assistant']];
  const has = (s) => u.scopes.includes('super') || u.scopes.includes(s);
  const items = [['#/admin', 'Admin Dashboard']];
  if (has('academic')) items.push(['Academics', [['#/admin/courses', 'Course Management'], ['#/admin/knowledge', 'Official GIKI Data']]]);
  if (has('super')) items.push(['#/admin/users', 'Student Management']);
  if (has('mess')) items.push(['#/admin/mess', 'Mess Administration']);
  if (has('requisition')) items.push(['#/admin/requisitions', 'Requisition Approvals'], ['Resources', [['#/admin/societies', 'Society Management'], ['#/admin/sports', 'Sports & Venues'], ['#/admin/equipment', 'Equipment Inventory']]]);
  const reports = [['#/admin/reports', 'Reports & Analytics']];
  if (has('super')) reports.push(['#/admin/settings', 'Rules & Settings'], ['#/admin/audit', 'Audit & Events']);
  items.push(['Reports & System', reports]);
  return items;
}

const routes = {
  '/dashboard': () => import('./pages/dashboard.js'), '/courses': () => import('./pages/courses.js'), '/mess': () => import('./pages/mess.js'),
  '/requisitions': () => import('./pages/requisitions.js'), '/sports': () => import('./pages/sports.js'), '/equipment': () => import('./pages/equipment.js'),
  '/notifications': () => import('./pages/notifications.js'), '/assistant': () => import('./pages/assistant.js'), '/approvals': () => import('./pages/approvals.js'),
  '/mess-forecast': () => import('./pages/forecast.js'),
  '/admin': () => import('./pages/admin_dashboard.js'), '/admin/reports': () => import('./pages/admin_overview.js'), '/admin/knowledge': () => import('./pages/admin_knowledge.js'), '/profile': () => import('./pages/profile.js'), '/admin/courses': () => import('./pages/admin_courses.js'), '/admin/mess': () => import('./pages/admin_mess.js'),
  '/admin/requisitions': () => import('./pages/admin_requisitions.js'), '/admin/sports': () => import('./pages/admin_sports.js'), '/admin/societies': () => import('./pages/admin_societies.js'),
  '/admin/equipment': () => import('./pages/admin_equipment.js'), '/admin/users': () => import('./pages/admin_users.js'),
  '/admin/settings': () => import('./pages/admin_settings.js'), '/admin/audit': () => import('./pages/admin_audit.js'),
};
const home = () => ({ student: '#/dashboard', faculty: '#/approvals', admin: '#/admin' }[S.user.role]);

const BELL = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/></svg>';
let content, chatDrawer, bell, lastBellSync = 0, navSeq = 0;
const setBell = (n) => {
  if (!bell) return;
  const count = Number(n) || 0;
  bell.innerHTML = BELL + (count ? `<span class="bell-n">${count}</span>` : '');
  const label = count ? `Notifications, ${count} unread` : 'Notifications';
  bell.setAttribute('aria-label', label);
  bell.setAttribute('data-tooltip', label);
  lastBellSync = Date.now();
};
export const refresh = () => { api.clearCache(); return route(); };

function pageSkeleton() {
  return h('div', { class: 'page-root' },
    h('div', { class: 'page-head' },
      h('div', { class: 'page-head-inner' },
        h('div', { class: 'skel skel-title' }),
        h('div', { class: 'skel skel-sub' }))),
    h('div', { class: 'page-body' },
      h('div', { class: 'grid g4', style: 'margin-bottom:18px' },
        [0, 1, 2, 3].map(() => h('div', { class: 'card skel-card' }, h('div', { class: 'skel skel-line sm' }), h('div', { class: 'skel skel-val' }), h('div', { class: 'skel skel-line' })))),
      h('div', { class: 'card skel-card', style: 'min-height:140px' },
        h('div', { class: 'skel skel-line sm' }), h('div', { class: 'skel skel-line' }), h('div', { class: 'skel skel-line' }))));
}

let prefetched = false;
function prefetchCommonRoutes(role) {
  if (prefetched) return;
  prefetched = true;
  const list = role === 'student' ? ['/courses', '/mess', '/requisitions'] : role === 'admin' ? ['/admin/mess', '/admin/courses', '/admin/users'] : [];
  const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 600));
  idle(() => list.forEach(p => routes[p] && routes[p]().catch(() => {})));
}

function closeDropdowns() {
  document.querySelectorAll('.dd.open').forEach(d => {
    d.classList.remove('open');
    const btn = d.querySelector('[aria-haspopup="true"]');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  });
}

async function route() {
  if (!S.user) return renderLogin();
  if (S.user.must_change_password) return document.getElementById('force-password') ? undefined : renderForcePasswordChange();   // nothing else is reachable until the password is changed
  const path = (location.hash.replace(/^#/, '') || '').split('?')[0];
  if (!routes[path]) { location.hash = home(); return; }
  const mine = ++navSeq;
  document.body.classList.toggle('on-assistant', path === '/assistant');
  markActive(path);
  const topnav = document.getElementById('topnav');
  if (topnav) {
    topnav.classList.remove('open');
    const mb = topnav.querySelector('.menu-btn');
    if (mb) mb.setAttribute('aria-expanded', 'false');
  }
  closeDropdowns();
  // Defer skeleton briefly (80ms) so warm/cached navigations swap instantaneously with zero flicker
  const skelTimer = setTimeout(() => { if (mine === navSeq) clear(content).append(pageSkeleton()); }, 80);
  try {
    const mod = await routes[path]();
    if (mine !== navSeq) { clearTimeout(skelTimer); return; }
    const frag = h('div', { class: 'page-root' });
    await mod.render(frag, { user: S.user, refresh: () => { api.clearCache(); return route(); }, syncBell: setBell });
    clearTimeout(skelTimer);
    if (mine !== navSeq) return;
    // Separate full-bleed hero page-head from overlapping centered page-body cleanly across all pages
    const first = frag.firstElementChild;
    if (first && first.classList.contains('page-head')) {
      const bodyWrap = h('div', { class: 'page-body' });
      while (first.nextSibling) bodyWrap.append(first.nextSibling);
      frag.append(bodyWrap);
    } else {
      const bodyWrap = h('div', { class: 'page-body', style: 'margin-top:24px' });
      while (frag.firstChild) bodyWrap.append(frag.firstChild);
      frag.append(bodyWrap);
    }
    clear(content).append(frag);
    prefetchCommonRoutes(S.user.role);
  } catch (e) {
    clearTimeout(skelTimer);
    if (mine !== navSeq) return;
    clear(content).append(h('div', { class: 'alert bad', role: 'alert' }, e.status === 403 ? 'You do not have permission to view this page.' : e.message));
  }
  if (path === '/notifications' || Date.now() - lastBellSync > 45_000) updateBell();
}

async function updateBell() {
  try { const r = await api.get('/api/auth/me', { fresh: true }); S.user = { ...S.user, ...r }; setBell(r.unread_notifications); } catch (_) { /* session expired handled on next call */ }
}

function markActive(path) {
  document.querySelectorAll('.topnav a[data-href]').forEach(a => a.classList.toggle('active', a.dataset.href === '#' + path));
  document.querySelectorAll('.topnav .dd').forEach(d => d.classList.toggle('active', !!d.querySelector('a.active')));
}

function navItem(item) {
  if (typeof item[1] === 'string') return h('a', { href: item[0], 'data-href': item[0], class: 'navlink' }, item[1]);
  const [label, kids] = item;
  const trigger = h('button', {
    type: 'button',
    class: 'navlink',
    'aria-haspopup': 'true',
    'aria-expanded': 'false',
    onclick: (e) => {
      e.stopPropagation();
      const wasOpen = dd.classList.contains('open');
      closeDropdowns();
      dd.classList.toggle('open', !wasOpen);
      trigger.setAttribute('aria-expanded', String(!wasOpen));
    },
  }, label, h('span', { class: 'caret', html: ICONS.chevron }));
  const dd = h('div', { class: 'dd' },
    trigger,
    h('div', { class: 'dd-menu' }, kids.map(([href, text]) => h('a', { href, 'data-href': href }, text))));
  return dd;
}

let docListenersBound = false;

function layout() {
  clear(root);
  const links = h('nav', { class: 'navlinks', 'aria-label': 'Main' }, navFor(S.user).map(navItem));
  bell = h('a', { href: '#/notifications', class: 'iconbtn bell-btn', title: 'Notifications', 'aria-label': 'Notifications', 'data-tooltip': 'Notifications', 'data-tooltip-pos': 'bottom' });
  setBell(S.user.unread_notifications);
  const initials = S.user.full_name.split(' ').map(w => w[0]).slice(0, 2).join('').toUpperCase();
  const profileBtn = h('button', {
    type: 'button',
    class: 'avatar',
    'aria-haspopup': 'true',
    'aria-expanded': 'false',
    'aria-label': 'Account menu',
    onclick: (e) => {
      e.stopPropagation();
      const wasOpen = profile.classList.contains('open');
      closeDropdowns();
      profile.classList.toggle('open', !wasOpen);
      profileBtn.setAttribute('aria-expanded', String(!wasOpen));
    },
  }, initials);
  const profile = h('div', { class: 'dd profile' },
    profileBtn,
    h('div', { class: 'dd-menu right' },
      h('div', { class: 'who' }, h('b', null, S.user.full_name), h('span', { class: 'small muted tnum' }, S.user.role === 'admin' ? `Administrator · ${S.user.scopes.join(', ')}` : `${S.user.role} · ${S.user.user_id}`)),
      h('a', { href: '#/profile', 'data-href': '#/profile' }, 'Profile & password'),
      h('a', { href: '#/notifications', 'data-href': '#/notifications' }, 'Notifications & activity'),
      h('button', { type: 'button', class: 'linkbtn signout-btn', onclick: async () => { await api.post('/api/auth/logout').catch(() => {}); api.clearCache(); S.user = null; sessionStorage.removeItem('gcortex_chat'); location.hash = ''; renderLogin(); } }, 'Sign out')));
  const openChatDrawer = async () => {
    if (location.hash === '#/assistant') return;
    if (!chatDrawer) await mountChat();
    if (chatDrawer) { chatDrawer.classList.toggle('open'); window.__chat && window.__chat.focus(); }
  };
  const bar = h('header', { class: 'topnav', id: 'topnav' },
    h('div', { class: 'topnav-inner' },
      h('a', { class: 'brand', href: '#', onclick: (e) => { e.preventDefault(); location.hash = home(); } },
        h('img', { src: '/static/img/logo.png', alt: 'G-Cortex', width: 34, height: 34 }),
        h('span', null, 'G-Cortex', h('small', null, 'GIKI Campus Portal'))),
      links,
      h('div', { class: 'topnav-right' },
        h('button', { type: 'button', class: 'btn sm assistant-btn', onclick: openChatDrawer, title: 'Ask G-Cortex' }, '✦', h('span', { class: 'lbl' }, ' Ask')),
        themeToggleButton('iconbtn theme-btn'),
        bell, profile,
        h('button', { type: 'button', class: 'menu-btn iconbtn', 'aria-label': 'Menu', 'aria-expanded': 'false', onclick: (e) => { const o = bar.classList.toggle('open'); e.currentTarget.setAttribute('aria-expanded', String(o)); } }, '☰'))));
  content = h('main', { class: 'content', id: 'main-content', tabindex: '-1' });
  const skip = h('a', { href: '#main-content', class: 'skip-link', onclick: (e) => { e.preventDefault(); content.focus(); } }, 'Skip to main content');
  root.append(skip, bar, content);
  if (!docListenersBound) {
    docListenersBound = true;
    document.addEventListener('click', closeDropdowns);
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeDropdowns(); });
  }
  chatDrawer = null;
  let mountingChat = null;
  const mountChat = () => {
    if (chatDrawer) return Promise.resolve(chatDrawer);
    if (!mountingChat) {
      mountingChat = import('./chat.js').then(({ createChat }) => {
        if (!S.user) return null;
        const chat = createChat({ role: S.user.role, onChange: () => { api.clearCache(); route(); } });
        chatDrawer = chat.el; window.__chat = chat; window.__chatDrawer = chatDrawer;
        root.append(chatDrawer);
        return chatDrawer;
      });
    }
    return mountingChat;
  };
  const fab = h('button', {
    type: 'button',
    class: 'chat-fab',
    title: 'Ask G-Cortex',
    'aria-label': 'Open assistant',
    onclick: openChatDrawer,
  },
    h('span', { class: 'chat-fab-label', 'aria-hidden': 'true' }, 'Ask AI Assistant'),
    h('span', { class: 'chat-fab-glyph', 'aria-hidden': 'true' }, '✦'));
  root.append(fab);
  // Warm chat drawer lazily in background after layout mounts so first click is instant without blocking sign-in
  setTimeout(() => { if (S.user && !chatDrawer) mountChat().catch(() => {}); }, 200);
}

function renderLogin() {
  clear(root);
  document.body.classList.remove('on-assistant');
  const err = h('div');
  const email = h('input', { id: 'login-email', type: 'email', name: 'email', required: true, autocomplete: 'username', spellcheck: 'false', placeholder: 'u2024405@giki.edu.pk' });
  const pwWrap = passwordInput({ id: 'login-password', name: 'password', required: true, autocomplete: 'current-password' });
  const pw = pwWrap.querySelector('input');
  const btn = h('button', { class: 'btn primary login-submit', type: 'submit' }, 'Sign in');
  const f = h('form', { onsubmit: async (e) => {
    e.preventDefault(); btn.disabled = true; clear(err);
    try { const u = await api.post('/api/auth/login', { email: email.value, password: pw.value }); S.user = u; boot(u); }
    catch (ex) { err.append(h('div', { class: 'alert bad', role: 'alert' }, ex.message)); btn.disabled = false; }
  } },
    h('h1', null, 'Sign in'),
    h('p', { class: 'login-subtitle' }, 'Use your GIKI email and portal password. Your role is determined by your account record.'),
    err,
    h('div', { class: 'field' }, h('label', { for: 'login-email' }, 'Email'), email),
    h('div', { class: 'field' }, h('label', { for: 'login-password' }, 'Password'), pwWrap),
    btn,
    h('p', { class: 'login-help' }, 'Forgot your password or no account yet? Contact the Directorate of Student Affairs / IT office to be provisioned.'));

  root.append(h('div', { class: 'login-wrap' },
    themeToggleButton('login-theme-toggle'),
    h('section', { class: 'login-hero', 'aria-label': 'G-Cortex overview' },
      h('div', { class: 'login-hero-inner' },
        h('div', { class: 'login-brand-row' },
          h('div', { class: 'login-logo-box' }, h('img', { src: '/static/img/logo.png', alt: 'G-Cortex logo', width: 52, height: 52 })),
          h('div', null,
            h('div', { style: 'font-family:var(--font-display);font-size:34px;font-weight:800;letter-spacing:-0.03em;color:#fff;line-height:1.1' }, 'G-Cortex'),
            h('div', { class: 'login-brand-tag' }, 'GIKI Campus Portal'))),
        h('p', { class: 'login-desc' }, 'The campus operating system for GIKI — academics, dining and campus resources in one place, with an assistant that can do the work for you.'),
        h('ul', { class: 'login-features' },
          h('li', null, h('span', { class: 'login-feat-icon f-courses', html: ICONS.courses }), h('span', null, 'Register for courses with live prerequisite and timetable checks')),
          h('li', null, h('span', { class: 'login-feat-icon f-mess', html: ICONS.mess }), h('span', null, 'Monthly mess bills, your security deposit and a dynamic dining QR')),
          h('li', null, h('span', { class: 'login-feat-icon f-sports', html: ICONS.sports }), h('span', null, 'Sports bookings, venue requisitions and lab equipment custody'))))),
    h('section', { class: 'login-card', 'aria-label': 'Sign in form' },
      h('div', { class: 'login-form-shell' }, f))));
}

function boot(u) {
  api.clearCache();
  S.user = u;
  lastBellSync = Date.now();
  if (u.must_change_password) return renderForcePasswordChange();
  layout();
  if (!location.hash || !routes[location.hash.replace(/^#/, '').split('?')[0]]) location.hash = home(); else route();
}

// Dedicated, full-page screen shown while the account still uses its temporary password (the server also refuses every other API call).
function renderForcePasswordChange() {
  clear(root); document.body.classList.remove('on-assistant');
  const f = form([
    h('div', { class: 'field', style: 'grid-column:1/-1' }, h('label', null, 'Current (temporary) password'), passwordInput({ name: 'current_password', autocomplete: 'current-password' })),
    h('div', { class: 'field', style: 'grid-column:1/-1' }, h('label', null, 'New password'), passwordInput({ name: 'new_password', autocomplete: 'new-password' }), h('div', { class: 'hint' }, 'At least 8 characters, with letters and digits. It must differ from the temporary password.')),
    h('div', { class: 'field', style: 'grid-column:1/-1' }, h('label', null, 'Confirm new password'), passwordInput({ name: 'confirm_password', autocomplete: 'new-password' }))],
    async (d) => {
      await api.post('/api/auth/change-password', d);               // the server revokes old sessions and sets a fresh cookie
      const me = await api.get('/api/auth/me');                      // proves the renewed session works
      toast('Your password has been changed. Welcome to G-Cortex!', 'ok', 6000);
      location.hash = ''; boot(me);
    }, 'Set new password');
  f.querySelector('.form-grid').style.gridTemplateColumns = '1fr';
  root.append(h('div', { class: 'force-wrap' }, h('div', { class: 'force-card', id: 'force-password' },
    h('div', { class: 'row', style: 'margin-bottom:14px' },
      h('img', { src: '/static/img/logo.png', alt: 'G-Cortex', width: 42, height: 42, style: 'border-radius:11px;border:1px solid var(--line)' }),
      h('span', { style: 'font-family:var(--font-display);font-weight:700;font-size:16px' }, 'G-Cortex')),
    h('h1', { style: 'margin:0 0 8px;font-size:22px' }, `Welcome to G-Cortex, ${S.user.full_name.split(' ')[0]}`),
    h('p', { class: 'muted', style: 'margin-bottom:14px' }, 'You signed in with a temporary password issued by the university. To keep your account and personal records safe, please choose a private password before you continue.'),
    h('div', { class: 'alert warn' }, 'You cannot use the portal until you set a new password.'), f,
    h('p', { style: 'margin-top:16px' }, h('button', { class: 'linkbtn', type: 'button', onclick: async () => { await api.post('/api/auth/logout').catch(() => {}); S.user = null; location.hash = ''; renderLogin(); } }, 'Sign out')))));
}

window.addEventListener('hashchange', () => { if (S.user) route(); });
(async () => { try { boot(await api.get('/api/auth/me')); } catch (_) { renderLogin(); } })();
export const currentUser = () => S.user;
