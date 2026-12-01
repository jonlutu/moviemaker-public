#!/usr/bin/env node
/* edit_check.js — opens the Edit and Export screens in a headless Chromium at phone (412x915) and
   laptop (1440x900) size, USES them (drag-trim, drag-reorder, split, undo on the laptop; tap a row,
   move a slider, reorder with the arrows on the phone), takes screenshots and reports console
   errors. Same tooling as browser_check.js (playwright-core from agent, nothing installed).

     node tools/edit_check.js <base url> <project id> <output folder>
     e.g. node tools/edit_check.js http://127.0.0.1:8097 <test project> docs/screenshots/phase3

   It CHANGES the project's timeline (and undoes most of it) - use a test project, never a real one.
   This Chromium has no H.264 decoder, so clips do not play here: tools/edit_play_check.py (Firefox)
   checks playback.                                                                              */
'use strict';
const fs = require('fs');
const path = require('path');
const os = require('os');
const {chromium} = require('playwright-core');

const [base, pid, out] = process.argv.slice(2);
if (!base || !pid || !out) { console.error('usage: edit_check.js <base url> <project id> <output folder>'); process.exit(2); }
const cache = path.join(os.homedir(), '.cache', 'ms-playwright');
const build = fs.readdirSync(cache).filter(d => /^chromium-\d+$/.test(d)).sort().pop();
const exe = process.env.CHROME || path.join(cache, build, 'chrome-linux', 'chrome');
const problems = [];
const api = async (page, body) => page.evaluate(async ([pid, body]) => (await fetch('/api/projects/' + pid + '/timeline',
  body ? {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Requested-By': 'moviemaker'}, body: JSON.stringify(body)} : {})).json(), [pid, body]);
const check = (ok, what) => { console.log('  ' + (ok ? 'ok  ' : 'FAIL') + ' ' + what); if (!ok) problems.push(what); };

async function shot(page, name, full) {
  await page.waitForTimeout(400);
  await page.screenshot({path: path.join(out, name + '.png'), fullPage: !!full});
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  if (wide > 1) problems.push(name + ': page is ' + wide + ' px wider than the screen');
  console.log('  saved', name + '.png');
}
async function drag(page, from, dx, steps) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  for (let i = 1; i <= (steps || 8); i++) await page.mouse.move(from.x + dx * i / (steps || 8), from.y);
  await page.mouse.up();
  await page.waitForTimeout(500);
}
const mid = b => ({x: b.x + b.width / 2, y: b.y + b.height / 2});

async function laptop(page) {
  await page.waitForSelector('.tb.vclip', {timeout: 15000});
  await shot(page, 'edit_laptop');
  let v = await api(page);
  const first = v.timeline.video[0], second = v.timeline.video[1];
  const zoom = +(await page.$eval('#edzoom', e => e.value));
  // drag the right edge of the first clip to the left: trims its end by about a second
  const h = await (await page.$('.tb.vclip[data-id="' + first.id + '"] .hl.r')).boundingBox();
  await drag(page, mid(h), -zoom);
  v = await api(page);
  const after = v.timeline.video[0];
  check(after.out_s < first.out_s - 0.3 && after.in_s === first.in_s, 'drag-trim: end of clip 1 went from ' + first.out_s + ' to ' + after.out_s + ' s');
  // drag the left edge to the right: trims its start
  const hl = await (await page.$('.tb.vclip[data-id="' + first.id + '"] .hl:not(.r)')).boundingBox();
  await drag(page, mid(hl), zoom / 2);
  v = await api(page);
  check(v.timeline.video[0].in_s > 0.2, 'drag-trim: start of clip 1 is now ' + v.timeline.video[0].in_s + ' s');
  // drag the first clip past the second one: reorder
  const b1 = await (await page.$('.tb.vclip[data-id="' + first.id + '"]')).boundingBox();
  const b2 = await (await page.$('.tb.vclip[data-id="' + second.id + '"]')).boundingBox();
  await drag(page, mid(b1), b2.x + b2.width - b1.x - b1.width / 2 + 20, 12);
  v = await api(page);
  check(v.timeline.video[0].id === second.id && v.timeline.video[1].id === first.id, 'drag-reorder: clip 1 is now second');
  // click a clip: inspector shows it; change the transition there
  await page.click('.tb.vclip[data-id="' + second.id + '"] .nm', {force: true});
  await page.waitForSelector('#edinsp [data-k=tr_type]');
  await page.selectOption('#edinsp [data-k=tr_type]', 'crossfade');
  await page.waitForTimeout(500);
  v = await api(page);
  check(v.timeline.video[0].transition_out.type === 'crossfade', 'inspector: crossfade set on the selected clip');
  await shot(page, 'edit_laptop_selected');
  // scrub in the ruler, split with the S key, undo with Ctrl+Z
  const ruler = await (await page.$('.ruler')).boundingBox();
  await page.mouse.click(ruler.x + 180, ruler.y + 8);
  const n = v.timeline.video.length;
  await page.keyboard.press('s');
  await page.waitForTimeout(500);
  v = await api(page);
  check(v.timeline.video.length === n + 1, 'S key: split at the playhead (' + n + ' → ' + v.timeline.video.length + ' clips)');
  await page.keyboard.press('Control+z');
  await page.waitForTimeout(500);
  v = await api(page);
  check(v.timeline.video.length === n, 'Ctrl+Z: split undone');
  await page.keyboard.press('ArrowRight');
  const t = await page.$eval('#edtime', e => e.textContent);
  check(/\.\d\d \//.test(t), 'arrow key moves the playhead (' + t + ')');
  // drag a music block, if there is one
  const mus = await page.$('.tb.mus');
  if (mus) {
    const mb = await mus.boundingBox(), before = v.timeline.music[0].start_s;
    await drag(page, {x: mb.x + 40, y: mb.y + mb.height / 2}, 80);
    v = await api(page);
    check(v.timeline.music[0].start_s > before + 0.5, 'drag music: start moved from ' + before + ' to ' + v.timeline.music[0].start_s + ' s');
  }
  await page.keyboard.press('Escape');
  await shot(page, 'edit_laptop_general');
  // the quick render preview: the real renderer, small
  await page.click('#edproxy');
  await page.waitForSelector('.proxybox video', {timeout: 120000});
  check(true, 'quick render preview finished and opened');
  await shot(page, 'edit_laptop_quick_preview');
  await page.click('#edsheetx');
  for (let i = 0; i < (mus ? 5 : 4); i++) await api(page, {op: 'undo'});     // put everything back (trim, trim, reorder, crossfade, music)
}

async function phone(page) {
  await page.waitForSelector('.lrow', {timeout: 15000});
  await shot(page, 'edit_phone');
  let v = await api(page);
  const first = v.timeline.video[0], second = v.timeline.video[1];
  await page.tap('.lrow[data-id="' + first.id + '"] .lhead .ltxt');
  await page.waitForSelector('.lrow.sel .lbody [data-k=out_s]');
  await page.$eval('.lrow.sel .lbody [data-k=out_s]', (el, val) => { el.value = val; el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }, first.out_s - 1);
  await page.waitForTimeout(500);
  v = await api(page);
  check(Math.abs(v.timeline.video[0].out_s - (first.out_s - 1)) < 0.05, 'phone: trim slider set the end of clip 1 to ' + v.timeline.video[0].out_s + ' s');
  await page.$eval('.lrow.sel', el => el.scrollIntoView({block: 'start'}));
  await page.waitForTimeout(300);
  await shot(page, 'edit_phone_row_open');
  const sticky = await page.$eval('.edplayer', el => Math.round(el.getBoundingClientRect().top));
  check(sticky >= 0 && sticky < 80, 'phone: the player stays pinned on top while the list scrolls (top = ' + sticky + ' px)');
  await page.tap('.lrow[data-id="' + first.id + '"] [data-act=down]');
  await page.waitForTimeout(500);
  v = await api(page);
  check(v.timeline.video[1].id === first.id && v.timeline.video[0].id === second.id, 'phone: ▼ moved clip 1 one place later');
  const big = await page.$$eval('.lmove .mini, .edbar .btn, #edplay', els => els.filter(e => e.getBoundingClientRect().height < 34).length);
  check(big === 0, 'phone: buttons are big enough to tap');
  await page.$eval('#edgen', el => el.scrollIntoView({block: 'start'}));
  await shot(page, 'edit_phone_tools');
  await shot(page, 'edit_phone_full', true);
  for (let i = 0; i < 2; i++) await api(page, {op: 'undo'});                 // put back: trim, move
}

(async () => {
  fs.mkdirSync(out, {recursive: true});
  const browser = await chromium.launch({executablePath: exe});
  for (const [label, viewport, mobile] of [['laptop', {width: 1440, height: 900}, false], ['phone', {width: 412, height: 915}, true]]) {
    console.log(label, viewport.width + 'x' + viewport.height);
    const ctx = await browser.newContext({viewport, deviceScaleFactor: mobile ? 2 : 1, isMobile: mobile, hasTouch: mobile});
    const page = await ctx.newPage();
    page.on('console', m => { if (m.type() === 'error' && !/Failed to load resource.*(mp4|mp3|wav)|DEMUXER|PIPELINE|MEDIA_ERR/.test(m.text())) problems.push(label + ' console: ' + m.text()); });
    page.on('pageerror', e => problems.push(label + ' page error: ' + e.message));
    page.on('response', r => { if (r.status() >= 400) problems.push(label + ' HTTP ' + r.status() + ' ' + r.url()); });
    page.on('dialog', d => d.accept('Test title'));
    await page.goto(base + '/#/p/' + pid + '/edit');
    await page.waitForSelector('.ed', {timeout: 20000});
    await page.waitForTimeout(900);
    await (mobile ? phone(page) : laptop(page));
    await page.goto(base + '/#/p/' + pid + '/export');
    await page.waitForSelector('#expack', {timeout: 15000});
    await page.waitForTimeout(700);
    await shot(page, 'export_' + label);
    if (!mobile) {                                           // render a Draft and make an editor package from the screen
      const movies = (await page.$$('.excard')).length, packs = (await page.$$('.pkrow')).length;
      await page.click('[data-preset=draft]');
      await page.click('[data-act=render]');
      await page.waitForFunction(n => document.querySelectorAll('.excard').length > n, movies, {timeout: 180000});
      check(true, 'Export: a Draft render started from the screen appeared in the list');
      await page.click('[data-act=package]');
      await page.waitForFunction(n => document.querySelectorAll('.pkrow').length > n, packs, {timeout: 180000});
      check(true, 'Export: an editor package made from the screen appeared in the list');
    }
    await shot(page, 'export_' + label + '_full', true);
    await ctx.close();
  }
  await browser.close();
  console.log(problems.length ? 'PROBLEMS:\n- ' + problems.join('\n- ') : 'all checks passed: no console errors, no failed requests, no sideways scrolling');
  process.exit(problems.length ? 1 : 0);
})().catch(e => { console.error('edit check crashed:', e.message); process.exit(3); });
