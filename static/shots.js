/* shots.js — step 3 of a project: every storyboard card becomes a video clip.
   This file draws the grid of shot cards (still / clip, status, takes, buttons, per-shot options,
   the exact prompt). The panel above the grid (engine, options, estimate, approval code, queue)
   is in shots_make.js. Data comes from ONE call: GET /api/projects/<id>/shotsview?engine=…
   which is asked again every few seconds while a batch is running. */
'use strict';
(function () {
  const $ = MM.$, $$ = MM.$$, esc = MM.esc;
  let P = null, V = null, engineId = '', timer = null;
  const S = MM.shotsScreen = {};
  S.view = () => V;
  S.base = () => '/api/projects/' + P.id;
  S.engine = id => { if (id !== undefined) engineId = id; return engineId; };
  const sig = x => JSON.stringify(x);

  /* ── loading + polling ── */
  S.load = async function (redraw) {
    if (!P) return;
    const pid = P.id;
    const v = await MM.get(S.base() + '/shotsview?engine=' + encodeURIComponent(engineId)).catch(() => null);
    if (!P || P.id !== pid || !v) return;
    if (!v.ok) return MM.fail(v);
    const first = !V;
    V = v; engineId = v.engine.id;
    if (redraw || first || !$('#clipgrid')) draw(); else sync();
    MM.make.update();
    clearTimeout(timer);
    if (v.batch && v.batch.status === 'running') timer = setTimeout(() => S.load(false), 2500);
  };

  function draw() {
    const root = $('#main');
    if (!V.shots.length) {
      root.innerHTML = '<div class="empty"><span class="em">🎥</span><b>No shots yet.</b><br>Write the script on the <a href="#/p/' + P.id +
        '/story">Story</a> step first — each storyboard card becomes one clip here.</div>';
      return;
    }
    root.innerHTML = '<div class="panel" id="mk"></div><div id="clipgrid" class="clipgrid">' + V.shots.map(cardHtml).join('') + '</div>' +
      '<div id="sheet" class="sheet hide"></div>';
    MM.make.draw($('#mk'));
    $$('.clipcard').forEach(bind);
    sync();
  }

  /* ── one card ── */
  function cardHtml(s) {
    const shape = {'9:16': 'a916', '16:9': 'a169', '1:1': 'a11'}[V.aspect];
    const n = []; for (let i = 1; i <= V.choices.max_takes; i++) n.push({id: i, label: i + (i === 1 ? ' take' : ' takes')});
    const auto = [{id: '', label: 'Project setting'}];
    return '<article class="clipcard" data-shot="' + s.id + '">' +
      '<div class="cliptop"><span class="sid">' + s.scene + '.' + s.n + '</span><span class="small dim">' + s.duration_s + ' s</span>' +
      '<span class="grow"></span><span class="st"></span></div>' +
      '<div class="clipmain' + (V.aspect === '16:9' ? ' wide' : '') + '"><div class="clipmedia ' + shape + '"></div>' +
      '<div class="clipside"><div class="livebox"></div><div class="takes"></div>' +
      '<div class="clipact">' + esc(s.action || 'no action written yet') + '</div>' +
      '<div class="clipbtns"><button type="button" class="btn sm primary" data-act="make">🎬 <span class="mklbl">Make this shot</span></button>' +
      '<span class="tryrow"><select data-f="ntakes" aria-label="How many takes">' + MM.options_html(n.slice(1), 2) + '</select>' +
      '<button type="button" class="btn sm" data-act="try">Try</button></span></div></div></div>' +
      '<details class="more" data-d="opts"><summary>Options for this shot</summary><div class="optgrid">' +
      '<label>How<select data-o="mode">' + MM.options_html(V.choices.modes, s.opts.mode || 'auto') + '</select></label>' +
      '<label>Steps<select data-o="steps">' + MM.options_html(auto.concat(V.choices.steps), s.opts.steps || '') + '</select></label>' +
      '<label>Realism LoRA<select data-o="realism">' + MM.options_html(auto.concat([{id: 'on', label: 'On'}, {id: 'off', label: 'Off'}]),
        s.opts.realism === true ? 'on' : s.opts.realism === false ? 'off' : '') + '</select></label>' +
      '<label>Seed (empty = random)<input type="text" inputmode="numeric" data-o="seed" maxlength="10" value="' + esc(s.opts.seed == null ? '' : s.opts.seed) + '"></label>' +
      '</div><div class="hint planline"></div></details>' +
      '<details class="more" data-d="prompt"><summary>Prompt that will be sent <span class="src badge"></span></summary>' +
      '<div class="hint refs"></div><textarea class="ptext" readonly spellcheck="false"></textarea><div class="hint pnote"></div>' +
      '<div class="row pbtns"><button type="button" class="btn sm" data-act="edit">✏️ Edit</button>' +
      '<button type="button" class="btn sm primary hide" data-act="pin">📌 Pin my text</button>' +
      '<button type="button" class="btn sm hide" data-act="unpin">Unpin</button>' +
      '<button type="button" class="btn sm" data-act="polish">✨ Polish now</button></div></details></article>';
  }

  const find = sid => V.shots.find(s => s.id === sid);
  const short = id => ({'h3-runpod': 'H3', 'ltx-draft': 'LTX', 'h3-fw': 'H3 local'}[id] || id);
  const money = t => (t.cost_usd ? '$' + t.cost_usd.toFixed(2) : 'free');

  function status(s) {
    const b = V.batch, live = s.live;
    if (live) return (live.state === 'waiting' || live.phase === 'queued') ? ['wait', 'waiting'] : ['busy', 'rendering ' + (live.pct || 0) + '%'];
    const bad = b && b.status !== 'running' && b.items.filter(i => i.shot === s.id && i.state === 'failed').pop();
    const newest = s.takes.length ? s.takes[s.takes.length - 1] : null;
    if (bad && !(newest && Date.parse(newest.made) / 1000 > b.started)) return ['bad', 'failed'];
    const chosen = s.takes.find(t => t.id === s.chosen);
    if (chosen) return chosen.stale ? ['warn', 'done · card changed'] : ['ok', 'done'];
    return ['', 'not made'];
  }

  /* bring one card in line with the newest data, touching only what changed (a playing clip keeps playing) */
  function syncCard(el) {
    const s = find(el.dataset.shot);
    if (!s) return;
    const st = status(s), stEl = $('.st', el);
    stEl.className = 'st ' + st[0]; stEl.textContent = st[1];
    const b = V.batch, bad = st[0] === 'bad' && b.items.filter(i => i.shot === s.id && i.state === 'failed').pop();
    $('.livebox', el).innerHTML = s.live && s.live.state === 'rendering' ?
      (s.live.phase === 'queued' ? '' : '<div class="bar"><i style="width:' + (s.live.pct || 0) + '%"></i></div>') + '<div class="hint">' + esc(s.live.message || '') + '</div>' :
      bad ? '<div class="note bad small">' + esc(bad.error || 'failed') + '</div>' : '';
    const chosen = s.takes.find(t => t.id === s.chosen), media = $('.clipmedia', el);
    const msig = chosen ? chosen.url : 'still:' + s.still_url;
    if (media.dataset.sig !== msig) {
      media.dataset.sig = msig;
      media.innerHTML = chosen ? '<video controls playsinline preload="metadata" poster="' + esc(chosen.poster) + '" src="' + esc(chosen.url) + '"></video>' :
        s.still_url ? '<img loading="lazy" alt="Storyboard still" src="' + esc(s.still_url) + '"><span class="tag">still</span>' : '<span class="dim small">no still, no clip yet</span>';
    }
    const strip = $('.takes', el), tsig = sig([s.takes.map(t => [t.id, t.cost_usd, t.stale]), s.chosen]);
    if (strip.dataset.sig !== tsig) {
      strip.dataset.sig = tsig;
      strip.innerHTML = s.takes.map(t => '<button type="button" class="take' + (t.id === s.chosen ? ' on' : '') + '" data-take="' + t.id +
        '" title="' + esc(t.engine_label + ' · seed ' + t.seed + ' · ' + t.made) + '"><b>Take ' + t.n + '</b><span class="eb ' + (t.cost_usd ? 'paid' : 'free') + '">' +
        esc(short(t.engine)) + '</span><span>' + money(t) + '</span>' + (t.stale ? '<span class="old">old card</span>' : '') + '</button>').join('') +
        (chosen ? '<button type="button" class="mini" data-act="deltake" title="Delete the selected take">🗑</button>' : '');
    }
    $('.mklbl', el).textContent = s.takes.length ? 'Redo' : 'Make this shot';
    const busy = !!(V.batch && V.batch.status === 'running');
    $$('[data-act=make],[data-act=try]', el).forEach(x => { x.disabled = busy || !V.engine.ready; });
    const p = s.prompt, box = $('.ptext', el);
    $('.pbtns', el).classList.toggle('hide', !p);
    if (!p) { box.value = V.engine.note || ''; return; }
    if (box.readOnly && box.value !== p.text) { box.value = p.text; if (box.fit) box.fit(); }
    const src = $('.src', el);
    src.textContent = {pinned: '📌 pinned (your text)', polish: '✨ polished', rule: 'rule-based'}[p.source];
    $('[data-act=unpin]', el).classList.toggle('hide', p.source !== 'pinned');
    $('[data-act=polish]', el).classList.toggle('hide', V.engine.prompt_style !== 'h3_structured' || p.source === 'pinned');
    $('.pnote', el).textContent = (p.problems.length ? '⚠ ' + p.problems.join('; ') + '. ' : '') + (p.note || '');
    const plan = s.plan || {};
    $('.refs', el).textContent = plan.mode ? ({reference: 'Reference mode', first: 'First-frame mode', text: 'Text only'}[plan.mode] || plan.mode) +
      (plan.refs && plan.refs.length ? ' — sends: ' + plan.refs.join(', ') : ' — sends no pictures') : '';
    $('.planline', el).textContent = plan.mode ? 'Will render ' + plan.size[0] + '×' + plan.size[1] + ', ' + plan.seconds + ' s, ' + plan.steps + ' steps.' : '';
  }
  function sync() { $$('.clipcard').forEach(syncCard); }

  /* ── card buttons ── */
  async function act(el, what, btn) {
    const sid = el.dataset.shot, s = find(sid), url = S.base() + '/shots/' + sid;
    if (what === 'make') return MM.make.request([sid], 1);
    if (what === 'try') return MM.make.request([sid], +$('[data-f=ntakes]', el).value);
    if (what === 'deltake') {
      const t = s.takes.find(x => x.id === s.chosen);
      if (!t || !confirm('Delete take ' + t.n + ' of this shot? The clip file is removed.')) return;
      const r = await MM.send('DELETE', url + '/takes/' + t.id);
      return r.ok ? S.load(false) : MM.fail(r);
    }
    const box = $('.ptext', el);
    if (what === 'edit') {
      box.readOnly = false; box.focus();
      $('[data-act=pin]', el).classList.remove('hide'); btn.classList.add('hide');
      return MM.toast('Change the text, then tap 📌 Pin my text. A pinned prompt is sent exactly as written.', 5000);
    }
    if (what === 'pin' || what === 'unpin') {
      const r = await MM.send('PUT', url + '/prompt', {engine: engineId, text: what === 'pin' ? box.value : ''});
      if (!r.ok) return MM.fail(r);
      box.readOnly = true;
      $('[data-act=pin]', el).classList.add('hide'); $('[data-act=edit]', el).classList.remove('hide');
      MM.toast(what === 'pin' ? '📌 pinned — this exact text will be sent' : 'unpinned — back to the automatic prompt');
      return S.load(false);
    }
    if (what === 'polish') {
      btn.disabled = true; btn.textContent = '✨ polishing…';
      const r = await MM.send('POST', url + '/polish', {engine: engineId});
      btn.disabled = false; btn.textContent = '✨ Polish now';
      if (!r.ok) return MM.fail(r);
      box.readOnly = false; box.value = r.text; if (box.fit) box.fit();
      $('[data-act=pin]', el).classList.remove('hide'); $('[data-act=edit]', el).classList.add('hide');
      MM.toast('✨ polished — read it, change it if you like, then 📌 Pin my text to use exactly this', 6000);
    }
  }

  async function saveOpts(el) {
    const v = o => $('[data-o=' + o + ']', el).value;
    const body = {mode: v('mode'), steps: v('steps') === 'auto' ? 'auto' : v('steps') ? +v('steps') : null, seed: v('seed').trim() || null,
      realism: v('realism') === 'on' ? true : v('realism') === 'off' ? false : null};
    const r = await MM.send('PUT', S.base() + '/shots/' + el.dataset.shot + '/opts', body);
    if (!r.ok) return MM.fail(r);
    S.load(false);
  }

  function bind(el) {
    MM.autogrow($('.ptext', el));
    el.addEventListener('click', ev => {
      const take = ev.target.closest('.take');
      if (take) return choose(el, take.dataset.take);
      const b = ev.target.closest('[data-act]');
      if (b) act(el, b.dataset.act, b);
    });
    $$('[data-o]', el).forEach(x => x.addEventListener('change', () => saveOpts(el)));
    $('[data-d=prompt]', el).addEventListener('toggle', () => { const b = $('.ptext', el); if (b.fit) b.fit(); });
  }

  async function choose(el, tid) {
    const s = find(el.dataset.shot);
    if (s.chosen === tid) return;
    s.chosen = tid; syncCard(el);                           // switch at once, then tell the server
    const v = $('video', el); if (v) v.play().catch(() => {});
    const r = await MM.send('POST', S.base() + '/shots/' + s.id + '/takes/' + tid + '/choose', {});
    if (!r.ok) { MM.fail(r); S.load(false); }
  }

  MM.screens.shots = {
    async show(root, project) {
      P = project; V = null; engineId = '';
      root.innerHTML = '<div class="loading">Loading the shots…</div>';
      await S.load(true);
    },
    async leave() { clearTimeout(timer); P = null; }
  };
})();
