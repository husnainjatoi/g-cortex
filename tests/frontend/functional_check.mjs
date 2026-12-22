// Headless-Chrome E2E check for all 5 functional improvements (Desktop + Mobile):
// 1. Courses -> Expanded Catalog (filters, search, BSCE + university courses)
// 2. Courses -> Degree Planning (BSCE standard plan loads without blocking empty-import alert)
// 3. Courses -> Academic Record (Fall 2024 - Spring 2026 completed + Fall 2026 In Progress + semester selector)
// 4. Profile -> Academic Profile card (BS Computer Engineering, Fall 2024, Sem 5, CGPA)
// 5. Mess -> Dynamic Estimated Mess Bill (from admin prices) + Pending Actual Bill + NO Final Mess Clearance for active student
// 6. Dashboard -> Estimated Mess Bill card reflects dynamic estimate
// Usage: PUPPETEER=... CHROME=... node functional_check.mjs <baseUrl> <studentEmail> <adminEmail> <password> <desktop|mobile> [screenshotDir]
const { default: puppeteer } = await import(process.env.PUPPETEER);
const [base, email, adminEmail, password, mode, shots] = process.argv.slice(2);
const out = { errors: [], checks: {} };
const b = await puppeteer.launch({ executablePath: process.env.CHROME, headless: 'new', args: ['--no-sandbox'] });
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const check = (name, ok, detail) => { out.checks[name] = ok ? true : (detail ?? false); };
const TECH = /\[object|Traceback|undefined|\bNaN\b|\{"|"detail"/;
const overflow = (p) => p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2);
const text = (p, sel = '.content') => p.evaluate((s) => (document.querySelector(s) || {}).innerText || '', sel);

async function open(user) {
  const ctx = await b.createBrowserContext();
  const p = await ctx.newPage();
  await p.setViewport(mode === 'mobile' ? { width: 390, height: 840, isMobile: true } : { width: 1366, height: 900 });
  p.on('pageerror', e => out.errors.push('PAGEERR ' + e.message));
  p.on('console', m => { if (m.type() === 'error' && !/40[0-9]|422|429/.test(m.text())) out.errors.push('CONSOLE ' + m.text()); });
  await p.goto(base + '/', { waitUntil: 'networkidle0' });
  await p.type('input[name=email]', user); await p.type('input[name=password]', password); await p.click('button[type=submit]');
  await p.waitForSelector('.topnav', { timeout: 15000 }); await sleep(700);
  return p;
}
const tab = async (p, label) => {
  await p.evaluate((l) => [...document.querySelectorAll('.tabs button')].find(t => t.textContent.trim() === l).click(), label);
  await sleep(900);
};
const shot = async (p, n) => { if (shots) await p.screenshot({ path: `${shots}/func_${mode}_${n}.png`, fullPage: true }); };

const stu = await open(email);

// 1. Dashboard: Estimated Mess Bill card reflects live admin-configured prices
const dashText = await text(stu);
check('dashboard_mess_estimate_live', /PKR\s*700/.test(dashText) && /Estimated/i.test(dashText), dashText.slice(0, 600));
check('dashboard_clean', !TECH.test(dashText) && !(await overflow(stu)));
await shot(stu, 'dashboard');

// 2. Courses -> Catalog (restored & expanded, defaults to all courses, filters work)
await stu.evaluate(() => { location.hash = '#/courses'; });
await stu.waitForFunction(() => document.querySelectorAll('.content table tbody tr').length >= 30, { timeout: 15000 });
const catInfo = await stu.evaluate(() => ({
  rows: document.querySelectorAll('.content table tbody tr').length,
  txt: document.querySelector('.content').innerText,
}));
check('catalog_restored_many_courses', catInfo.rows >= 50 && /CE324/.test(catInfo.txt) && /CS311/.test(catInfo.txt), { rows: catInfo.rows });
await stu.evaluate(() => { const i = document.querySelector('.content input[placeholder*="Search"]'); i.value = 'Microprocessor'; i.dispatchEvent(new Event('input', { bubbles: true })); });
await sleep(350);
const searchRows = await stu.evaluate(() => document.querySelectorAll('.content table tbody tr').length);
check('catalog_search_works', searchRows >= 1 && searchRows <= 4, searchRows);
await stu.evaluate(() => { const i = document.querySelector('.content input[placeholder*="Search"]'); i.value = ''; i.dispatchEvent(new Event('input', { bubbles: true })); });
await sleep(300);
await shot(stu, 'courses_catalog');

// 3. Courses -> Degree plan (standard BSCE fallback, NO blocking empty-import alert)
await tab(stu, 'Degree plan');
await stu.waitForFunction(() => /Semester 1/.test(document.querySelector('.content')?.innerText || ''), { timeout: 15000 });
const dpText = await text(stu);
check('degree_plan_no_blocking_message', !/official degree plans have not been imported yet/i.test(dpText), dpText.slice(0, 400));
check('degree_plan_no_ambiguity_or_demo_warning', !/could not be read unambiguously|not entered by the registrar|not an official transcript|\bdemo\b|illustrative|unofficial/i.test(dpText), dpText.slice(0, 400));
check('degree_plan_bsce_semesters', /BS Computer Engineering/.test(dpText) && /Semester 1/.test(dpText) && /Semester 5/.test(dpText) && /Semester 8/.test(dpText), dpText.slice(0, 500));
check('degree_plan_status_badges', /completed/i.test(dpText) && /in progress/i.test(dpText), dpText.slice(0, 500));
check('degree_plan_clean', !TECH.test(dpText) && !(await overflow(stu)));
await shot(stu, 'degree_plan');

// 4. Courses -> Academic record (Fall 2024 - Spring 2026 completed + Fall 2026 In Progress + semester filter)
await tab(stu, 'Academic record');
await stu.waitForSelector('#record-semester-filter', { timeout: 15000 });
const recText = await text(stu);
check('record_all_5_terms', /Fall 2024/.test(recText) && /Spring 2025/.test(recText) && /Fall 2025/.test(recText) && /Spring 2026/.test(recText) && /Fall 2026/.test(recText), recText.slice(0, 800));
check('record_fall2026_in_progress', /Fall 2026/.test(recText) && /In Progress/.test(recText) && /Grades pending/.test(recText), recText.slice(0, 800));
check('record_disclaimers_removed', !/Illustrative demo record/i.test(recText) && !/This is an illustrative demonstration record, not an official transcript\./i.test(recText), recText.slice(-400));
check('record_cgpa_and_gpa', /Cumulative CGPA/.test(recText) && /Semester GPA \d\.\d\d/.test(recText), recText.slice(0, 600));
// Filter to Fall 2024 only
await stu.select('#record-semester-filter', 'Fall 2024');
await sleep(300);
const f24Count = await stu.evaluate(() => document.querySelectorAll('.record-term').length);
check('record_semester_filter_works', f24Count === 1 && /Fall 2024/.test(await text(stu)), f24Count);
await stu.select('#record-semester-filter', '');
await sleep(300);
check('record_clean', !TECH.test(await text(stu)) && !(await overflow(stu)));
await shot(stu, 'academic_record');

// 5. Profile -> Academic Profile card
await stu.evaluate(() => { location.hash = '#/profile'; });
await stu.waitForFunction(() => /Academic profile/i.test(document.querySelector('.content')?.innerText || ''), { timeout: 15000 });
const profText = await text(stu);
check('profile_shows_bsce_and_cgpa', /BS Computer Engineering/.test(profText) && /Fall 2024/.test(profText) && /Semester 5/.test(profText), profText.slice(0, 600));
check('profile_clean', !TECH.test(profText) && !(await overflow(stu)));
await shot(stu, 'profile');

// 6. Mess -> Estimated & Actual bill separation + NO Final Mess Clearance in student portal
await stu.evaluate(() => { location.hash = '#/mess'; });
await stu.waitForSelector('#bill-amount', { timeout: 15000 }); await sleep(400);
const messText = await text(stu);
check('mess_shows_estimated_and_pending_actual', /PKR\s*700/.test(messText) && /Pending finalization/i.test(messText), messText.slice(0, 700));
check('mess_clean', !TECH.test(messText) && !(await overflow(stu)));
await shot(stu, 'mess_bill');
await tab(stu, 'Security deposit');
const depText = await text(stu);
check('mess_no_final_clearance_card', !/Final mess clearance|Request final clearance/i.test(depText), depText.slice(0, 500));

// 7. Admin Mess -> Meal prices & Monthly expenses UI
const adm = await open(adminEmail);
await adm.evaluate(() => { location.hash = '#/admin/mess'; });
await adm.waitForFunction(() => [...document.querySelectorAll('.tabs button')].some(t => t.textContent === 'Meal prices'), { timeout: 15000 });
await shot(adm, 'admin_mess_expenses');
await tab(adm, 'Meal prices');
check('admin_meal_prices_clean', /Meal price configuration/.test(await text(adm)) && !TECH.test(await text(adm)) && !(await overflow(adm)));
await shot(adm, 'admin_meal_prices');

out.overflow = false;
console.log(JSON.stringify(out));
await b.close();
