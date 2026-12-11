// Mess (Round 4) against the real backend: Dining QR lifecycle (student + turnstile scan by the Mess Office) and estimated bills.
// Usage: PUPPETEER=... CHROME=... node mess_check.mjs <baseUrl> <studentEmail> <adminEmail> <password> <desktop|mobile> <qr|bill> [screenshotDir]
const { default: puppeteer } = await import(process.env.PUPPETEER);
const [base, email, adminEmail, password, mode, scenario, shots] = process.argv.slice(2);
const out = { errors: [], checks: {} };
const b = await puppeteer.launch({ executablePath: process.env.CHROME, headless: 'new', args: ['--no-sandbox'] });
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const check = (name, ok, detail) => { out.checks[name] = ok ? true : (detail ?? false); };
const TECH = /\[object|Traceback|undefined|NaN|\{"|"detail"/;

async function open(user) {
  const ctx = await b.createBrowserContext();
  const p = await ctx.newPage();
  await p.setViewport(mode === 'mobile' ? { width: 390, height: 840, isMobile: true } : { width: 1366, height: 900 });
  p.on('pageerror', e => out.errors.push('PAGEERR ' + e.message));
  p.on('console', m => { if (m.type() === 'error' && !/40[0-9]|422|429/.test(m.text())) out.errors.push('CONSOLE ' + m.text()); });
  await p.goto(base + '/', { waitUntil: 'networkidle0' });
  await p.type('input[name=email]', user); await p.type('input[name=password]', password); await p.click('button[type=submit]');
  await p.waitForSelector('.topnav', { timeout: 15000 }); await sleep(600);
  return p;
}
const tab = (p, label) => p.evaluate((l) => [...document.querySelectorAll('.tabs button')].find(t => t.textContent === l).click(), label);
const overflow = (p) => p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2);
const text = (p) => p.evaluate(() => document.querySelector('.content').innerText);

const stu = await open(email);
const shot = async (p, n) => { if (shots) await p.screenshot({ path: `${shots}/mess_${mode}_${n}.png`, fullPage: true }); };

if (scenario === 'qr') {
  const meal = 'dinner';
  await stu.evaluate(() => { location.hash = '#/mess'; });
  await stu.waitForFunction(() => [...document.querySelectorAll('.tabs button')].some(t => t.textContent === 'Dining QR'), { timeout: 15000 });
  await tab(stu, 'Dining QR');
  await stu.waitForSelector('#qr-regenerate', { timeout: 10000 });
  await stu.evaluate((m) => { const s = document.querySelector('.content .card select'); s.value = m; s.dispatchEvent(new Event('change', { bubbles: true })); }, meal);
  await stu.waitForFunction(() => document.querySelector('#qr-state')?.dataset.state === 'issued' && /DINNER/.test(document.querySelector('.qr-box')?.innerText || ''), { timeout: 10000 });
  const first = await stu.evaluate(() => ({ svg: document.querySelector('.qr-box svg')?.outerHTML.length || 0, box: document.querySelector('.qr-box').innerText }));
  check('qr_shown', first.svg > 500 && /single-use code/.test(first.box) && /Refreshes in \d+s/.test(first.box), first.box);
  check('state_unscanned', /not scanned/.test(first.box) && /regenerate this code until it is scanned/.test(first.box), first.box);
  check('qr_clean', !TECH.test(first.box), first.box);
  await shot(stu, 'qr_issued');
  const before = await stu.evaluate((m) => fetch('/api/mess/qr?meal=' + m).then(r => r.json()), meal);
  await stu.click('#qr-regenerate');
  await stu.waitForFunction(() => /previous code no longer works/.test(document.body.innerText), { timeout: 10000 }).catch(() => {});
  check('regenerate_toast', /previous code no longer works/.test(await stu.evaluate(() => document.body.innerText)));
  const after = await stu.evaluate((m) => fetch('/api/mess/qr?meal=' + m).then(r => r.json()), meal);
  check('regenerate_new_token', before.payload.split(':')[3] !== after.payload.split(':')[3], [before.payload, after.payload]);

  // Mess Office scans: the replaced QR is refused, the current one is accepted.
  const adm = await open(adminEmail);
  const scan = (payload) => adm.evaluate((pl, m) => fetch('/api/mess/verify-entry', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ payload: pl, meal: m }) })
    .then(async r => ({ status: r.status, body: await r.json() })), payload, meal);
  const old = await scan(before.payload);
  check('old_token_refused', old.status === 409 && /replaced/.test(old.body.detail), old);
  const ok = await scan(after.payload);
  check('scan_accepted', ok.status === 200 && ok.body.status === 'access_granted', ok);
  const replay = await scan(after.payload);
  check('replay_refused', replay.status === 409, replay);

  // The student's page notices the scan at its next refresh and blocks a new code.
  await stu.waitForFunction(() => document.querySelector('#qr-state')?.dataset.state === 'redeemed', { timeout: 35000 }).catch(() => {});
  const done = await stu.evaluate(() => ({ state: document.querySelector('#qr-state')?.dataset.state, text: document.querySelector('#qr-state')?.innerText || '', disabled: document.querySelector('#qr-regenerate').disabled, qr: !!document.querySelector('.qr-box') }));
  check('state_redeemed', done.state === 'redeemed' && /Dinner already scanned at \d\d:\d\d/.test(done.text) && /cannot be generated/.test(done.text) && done.disabled && !done.qr, done);
  const blocked = await stu.evaluate((m) => fetch('/api/mess/qr/regenerate', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ meal: m }) }).then(r => r.status), meal);
  check('regenerate_blocked_server', blocked === 409, blocked);
  await shot(stu, 'qr_redeemed');
  // A different meal still has its own QR.
  await stu.evaluate(() => { const s = document.querySelector('.content .card select'); s.value = 'lunch'; s.dispatchEvent(new Event('change', { bubbles: true })); });
  await stu.waitForFunction(() => document.querySelector('#qr-state')?.dataset.state === 'issued', { timeout: 10000 }).catch(() => {});
  check('other_meal_available', (await stu.evaluate(() => document.querySelector('#qr-state')?.dataset.state)) === 'issued' && !(await stu.evaluate(() => document.querySelector('#qr-regenerate').disabled)));
  check('overflow_student', !(await overflow(stu)));

  // Attendance shows the turnstile entry.
  await adm.evaluate(() => { location.hash = '#/admin/mess'; });
  await adm.waitForFunction(() => [...document.querySelectorAll('.tabs button')].some(t => t.textContent === 'Attendance'), { timeout: 15000 });
  await tab(adm, 'Attendance'); await sleep(1200);
  const att = await text(adm);
  check('attendance_lists_entry', /dinner: 1/.test(att) && /turnstile/.test(att), att.slice(0, 600));
  check('overflow_admin', !(await overflow(adm)));
  out.overflow = false;
}

if (scenario === 'bill') {
  // Python seeded this month: expenditure PKR 90,000; 2024405: 3 meals on 2 days, 2024668: 1 day, 2024662: none -> 3 student-days, PKR 30,000 per day.
  await stu.evaluate(() => { location.hash = '#/mess'; });
  await stu.waitForSelector('#bill-amount', { timeout: 15000 }); await sleep(400);
  const s = await stu.evaluate(() => ({ basis: document.querySelector('#bill-basis').innerText, amount: document.querySelector('#bill-amount').innerText, card: document.querySelector('#bill-card').innerText, status: document.querySelector('#bill-card').dataset.status, att: document.querySelector('#bill-attendance').innerText, page: document.querySelector('.content').innerText }));
  check('student_amount', s.amount.replace(/\s/g, '').includes('60,000') && s.status === 'estimated', s);
  check('student_month', /Your estimated bill · \d{4}-\d{2}/i.test(s.card), s.card);
  check('student_attendance', /Your days in\s*2/i.test(s.att) && /0 breakfast · 2 lunch · 1 dinner/.test(s.att), s.att);
  check('student_formula', /2 day\(s\) × PKR\s*30,000\/day/.test(s.basis) && !/How this is calculated/.test(s.page), [s.basis, s.page.slice(0, 600)]);
  check('student_clean', !TECH.test(s.page), s.page.slice(0, 400));
  check('overflow_student', !(await overflow(stu)));
  await shot(stu, 'bill_student');

  const other = await open(process.argv[9] || 'u2024662@giki.edu.pk');
  await other.evaluate(() => { location.hash = '#/mess'; });
  await other.waitForSelector('#bill-amount', { timeout: 15000 }); await sleep(300);
  const o = await other.evaluate(() => ({ amount: document.querySelector('#bill-amount').innerText, status: document.querySelector('#bill-card').dataset.status, card: document.querySelector('#bill-card').innerText }));
  check('non_participant_no_charge', o.amount === 'No charge' && o.status === 'not_participating' && /no verified meals this month/.test(o.card), o);

  const adm = await open(adminEmail);
  await adm.evaluate(() => { location.hash = '#/admin/mess'; });
  await adm.waitForFunction(() => [...document.querySelectorAll('.tabs button')].some(t => t.textContent === 'Student estimates'), { timeout: 15000 });
  await tab(adm, 'Student estimates');
  await adm.waitForSelector('#estimate-summary', { timeout: 15000 }); await sleep(400);
  const rowText = () => adm.evaluate(() => [...document.querySelectorAll('.content tbody tr')].map(tr => tr.innerText.replace(/\s+/g, ' ')));
  const sum = await adm.evaluate(() => document.querySelector('#estimate-summary').innerText);
  check('admin_summary', /90,000 ÷ 3 student-days = PKR\s*30,000 per day in/.test(sum), sum);
  let rows = await rowText();
  const r405 = rows.find(t => t.includes('2024405')) || ''; const r662 = rows.find(t => t.includes('2024662')) || '';
  check('admin_row_participant', /3 \(B 0 · L 2 · D 1\)/.test(r405) && /60,000/.test(r405) && /estimated/.test(r405), r405);
  check('admin_row_non_participant', /no charge/.test(r662) && /no verified meals/.test(r662), r662);
  check('student_admin_agree', r405.replace(/\s/g, '').includes(s.amount.replace(/\s/g, '')), [r405, s.amount]);
  await adm.evaluate(() => { const x = document.querySelector('select[aria-label="Filter by status"]'); x.value = 'estimated'; x.dispatchEvent(new Event('change', { bubbles: true })); }); await sleep(200);
  rows = await rowText();
  check('admin_filter', rows.length === 2 && rows.every(t => /estimated/.test(t)), rows);
  await adm.evaluate(() => { const x = document.querySelector('select[aria-label="Sort students"]'); x.value = 'days'; x.dispatchEvent(new Event('change', { bubbles: true })); }); await sleep(200);
  rows = await rowText();
  check('admin_sort_meals', /2024405/.test(rows[0] || ''), rows);
  await adm.evaluate(() => { const x = document.querySelector('select[aria-label="Filter by status"]'); x.value = ''; x.dispatchEvent(new Event('change', { bubbles: true })); });
  await adm.evaluate(() => { const i = document.querySelector('input[aria-label="Search students"]'); i.value = '2024668'; i.dispatchEvent(new Event('input', { bubbles: true })); }); await sleep(200);
  rows = await rowText();
  check('admin_search', rows.length === 1 && /2024668/.test(rows[0]), rows);
  check('admin_clean', !TECH.test(await text(adm)));
  check('overflow_admin', !(await overflow(adm)));
  await adm.evaluate(() => { const i = document.querySelector('input[aria-label="Search students"]'); i.value = ''; i.dispatchEvent(new Event('input', { bubbles: true })); }); await sleep(200);
  await shot(adm, 'bill_admin');
  // A month without expenditure: unavailable, never an invented number.
  await adm.evaluate(() => { const m = document.querySelector('input[name=estimate_month]'); m.value = '2020-01'; m.dispatchEvent(new Event('change', { bubbles: true })); });
  await adm.waitForFunction(() => /January 2020: estimates are not available yet/.test(document.querySelector('#estimate-summary')?.innerText || ''), { timeout: 10000 }).catch(() => {});
  check('admin_unavailable_month', /January 2020: estimates are not available yet/.test(await adm.evaluate(() => document.querySelector('#estimate-summary').innerText)));
  out.overflow = false;
}

console.log(JSON.stringify(out));
await b.close();
