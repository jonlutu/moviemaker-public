#!/usr/bin/env node
/* browser_check.js — opens Movie Maker in a headless Chromium at phone (412x915) and laptop
   (1440x900) size, takes screenshots and reports console errors. Nothing is installed: it uses
   the playwright-core that ships with agent and the Chromium in ~/.cache/ms-playwright.

     node tools/browser_check.js <base url> <project id> <output folder> [--play] [--sheet]
     e.g. node tools/browser_check.js http://127.0.0.1:8097 6ade20d752 docs/screenshots

   --play   also plays the first clip and switches takes (needs a project that has clips)
   --sheet  also taps "Make this shot" to show the approval-code sheet (a PAID engine then sends a
            real code message - only use it on a test copy)                                      */
'use strict';
const fs = require('fs');
const path = require('path');
const os = require('os');
const {chromium} = require('playwright-core');

const [base, pid, out] = process.argv.slice(2);
const flags = new Set(process.argv.slice(5));
if (!base || !pid || !out) { console.error('usage: browser_check.js <base url> <project id> <output folder> [--play] [--sheet]'); process.exit(2); }
const cache = path.join(os.homedir(), '.cache', 'ms-playwright');
const build = fs.readdirSync(cache).filter(d => /^chromium-\d+$/.test(d)).sort().pop();
const exe = process.env.CHROME || path.join(cache, build, 'chrome-linux', 'chrome');
const SIZES = [['phone', {width: 412, height: 915}, true], ['laptop', {width: 1440, height: 900}, false]];
const problems = [];

async function shot(page, name, full) {
  await page.waitForTimeout(350);
  await page.screenshot({path: path.join(out, name + '.png'), fullPage: !!full});
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  if (wide > 1) problems.push(name + ': page is ' + wide + ' px wider than the screen');
  console.log('  saved', name + '.png');
}

(async () => {
  fs.mkdirSync(out, {recursive: true});
  const browser = await chromium.launch({executablePath: exe, args: ['--autoplay-policy=no-user-gesture-required']});
  for (const [label, viewport, mobile] of SIZES) {
    console.log(label, viewport.width + 'x' + viewport.height);
    const ctx = await browser.newContext({viewport, deviceScaleFactor: mobile ? 2 : 1, isMobile: mobile, hasTouch: mobile});
    const page = await ctx.newPage();
    page.on('console', m => { if (m.type() === 'error') problems.push(label + ' console: ' + m.text()); });
    page.on('pageerror', e => problems.push(label + ' page error: ' + e.message));
    page.on('response', r => { if (r.status() >= 400) problems.push(label + ' HTTP ' + r.status() + ' ' + r.url()); });

    await page.goto(base + '/#/p/' + pid + '/shots');
    await page.waitForSelector('.clipcard, .empty', {timeout: 20000});
    await page.waitForTimeout(1200);                       // estimate line + posters
    await shot(page, 'shots_' + label);
    await shot(page, 'shots_' + label + '_full', true);
    if (await page.$('#mkopts')) {
      await page.click('#mkopts summary');
      await shot(page, 'shots_options_' + label);
      await page.click('#mkopts summary');
    }
    const card = await page.$('.clipcard');
    if (card) {
      await (await card.$('[data-d=opts] summary')).click();
      await (await card.$('[data-d=prompt] summary')).click();
      await card.scrollIntoViewIfNeeded();
      await shot(page, 'shots_card_open_' + label);
    }
    if (flags.has('--play')) {
      const res = await page.evaluate(async () => {
        const v = document.querySelector('.clipcard video');
        if (!v) return {error: 'no clip on the page'};
        v.muted = false;
        try { await v.play(); } catch (e) { return {error: 'play() refused: ' + e.message}; }
        await new Promise(r => setTimeout(r, 1800));
        return {time: v.currentTime, paused: v.paused, w: v.videoWidth, h: v.videoHeight, err: v.error && v.error.message,
          audioBytes: v.webkitAudioDecodedByteCount, h264: v.canPlayType('video/mp4; codecs="avc1.640028, mp4a.40.2"')};
      });
      console.log('  play:', JSON.stringify(res));
      if (res.error || res.err || !(res.time > 0.5) || !res.w) problems.push(label + ' clip does not play: ' + JSON.stringify(res));
      await shot(page, 'shots_playing_' + label);
      const multi = await page.evaluateHandle(() => Array.from(document.querySelectorAll('.clipcard')).find(c => c.querySelectorAll('.take').length > 1) || null);
      if (multi.asElement()) {
        const before = await multi.asElement().$eval('video', v => v.currentSrc);
        await (await multi.asElement().$('.take:not(.on)')).click();
        await page.waitForTimeout(900);
        const after = await multi.asElement().$eval('video', v => v.currentSrc);
        const on = await multi.asElement().$$eval('.take.on', x => x.length);
        console.log('  take switch:', before !== after ? 'clip changed' : 'CLIP DID NOT CHANGE', '| selected takes:', on);
        if (before === after || on !== 1) problems.push(label + ' take switching failed');
        await multi.asElement().scrollIntoViewIfNeeded();
        await shot(page, 'shots_take_switched_' + label);
        await (await multi.asElement().$('.take:not(.on)')).click();          // put the choice back
        await page.waitForTimeout(500);
      } else console.log('  take switch: no shot with two takes');
    }
    if (flags.has('--sheet') && card) {
      await (await card.$('[data-act=make]')).click();
      await page.waitForTimeout(2500);
      await shot(page, 'shots_approval_' + label);
      if (await page.$('#codeno')) await page.click('#codeno');
    }
    await page.goto(base + '/#/settings');
    await page.waitForSelector('#rp');
    await page.waitForTimeout(5000);                       // the Runpod panel asks Runpod
    await shot(page, 'settings_' + label, true);
    await page.goto(base + '/#/p/' + pid + '/storyboard');
    await page.waitForSelector('.shot, .empty');
    await shot(page, 'storyboard_' + label);
    await ctx.close();
  }
  await browser.close();
  console.log(problems.length ? 'PROBLEMS:\n- ' + problems.join('\n- ') : 'no console errors, no failed requests, no sideways scrolling');
  process.exit(problems.length ? 1 : 0);
})().catch(e => { console.error('browser check crashed:', e.message); process.exit(3); });
