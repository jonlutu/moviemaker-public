/* shots_make.js — the panel above the shot grid on the Shots step:
   engine picker, options, "takes per shot", the estimate line, "Make all missing shots",
   the approval-code sheet, the queue (what is rendering, Cancel) and the plain-language banner
   with the one-tap "make free drafts on the local machine instead".
   Server calls: POST …/render/estimate (look only) → …/render/request → …/render/confirm (code). */
'use strict';
(function () {
  const $ = MM.$, $$ = MM.$$, esc = MM.esc;
  const S = () => MM.shotsScreen, V = () => MM.shotsScreen.view();
  const M = MM.make = {};
  let takes = 1, lastEst = null, banner = null, pending = null, wasRunning = false;
  const usd = x => '$' + (x || 0).toFixed(2);
  const missing = () => V().shots.filter(s => !s.takes.length).length;

  M.draw = function (box) {
    const v = V(), o = v.opts, h3 = v.engine.prompt_style === 'h3_structured';
    const seg = []; for (let i = 1; i <= v.choices.max_takes; i++) seg.push('<button type="button" data-n="' + i + '" class="' + (i === takes ? 'on' : '') + '">' + i + '</button>');
    box.innerHTML = '<div id="mkbanner"></div>' +
      '<div class="mkrow"><label class="lbl" for="mkengine">Engine</label><span class="badge ' + (v.engine.paid ? 'paid' : 'free') + '">' +
      (v.engine.paid ? 'paid · needs your code' : 'free') + '</span><select id="mkengine">' +
      v.engines.map(e => '<option value="' + e.id + '"' + (e.id === v.engine.id ? ' selected' : '') + '>' + esc(e.label) + (e.ready ? '' : ' — not set up yet') + '</option>').join('') +
      '</select></div>' +
      '<div class="hint">' + esc(v.engine.note || '') + '</div>' +
      (h3 && v.engine.ready ? '<details class="more" id="mkopts"><summary>Options for the whole project</summary><div class="optgrid">' +
        '<label>Steps<select data-p="steps">' + MM.options_html(v.choices.steps, o.steps) + '</select></label>' +
        '<label>Size<select data-p="size">' + MM.options_html(v.choices.sizes, o.size) + '</select></label>' +
        '<label>Realism LoRA<select data-p="realism">' + MM.options_html(v.choices.realism, o.realism === true ? 'on' : o.realism === false ? 'off' : 'auto') + '</select></label>' +
        '<label>Realism strength<select data-p="realism_strength">' + MM.options_html([0.4, 0.6, 0.8, 1.0], o.realism_strength) + '</select></label>' +
        '<label>Prompt writer<select data-p="writer">' + MM.options_html(v.choices.writers, o.writer) + '</select></label>' +
        '<label>Voice sample as reference<select data-p="voice_ref">' + MM.options_html([{id: 'on', label: 'On (timbre only)'}, {id: 'off', label: 'Off'}], o.voice_ref ? 'on' : 'off') + '</select></label>' +
        '</div><div class="hint">Each shot can override these under “Options for this shot”.</div></details>' : '') +
      '<div class="mkrow"><span class="lbl" style="margin:0">Takes per shot</span><div class="seg" id="mktakes">' + seg.join('') + '</div></div>' +
      '<div class="est" id="mkest"></div>' +
      '<div class="row"><button class="btn primary" id="mkall" type="button">🎬 Make all missing shots</button></div>' +
      '<div id="mkqueue"></div>';
    $('#mkengine').onchange = async function () {
      S().engine(this.value); banner = null;
      MM.send('PUT', S().base(), {engines: {shots: this.value}});          // remember the choice for this project
      await S().load(true);
    };
    $$('#mkopts [data-p]').forEach(x => x.onchange = async function () {
      const k = this.dataset.p, raw = this.value;
      const val = raw === 'auto' ? 'auto' : (k === 'realism' || k === 'voice_ref') ? raw === 'on' : (k === 'steps' || k === 'realism_strength') ? +raw : raw;
      const r = await MM.send('PUT', S().base() + '/shotopts', {[k]: val});
      if (!r.ok) return MM.fail(r);
      await S().load(false); M.estimate();
    });
    $('#mktakes').onclick = ev => {
      const b = ev.target.closest('[data-n]'); if (!b) return;
      takes = +b.dataset.n; $$('#mktakes button').forEach(x => x.classList.toggle('on', x === b)); M.estimate();
    };
    $('#mkall').onclick = () => M.request('missing', takes);
    M.estimate();
  };

  /* ── estimate line (look only, nothing is sent or spent) ── */
  M.estimate = MM.debounce(async function () {
    const box = $('#mkest'); if (!box) return;
    if (!V().engine.ready) { box.innerHTML = ''; return; }
    if (!missing()) { lastEst = null; box.innerHTML = '<span class="dim">Every shot has a clip. Use Redo or Try on a card for more takes.</span>'; M.update(); return; }
    const r = await MM.send('POST', S().base() + '/render/estimate', {engine: S().engine(), shots: 'missing', takes});
    if (!$('#mkest')) return;
    lastEst = r;
    if (!r.ok) { box.innerHTML = '<span class="dim">' + esc(r.error) + '</span>'; return M.update(); }
    const e = r.estimate, c = r.check;
    box.innerHTML = '<b>' + r.shots + '</b> shot' + (r.shots === 1 ? '' : 's') + ' × <b>' + r.takes_per_shot + '</b> take' + (r.takes_per_shot === 1 ? '' : 's') +
      ' = ' + Math.round(e.video_s) + ' s of video · ' + (r.paid ? 'about <b>' + usd(e.usd) + '</b>' : '<b>free</b>') + ' · about ' + MM.secs(e.seconds) +
      (r.paid && c.balance != null ? '<br><span class="dim">Runpod balance ' + usd(c.balance) + ' · this month ' + usd(c.month_spent) + ' of ' + usd(c.month_budget) + '</span>' : '') +
      (!r.paid && c.health && c.health.note ? '<br><span class="dim">' + esc(c.health.note) + '</span>' : '');
    banner = c.ok ? null : {text: c.problems.map(p => p.text).join(' '), fallback: r.fallback, shots: 'missing'};
    M.update();
  }, 350);

  /* ── asking for a batch ── */
  M.request = async function (shots, n, engine) {
    const r = await MM.send('POST', S().base() + '/render/request', {engine: engine || S().engine(), shots, takes: n});
    if (!r.ok) {
      if (r.problems || r.fallback) { banner = {text: r.error, fallback: r.fallback, shots}; M.update(); window.scrollTo(0, 0); }
      return MM.fail(r);
    }
    banner = null;
    if (r.needs_code) return sheet(r);
    MM.toast('🎬 started — ' + (r.estimate && r.estimate.usd ? 'about ' + usd(r.estimate.usd) : 'free'), 3500);
    S().load(false);
  };

  function sheet(r) {
    pending = r;
    const el = $('#sheet'), e = r.estimate;
    el.innerHTML = '<div class="sheetbox"><h2>Approve spending</h2>' +
      '<p>This will make <b>' + e.takes + '</b> take' + (e.takes === 1 ? '' : 's') + ' (' + Math.round(e.video_s) + ' s of video) for about <b>' + usd(e.usd) +
      '</b> of Runpod credit, about ' + MM.secs(e.seconds) + '.</p>' +
      '<p class="dim small">The <b>notification bot</b> bot just sent you a 6-digit code on Telegram. Type it here. It works once, for 15 minutes.</p>' +
      '<input type="text" id="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6-digit code" aria-label="Approval code">' +
      '<div class="note bad small hide" id="codeerr"></div>' +
      '<div class="row" style="margin-top:.7rem"><button class="btn primary" id="codego" type="button">Start</button>' +
      '<button class="btn" id="codeno" type="button">Not now</button></div></div>';
    el.classList.remove('hide');
    $('#code').focus();
    $('#codeno').onclick = () => { el.classList.add('hide'); pending = null; };
    $('#code').onkeydown = ev => { if (ev.key === 'Enter') $('#codego').click(); };
    $('#codego').onclick = async function () {
      const code = $('#code').value.trim();
      if (!/^\d{6}$/.test(code)) { err('Type the 6 digits from the notification.'); return; }
      this.disabled = true;
      const c = await MM.send('POST', S().base() + '/render/confirm', {approval: pending.approval, code});
      this.disabled = false;
      if (!c.ok) {
        err(c.error);
        if (c.problems || c.fallback) { banner = {text: c.error, fallback: c.fallback, shots: 'missing'}; M.update(); }
        return;
      }
      el.classList.add('hide'); pending = null;
      MM.toast('🎬 approved — rendering started', 3500);
      S().load(false);
    };
    function err(t) { const b = $('#codeerr'); b.textContent = t; b.classList.remove('hide'); }
  }

  /* ── banner + queue: redrawn after every poll ── */
  M.update = function () {
    const v = V(), b = v && v.batch;
    if (!v || !$('#mk')) return;
    const running = !!(b && b.status === 'running'), n = missing();
    if (wasRunning && !running) {                            // a batch just ended: say so, refresh the estimate
      const ok = b.items.filter(i => i.state === 'done').length;
      MM.toast(b.status === 'done' ? '✔ ' + ok + ' clip' + (ok === 1 ? '' : 's') + ' ready' : 'batch ended: ' + ok + ' of ' + b.items.length + ' made', 4000);
      M.estimate();
    }
    wasRunning = running;
    const all = $('#mkall');
    all.disabled = running || !n || !v.engine.ready || (lastEst && lastEst.ok && !lastEst.check.ok);
    all.textContent = running ? '⏳ Rendering — see below' : n ? '🎬 Make all missing shots (' + n + ')' : '✔ Every shot has a clip';
    $('#mkest').classList.toggle('hide', running);           // the estimate is about the NEXT batch: hide it while one runs
    /* banner: a problem found before starting, or what went wrong in the last batch */
    let ban = banner;
    if (!ban && b && !running && b.problem) ban = {text: b.problem.text, fallback: b.fallback ? 'ltx-draft' : null,
      shots: b.items.filter(i => i.state !== 'done').map(i => i.shot)};
    if (!ban && b && !running && b.fallback) ban = {text: 'Some shots could not be made with ' + b.engine_label + '.', fallback: 'ltx-draft',
      shots: b.items.filter(i => i.state !== 'done').map(i => i.shot)};
    const box = $('#mkbanner'), key = ban ? ban.text + ban.fallback : '';
    if (box.dataset.key !== key) {
      box.dataset.key = key;
      box.innerHTML = ban ? '<div class="note bad">' + esc(ban.text) + (ban.fallback && v.engine.id !== ban.fallback ?
        '<div style="margin-top:.5rem"><button class="btn sm" id="mkfree" type="button">🆓 Make free drafts on the local machine instead</button></div>' : '') + '</div>' : '';
      if ($('#mkfree')) $('#mkfree').onclick = async () => {
        const shots = ban.shots; banner = null;
        S().engine(ban.fallback);
        await MM.send('PUT', S().base(), {engines: {shots: ban.fallback}});
        await S().load(true);
        M.request(Array.isArray(shots) ? Array.from(new Set(shots)) : shots, 1, ban.fallback);
      };
    }
    /* queue */
    const q = $('#mkqueue');
    if (!b) { q.innerHTML = ''; return; }
    const done = b.items.filter(i => i.state === 'done').length;
    if (!running) {
      q.innerHTML = '<div class="hint">Last batch (' + esc(b.engine_label) + '): ' + done + ' of ' + b.items.length + ' made' +
        (b.status === 'cancelled' ? ' · cancelled' : '') + (b.measured_usd != null ? ' · measured cost ' + usd(b.measured_usd) : '') + '.</div>';
      return;
    }
    const name = i => { const s = v.shots.find(x => x.id === i.shot); return s ? s.scene + '.' + s.n : 'shot'; };
    const closing = b.items.every(i => i.state !== 'waiting' && i.state !== 'rendering');
    q.innerHTML = '<div class="queue"><div class="qhead"><b>Now making</b> with ' + esc(b.engine_label) + ' — ' + done + ' of ' + b.items.length + ' done' +
      '<span class="grow"></span><button class="btn sm danger" id="mkcancel" type="button">Cancel</button></div>' +
      (closing ? '<div class="hint">Finishing: switching the engine off and checking the real cost…</div>' : '') +
      b.items.map(i => '<div class="qitem ' + i.state + '"><span class="sid">' + name(i) + '</span><span>' +
        (i.state === 'rendering' && i.phase === 'queued' ? 'waiting' :
          {waiting: 'waiting', rendering: 'rendering ' + (i.pct || 0) + '%', done: '✔ done', failed: '✖ failed', cancelled: 'cancelled', skipped: 'not made'}[i.state]) +
        '</span><span class="dim small qmsg">' + esc(i.state === 'failed' ? i.error : i.message || '') + '</span></div>').join('') + '</div>';
    $('#mkcancel').onclick = async function () {
      this.disabled = true;
      const r = await MM.send('POST', '/api/jobs/' + b.job + '/cancel', {});
      MM.toast(r.ok ? 'stopping after the current step…' : '✖ ' + r.error);
    };
  };
})();
