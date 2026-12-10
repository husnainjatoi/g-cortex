// Admin -> Users: reset selected student accounts, read the one-time credentials, then sign in with one of them (forced change).
// Usage: PUPPETEER=... CHROME=... node admin_reset_check.mjs <baseUrl> <adminEmail> <adminPassword> <desktop|mobile> <studentId> <studentEmail> <otherId> [screenshotDir]
const { default: puppeteer } = await import(process.env.PUPPETEER);
const [base, email, password, mode, sid, semail, other, shots] = process.argv.slice(2);
const out = { errors: [], checks: {} };
const b = await puppeteer.launch({ executablePath: process.env.CHROME, headless: 'new', args: ['--no-sandbox'] });
const vp = mode === 'mobile' ? { width: 390, height: 820, isMobile: true } : { width: 1366, height: 860 };
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const check = (name, ok, detail) => { out.checks[name] = ok ? true : (detail ?? false); };
const watch = (p) => { p.on('pageerror', e => out.errors.push('PAGEERR ' + e.message)); p.on('console', m => { if (m.type() === 'error' && !/40[0-9]|422|429/.test(m.text())) out.errors.push('CONSOLE ' + m.text()); }); };

const p = await b.newPage(); await p.setViewport(vp); watch(p);
await p.goto(base + '/', { waitUntil: 'networkidle0' });
await p.type('input[name=email]', email); await p.type('input[name=password]', password); await p.click('button[type=submit]');
await p.waitForSelector('.topnav', { timeout: 15000 }); await sleep(800);
await p.evaluate(() => { location.hash = '#/admin/users'; });
await p.waitForFunction((s) => document.querySelector(`input.pick[data-user="${s}"]`), { timeout: 15000 }, sid);
check('admins_not_selectable', await p.evaluate(() => [...document.querySelectorAll('.content tbody tr')].filter(tr => /\badmin\b/.test(tr.innerText)).every(tr => !tr.querySelector('input.pick'))));
await p.click(`input.pick[data-user="${sid}"]`); await p.click(`input.pick[data-user="${other}"]`);
const label = await p.evaluate(() => [...document.querySelectorAll('.content button')].find(x => /^Reset passwords/.test(x.textContent)).textContent);
check('bulk_button_counts', label === 'Reset passwords (2)', label);
await p.evaluate(() => [...document.querySelectorAll('.content button')].find(x => /^Reset passwords/.test(x.textContent)).click());
await p.waitForSelector('.modal', { timeout: 5000 });
await p.evaluate(() => [...document.querySelectorAll('.modal button')].find(x => x.textContent === 'Reset').click());
await p.waitForSelector('#one-time-credentials', { timeout: 10000 }); await sleep(300);
const dlg = await p.evaluate(() => ({ text: document.querySelector('#one-time-credentials').innerText, pws: [...document.querySelectorAll('#one-time-credentials code.temp-pw')].map(c => c.textContent),
  rows: [...document.querySelectorAll('#one-time-credentials tbody tr')].map(tr => tr.innerText) }));
check('one_time_dialog', /Shown only once/.test(dlg.text) && dlg.pws.length === 2 && dlg.pws.every(x => /^[A-Za-z2-9]{12}$/.test(x)) && dlg.pws[0] !== dlg.pws[1], dlg);
if (shots) await p.screenshot({ path: `${shots}/admin_reset_${mode}.png` });
const mine = dlg.rows.findIndex(r => r.includes(sid));
const temp = dlg.pws[mine];
await p.evaluate(() => [...document.querySelectorAll('.modal button')].find(x => x.textContent === 'Done').click()); await sleep(300);
check('not_retrievable_after_close', !(await p.evaluate((t) => document.body.innerText.includes(t), temp)));

// the student signs in with the temporary password and must choose a new one
const ctx = await b.createBrowserContext(); const s = await ctx.newPage(); await s.setViewport(vp); watch(s);
await s.goto(base + '/', { waitUntil: 'networkidle0' });
await s.type('input[name=email]', semail); await s.type('input[name=password]', temp); await s.click('button[type=submit]');
await s.waitForSelector('#force-password', { timeout: 10000 });
check('forced_change_after_reset', !(await s.$('.topnav')));
out.overflow = await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2);
console.log(JSON.stringify(out));
await b.close();
