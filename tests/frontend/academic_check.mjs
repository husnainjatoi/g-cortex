// Headless check of Courses -> Course details, Timetable and Academic record (Round 2).
// Usage: PUPPETEER=... CHROME=... node academic_check.mjs <baseUrl> <email> <password> <desktop|mobile> [screenshotDir]
const { default: puppeteer } = await import(process.env.PUPPETEER);
const [base, email, password, mode, shots] = process.argv.slice(2);
const out = { errors: [], checks: {} };
const b = await puppeteer.launch({ executablePath: process.env.CHROME, headless: 'new', args: ['--no-sandbox'] });
const p = await b.newPage();
await p.setViewport(mode === 'mobile' ? { width: 390, height: 820, isMobile: true } : { width: 1366, height: 860 });
p.on('pageerror', e => out.errors.push('PAGEERR ' + e.message));
p.on('console', m => { if (m.type() === 'error' && !/40[0-9]|422|429/.test(m.text())) out.errors.push('CONSOLE ' + m.text()); });
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const check = (name, ok, detail) => { out.checks[name] = ok ? true : (detail ?? false); };
const TECH = /\[object|Traceback|undefined|NaN|\{"|"detail"/;
const shot = async (name) => { if (shots) await p.screenshot({ path: `${shots}/academic_${mode}_${name}.png`, fullPage: true }); };
const tab = async (label, ready) => {
  await p.evaluate((l) => [...document.querySelectorAll('.tabs button')].find(t => t.textContent === l).click(), label);
  await p.waitForFunction(ready, { timeout: 15000 }); await sleep(300);
};

await p.goto(base + '/', { waitUntil: 'networkidle0' });
await p.type('input[name=email]', email); await p.type('input[name=password]', password); await p.click('button[type=submit]');
await p.waitForSelector('.topnav', { timeout: 15000 });
await p.waitForFunction(() => /Welcome/.test(document.querySelector('.content')?.innerText || ''), { timeout: 15000 }); await sleep(400);
await p.evaluate(() => { location.hash = '#/courses'; });
await p.waitForFunction(() => document.querySelectorAll('.content table tbody tr').length > 0, { timeout: 15000 });

// Course details of a generated offering the student has repeated
await p.evaluate(() => [...document.querySelectorAll('.content table tbody tr')].find(tr => /ZZ201\b/.test(tr.innerText) && !/ZZ201L/.test(tr.cells[0].innerText))
  .querySelector('button').click());
await p.waitForSelector('.modal .course-details', { timeout: 10000 }); await sleep(300);
const d = await p.evaluate(() => document.querySelector('.modal').innerText);
check('details_sections', /This term · Fall 2026/.test(d) && /Prerequisites/.test(d) && /In degree plans/.test(d) && /Your record/.test(d), d);
check('details_schedule_and_room', /Lecture\s+(Mon|Tue|Wed|Thu|Fri)[^\n]*\d\d:\d\d–\d\d:\d\d · FCSE LH-\d/.test(d), d);
check('details_complete', /Instructor\s+(Dr\.|Mr\.|Ms\.) [A-Z][a-z]+ [A-Z]/.test(d) && /Lab\s+ZZ201L · (Mon|Tue|Wed|Thu|Fri)/.test(d) && !/provisional|To be announced/.test(d), d);
check('details_description', /Data Structures covers arrays, linked lists/.test(d) && /3-credit-hour/.test(d), d);
check('details_repeat_shown', /not counted \(repeated\)/.test(d), d);
check('details_programme', /BS Zeta Engineering — semester 3/.test(d), d);
check('details_clean', !TECH.test(d) && !/retrieved/i.test(d), d);
await shot('details');
await p.evaluate(() => document.querySelector('.modal .x').click()); await sleep(300);

// Timetable: registered block, no clash, rooms visible
await tab('Timetable', () => document.querySelector('.tt') || document.querySelector('.content .card.empty'));
const tt = await p.evaluate(() => ({ text: document.querySelector('.content').innerText, events: document.querySelectorAll('.tt .ev').length, clash: document.querySelectorAll('.tt .ev.clash').length }));
check('timetable_no_clash', /No clashes/.test(tt.text) && tt.clash === 0 && tt.events >= 6, tt);
check('timetable_rooms', /FCSE LH-\d/.test(tt.text) && /Laboratory|Lab/.test(tt.text), tt.text.slice(0, 300));
await shot('timetable');

// Academic record by term
await tab('Academic record', () => /CGPA/.test(document.querySelector('.content').innerText));
const rec = await p.evaluate(() => document.querySelector('.content').innerText);
check('record_cgpa_card', /CGPA\s+\d\.\d\d/.test(rec), rec.slice(0, 200));
check('record_terms', /Fall 2025/.test(rec) && /Spring 2026/.test(rec) && /Semester GPA \d\.\d\d/.test(rec) && /\d+ credits/.test(rec), rec);
check('record_repeat_and_scale', /repeated/.test(rec) && /latest attempt/.test(rec) && !/\bP\b.*Demo assumption|Demo assumption/.test(rec), rec);
check('record_disclaimers_cleaned', !/Illustrative demo record/i.test(rec) && !/illustrative demonstration record/i.test(rec), rec.slice(-300));
check('record_clean', !TECH.test(rec), rec);
await shot('record');

out.overflow = await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2);
console.log(JSON.stringify(out));
await b.close();
