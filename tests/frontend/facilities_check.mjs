// Requisitions -> Find a venue and Facilities -> Lab Equipment (Round 3), against the real backend.
// Usage: PUPPETEER=... CHROME=... node facilities_check.mjs <baseUrl> <email> <password> <desktop|mobile> [screenshotDir]
const { default: puppeteer } = await import(process.env.PUPPETEER);
const [base, email, password, mode, shots] = process.argv.slice(2);
const out = { errors: [], checks: {} };
const b = await puppeteer.launch({ executablePath: process.env.CHROME, headless: 'new', args: ['--no-sandbox'] });
const p = await b.newPage();
await p.setViewport(mode === 'mobile' ? { width: 390, height: 840, isMobile: true } : { width: 1366, height: 900 });
p.on('pageerror', e => out.errors.push('PAGEERR ' + e.message));
p.on('console', m => { if (m.type() === 'error' && !/40[0-9]|422|429/.test(m.text())) out.errors.push('CONSOLE ' + m.text()); });
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const check = (name, ok, detail) => { out.checks[name] = ok ? true : (detail ?? false); };
const TECH = /\[object|Traceback|undefined|NaN|\{"|"detail"/;
const setVal = (sel, v) => p.evaluate((s, val) => { const e = document.querySelector(s); e.value = val; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); }, sel, v);
const shot = async (n) => { if (shots) await p.screenshot({ path: `${shots}/facilities_${mode}_${n}.png`, fullPage: true }); };

await p.goto(base + '/', { waitUntil: 'networkidle0' });
await p.type('input[name=email]', email); await p.type('input[name=password]', password); await p.click('button[type=submit]');
await p.waitForSelector('.topnav', { timeout: 15000 });
await p.waitForFunction(() => /Welcome/.test(document.querySelector('.content')?.innerText || ''), { timeout: 15000 }); await sleep(400);

// ── Find a venue
await p.evaluate(() => { location.hash = '#/requisitions?tab=venues'; });
await p.waitForSelector('input[name=description]', { timeout: 15000 }); await sleep(500);
await setVal('input[name=description]', 'guest lecture on robotics'); await setVal('input[name=attendees]', '90'); await setVal('input[name=facilities]', 'projector');
await p.click('input[name=step_free]');
await p.evaluate(() => [...document.querySelectorAll('.content button')].find(x => x.textContent === 'Recommend').click());
await p.waitForFunction(() => document.querySelectorAll('.content .alert.ok + .grid .venue-card').length > 0, { timeout: 15000 }); await sleep(300);
const rec = await p.evaluate(() => { const cards = [...document.querySelectorAll('.content .alert.ok + .grid .venue-card')];
  return { n: cards.length, guide: document.querySelector('.content .alert.ok').innerText, first: cards[0].innerText, vid: cards[0].querySelector('button[data-venue]').dataset.venue }; });
check('recommendations_shown', rec.n >= 3 && /Best match/.test(rec.guide), rec);
check('card_details', /\d+% match/.test(rec.first) && /\d+ seats/.test(rec.first) && /step-free access/.test(rec.first) && /suited to seminar events|also used for/.test(rec.first), rec.first);
check('card_clean', !TECH.test(rec.first), rec.first);
await shot('venues');
await p.evaluate((v) => document.querySelector(`.venue-card button[data-venue="${v}"]`).click(), rec.vid);
await p.waitForFunction((v) => document.querySelector('select[name=venue_id]')?.value === v, { timeout: 10000 }, rec.vid).catch(() => {});
check('reserve_prefills', (await p.evaluate(() => document.querySelector('select[name=venue_id]')?.value)) === rec.vid);
check('reserve_keeps_attendees', (await p.evaluate(() => document.querySelector('input[name=expected_attendees]')?.value)) === '90');

// ── Equipment inventory
await p.evaluate(() => { location.hash = '#/equipment'; });
await p.waitForFunction(() => [...document.querySelectorAll('.tabs button')].some(t => t.textContent === 'Inventory'), { timeout: 15000 });
await p.evaluate(() => [...document.querySelectorAll('.tabs button')].find(t => t.textContent === 'Inventory').click());
await p.waitForSelector('input[aria-label="Search equipment"]', { timeout: 15000 }); await sleep(500);
const count = await p.evaluate(() => document.querySelector('.content .small.muted')?.innerText || '');
check('inventory_summary', /\d+ items? shown · \d+ of \d+ available across \d+ labs/.test(count), count);
await p.evaluate(() => { const s = [...document.querySelectorAll('.content select')].find(x => [...x.options].some(o => o.value === 'Oscilloscopes')); s.value = 'Oscilloscopes'; s.dispatchEvent(new Event('change', { bubbles: true })); });
await sleep(900);
const osc = await p.evaluate(() => [...document.querySelectorAll('.content tbody tr')].map(tr => tr.innerText));
check('category_filter', osc.length > 0 && osc.every(t => /Oscilloscopes/.test(t)), osc.slice(0, 3));
await p.evaluate(() => { const s = [...document.querySelectorAll('.content select')].find(x => [...x.options].some(o => o.value === 'Oscilloscopes')); s.value = ''; s.dispatchEvent(new Event('change', { bubbles: true })); });
await setVal('input[aria-label="Search equipment"]', 'fpga'); await sleep(1000);
const fp = await p.evaluate(() => [...document.querySelectorAll('.content tbody tr')].map(tr => tr.innerText));
check('search', fp.length > 0 && fp.every(t => /FPGA/i.test(t)), fp.slice(0, 3));
await shot('inventory');
const barcode = await p.evaluate(() => document.querySelector('.content tbody tr code').textContent);
await p.evaluate(() => [...document.querySelectorAll('.content tbody tr button')].find(x => x.textContent === 'Borrow').click());
await p.waitForSelector('.modal input', { timeout: 5000 });
await p.evaluate(() => { const i = document.querySelector('.modal input'); i.value = 'Digital design project'; });
await p.evaluate(() => [...document.querySelectorAll('.modal button')].find(x => x.textContent === 'Borrow').click());
await p.waitForFunction(() => /due back/.test(document.body.innerText), { timeout: 10000 }).catch(() => {});
check('borrowed', /due back/.test(await p.evaluate(() => document.body.innerText)));
await sleep(1200);
await p.evaluate(() => [...document.querySelectorAll('.tabs button')].find(t => t.textContent === 'My equipment').click()); await sleep(900);
const mine = await p.evaluate(() => document.querySelector('.content').innerText);
check('in_my_equipment', mine.includes(barcode), mine.slice(0, 300));
await p.evaluate(() => [...document.querySelectorAll('.content tbody tr button')].find(x => x.textContent === 'Return').click());
await p.waitForSelector('.modal', { timeout: 5000 });
await p.evaluate(() => [...document.querySelectorAll('.modal button')].find(x => x.textContent === 'Return item').click());
await p.waitForFunction(() => /returned/.test(document.body.innerText), { timeout: 10000 }).catch(() => {});
check('returned', /returned/.test(await p.evaluate(() => document.body.innerText)));
out.barcode = barcode;
out.overflow = await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2);
console.log(JSON.stringify(out));
await b.close();
