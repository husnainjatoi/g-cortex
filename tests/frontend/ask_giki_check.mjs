// Headless check of Courses -> Ask GIKI: one answer, a discreet official link, collapsed sources, honest "not found".
// Usage: PUPPETEER=... CHROME=... node ask_giki_check.mjs <baseUrl> <email> <password> <desktop|mobile> [screenshotDir]
const { default: puppeteer } = await import(process.env.PUPPETEER);
const [base, email, password, mode, shots] = process.argv.slice(2);
const out = { errors: [], checks: {} };
const b = await puppeteer.launch({ executablePath: process.env.CHROME, headless: 'new', args: ['--no-sandbox'] });
const p = await b.newPage();
await p.setViewport(mode === 'mobile' ? { width: 390, height: 800, isMobile: true } : { width: 1366, height: 800 });
p.on('pageerror', e => out.errors.push('PAGEERR ' + e.message));
p.on('console', m => { if (m.type() === 'error' && !/40[0-9]|422|429/.test(m.text())) out.errors.push('CONSOLE ' + m.text()); });
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const check = (name, ok, detail) => { out.checks[name] = ok ? true : (detail ?? false); };
const TECH = /\[object|Traceback|undefined|\{"|"detail"/;

await p.goto(base + '/', { waitUntil: 'networkidle0' });
await p.type('input[name=email]', email); await p.type('input[name=password]', password); await p.click('button[type=submit]');
await p.waitForSelector('.topnav', { timeout: 15000 });
// let the post-login dashboard finish rendering first, or it would replace the page navigated to next
await p.waitForFunction(() => /Welcome/.test(document.querySelector('.content')?.innerText || ''), { timeout: 15000 }); await sleep(500);
await p.evaluate(() => { location.hash = '#/courses'; });
await p.waitForFunction(() => [...document.querySelectorAll('.tabs button')].some(t => /Ask GIKI/.test(t.textContent)), { timeout: 15000 });
await p.evaluate(() => [...document.querySelectorAll('.tabs button')].find(t => /Ask GIKI/.test(t.textContent)).click());
await p.waitForSelector('input[aria-label="Your question"]', { timeout: 15000 });

const ask = async (q) => {
  await p.evaluate(() => { document.querySelector('.ask-out')?.replaceChildren(); });
  await p.evaluate((v) => { const i = document.querySelector('input[aria-label="Your question"]'); i.value = v; }, q);
  await p.evaluate(() => document.querySelector('input[aria-label="Your question"]').closest('.row').querySelector('button').click());
  await p.waitForFunction(() => document.querySelector('.ask-out')?.children.length > 0, { timeout: 15000 });
  await sleep(300);
};

await ask('What is the add/drop policy?');
const res = await p.evaluate(() => {
  const box = document.querySelector('.ask-answer');
  const links = box ? [...box.querySelectorAll(':scope > div a')].map(a => ({ href: a.href, text: a.textContent, target: a.target, rel: a.rel })) : [];
  const det = box?.querySelector('details.ask-sources');
  return { answers: document.querySelectorAll('.ask-answer').length, text: box?.innerText || '', links,
           detailsOpen: det ? det.open : null, sourceLinks: det ? [...det.querySelectorAll('a')].map(a => a.href) : [] };
});
check('one_answer', res.answers === 1, res);
check('answer_content', /first three weeks/.test(res.text), res.text.slice(0, 200));
check('inline_official_link', res.links.length >= 1 && res.links.every(l => /^https:\/\/giki\.edu\.pk\//.test(l.href) && l.target === '_blank' && /noopener/.test(l.rel)), res.links);
check('link_opens_cited_page', res.links.some(l => /#page=16$/.test(l.href)), res.links);
check('no_clutter', !/Source:|retrieved|match \d+%|Section:/i.test(res.text.split('\n')[0]), res.text);
check('sources_collapsed', res.detailsOpen === false && res.sourceLinks.length >= 1, res);
check('no_technical_text', !TECH.test(res.text), res.text);
if (shots) await p.screenshot({ path: `${shots}/ask_giki_${mode}_answer.png`, fullPage: false });

await ask('Who won the cricket world cup?');
const nf = await p.evaluate(() => ({ warn: document.querySelector('.ask-out .alert.warn')?.innerText || '', answers: document.querySelectorAll('.ask-answer').length }));
check('not_found_is_honest', /will not guess/.test(nf.warn) && nf.answers === 0, nf);
if (shots) await p.screenshot({ path: `${shots}/ask_giki_${mode}_not_found.png`, fullPage: false });

out.overflow = await p.evaluate(() => document.documentElement.scrollWidth > innerWidth + 2);
console.log(JSON.stringify(out));
await b.close();
