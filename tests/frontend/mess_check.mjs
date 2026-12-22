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
  // Python seeded meal prices (B 100, L 250, D 200) and monthly expenditure PKR 90,000;
  // 2024405: 2 lunch + 1 dinner = 3 valid INs (Est. PKR 700), 2024668: 1 breakfast = 1 IN (Est. PKR 100), 2024662: 0 INs.
  await stu.evaluate(() => { location.hash = '#/mess'; });
  await stu.waitForSelector('#bill-amount', { timeout: 15000 }); await sleep(400);
  const s = await stu.evaluate(() => ({
    basis: document.querySelector('#bill-basis').innerText,
    amount: document.querySelector('#bill-amount').innerText,
    actual: document.querySelector('#actual-bill-amount').innerText,
    card: document.querySelector('#bill-card').innerText,
    status: document.querySelector('#bill-card').dataset.status,
    att: document.querySelector('#bill-attendance').innerText,
    page: document.querySelector('.content').innerText,
  }));
  check('student_estimated_amount', s.amount.replace(/\s/g, '').includes('700') && s.status === 'estimated', s);
  check('student_actual_hidden_before_finalization', /Pending finalization/i.test(s.actual), s.actual);
  check('student_month', /Billing summary · \d{4}-\d{2}/i.test(s.page), s.page.slice(0, 500));
  check('student_attendance', /Total meal INs\s*3/i.test(s.att) && /0 breakfast · 2 lunch · 1 dinner/.test(s.att), s.att);
  check('student_basis_meal_prices', /3 valid meal IN\(s\) at configured meal prices/i.test(s.basis), s.basis);
  check('student_clean', !TECH.test(s.page), s.page.slice(0, 400));
  check('overflow_student', !(await overflow(stu)));
  await shot(stu, 'bill_student');

  // Regular active student must NOT see Final Mess Clearance in Security deposit tab, and backend returns 403
  await tab(stu, 'Security deposit'); await sleep(400);
  const depText = await text(stu);
  check('no_final_clearance_in_student_ui', !/Final mess clearance|Request final clearance/i.test(depText), depText.slice(0, 500));
  const clrStatus = await stu.evaluate(() => fetch('/api/mess/me/clearance', { method: 'POST' }).then(r => r.status));
  check('clearance_endpoint_forbidden_for_regular_student', clrStatus === 403, clrStatus);

  const other = await open(process.argv[9] || 'u2024662@giki.edu.pk');
  await other.evaluate(() => { location.hash = '#/mess'; });
  await other.waitForSelector('#bill-amount', { timeout: 15000 }); await sleep(300);
  const o = await other.evaluate(() => ({ amount: document.querySelector('#bill-amount').innerText, status: document.querySelector('#bill-card').dataset.status, card: document.querySelector('#bill-card').innerText }));
  check('non_participant_no_charge', o.amount === 'No charge' && o.status === 'not_participating', o);

  const adm = await open(adminEmail);
  await adm.evaluate(() => { location.hash = '#/admin/mess'; });
  await adm.waitForFunction(() => [...document.querySelectorAll('.tabs button')].some(t => t.textContent === 'Meal prices'), { timeout: 15000 });
  await tab(adm, 'Meal prices'); await sleep(400);
  const rateVals = await adm.evaluate(() => ({
    b: document.querySelector('input[name=breakfast]')?.value,
    l: document.querySelector('input[name=lunch]')?.value,
    d: document.querySelector('input[name=dinner]')?.value,
  }));
  check('admin_meal_prices_loaded_from_db', rateVals.b === '100' && rateVals.l === '250' && rateVals.d === '200', rateVals);

  await tab(adm, 'Student estimates');
  await adm.waitForSelector('#estimate-summary', { timeout: 15000 }); await sleep(400);
  const rowText = () => adm.evaluate(() => [...document.querySelectorAll('.content tbody tr')].map(tr => tr.innerText.replace(/\s+/g, ' ')));
  const sum = await adm.evaluate(() => document.querySelector('#estimate-summary').innerText);
  check('admin_summary', /90,000/.test(sum) && /B:.*100/.test(sum) && /L:.*250/.test(sum) && /D:.*200/.test(sum), sum);
  let rows = await rowText();
  const r405 = rows.find(t => t.includes('2024405')) || ''; const r662 = rows.find(t => t.includes('2024662')) || '';
  check('admin_row_participant', /3 \(B 0 · L 2 · D 1\)/.test(r405) && /700/.test(r405) && /estimated/.test(r405), r405);
  check('admin_row_non_participant', /no charge/.test(r662) && /no valid INs/.test(r662), r662);
  check('student_admin_agree', r405.replace(/\s/g, '').includes('700'), [r405, s.amount]);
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

  // Finalize month from Food expenditure tab -> student sees Actual bill (67,500) & Cost per IN (22,500) separately from Estimate (700)
  await tab(adm, 'Food expenditure'); await sleep(400);
  await adm.evaluate(() => {
    const btn = [...document.querySelectorAll('.content tbody button')].find(b => b.innerText.trim() === 'Finalize month');
    if (btn) btn.click();
  });
  await sleep(500);
  await adm.evaluate(() => {
    const btn = [...document.querySelectorAll('.modal footer button')].find(b => /Finalize month/i.test(b.innerText));
    if (btn) btn.click();
  });
  await sleep(1200);
  await tab(stu, 'My bill'); await sleep(600);
  const fin = await stu.evaluate(() => ({
    est: document.querySelector('#bill-amount')?.innerText || '',
    act: document.querySelector('#actual-bill-amount')?.innerText || '',
    cpi: document.querySelector('#cost-per-in-card')?.innerText || '',
    banner: document.querySelector('#billing-status-banner')?.innerText || '',
  }));
  check('finalized_actual_bill_visible', fin.act.replace(/\s/g, '').includes('67,500') && fin.est.replace(/\s/g, '').includes('700') && /22,500/.test(fin.cpi), fin);
  out.overflow = false;
}

console.log(JSON.stringify(out));
await b.close();
