/* storyboard.js — step 2 of a project: the scenes with their shot cards, the totals line
   (shots, seconds, cost/time estimate) and the preview stills queue.
   The cards themselves (drawing + editing one shot) are in cards.js. */
'use strict';
(function () {
  const $ = MM.$, $$ = MM.$$, esc = MM.esc;
  let P = null, CAST = [], sceneSavers = {}, lastStills = '';
  const B = MM.board = {};

  B.cast = () => CAST.filter(c => P.cast.includes(c.id));
  B.project = () => P;

  /* ── header: totals + estimate + stills ── */
  function header() {
    const t = P.totals, o = MM.options.project;
    const eng = o.engines.shots.find(e => e.id === P.engines.shots) || o.engines.shots[0];
    const est = t.estimates[eng.id] || {};
    const off = Math.abs(t.seconds - P.target_s) > Math.max(5, P.target_s * 0.15);
    const missing = t.shots - t.stills;
    return '<div class="totals"><span class="stat"><b>' + t.scenes + '</b> scene' + (t.scenes === 1 ? '' : 's') + '</span>' +
      '<span class="stat"><b>' + t.shots + '</b> shots</span>' +
      '<span class="stat"' + (off ? ' style="border-color:var(--warn)"' : '') + '><b>' + MM.secs(t.seconds) + '</b> of ' + MM.secs(P.target_s) + ' target</span>' +
      '<span class="stat"><b>' + t.stills + '</b>/' + t.shots + ' stills</span></div>' +
      '<div class="hint">Estimate for the Shots step with ' + esc(eng.label) + ': ' +
      (est.usd ? 'about <b>$' + est.usd.toFixed(2) + '</b>' : 'free') + ' · ' +
      (est.render_s ? 'about ' + MM.secs(est.render_s) + ' of rendering' : 'render time not measured yet') + '. This is only an estimate.</div>' +
      '<div class="row" style="margin-top:.6rem"><button class="btn primary" id="bstills" type="button"' + (missing ? '' : ' disabled') + '>🖼 Make preview stills' +
      (missing ? ' (' + missing + ' missing)' : ' — all done') + '</button>' +
      '<button class="btn" id="bscene" type="button">＋ Scene</button></div><div class="jobbox" id="bjob"></div>';
  }
  B.header = function () {
    const h = $('#bhead');
    if (!h) return;
    h.innerHTML = header();
    $('#bstills').onclick = () => B.stills('missing');
    $('#bscene').onclick = () => B.op('POST', '/scenes', {});
    showStillsJob(MM.jobs);
  };

  /* ── scenes ── */
  function sceneHtml(sc) {
    const ai = (f, id) => MM.ai_buttons({scope: 'project', field: f, target: id, scene: sc.id});
    return '<section class="scene" data-scene="' + sc.id + '"><div class="scenehead"><span class="sn">Scene ' + sc.n + '</span>' +
      '<input type="text" class="heading" id="sh_' + sc.id + '" data-f="heading" maxlength="80" value="' + esc(sc.heading) + '" placeholder="INT. PLACE - TIME">' +
      MM.ai_buttons({scope: 'project', field: 'heading', target: 'sh_' + sc.id, scene: sc.id}) +
      '<span class="small dim cnt">' + sc.shots.length + ' shots · ' + sc.shots.reduce((a, s) => a + s.duration_s, 0) + ' s</span>' +
      '<button class="mini" data-sact="del" type="button" title="Delete this scene">🗑</button></div>' +
      '<details class="scenemeta"' + (window.innerWidth >= 900 ? ' open' : '') + '><summary>📍 ' + esc(sc.location || 'no location yet') +
      (sc.time_of_day ? ' · ' + esc(sc.time_of_day) : '') + '</summary><div class="loc"><div><label class="lbl" for="sl_' + sc.id + '">Location (same words for every shot)' + ai('location', 'sl_' + sc.id) + '</label>' +
      '<input type="text" id="sl_' + sc.id + '" data-f="location" maxlength="200" value="' + esc(sc.location) + '"></div>' +
      '<div><label class="lbl" for="st_' + sc.id + '">Time of day' + ai('time_of_day', 'st_' + sc.id) + '</label>' +
      '<input type="text" id="st_' + sc.id + '" data-f="time_of_day" maxlength="40" value="' + esc(sc.time_of_day) + '"></div></div>' +
      '<label class="lbl" for="ss_' + sc.id + '">What happens' + ai('summary', 'ss_' + sc.id) + '</label>' +
      '<input type="text" id="ss_' + sc.id + '" data-f="summary" maxlength="300" value="' + esc(sc.summary) + '">' +
      '<label class="lbl" for="sw_' + sc.id + '">Wardrobe in this scene (optional)' + ai('wardrobe', 'sw_' + sc.id) + '</label>' +
      '<input type="text" id="sw_' + sc.id + '" data-f="wardrobe" maxlength="200" value="' + esc(sc.wardrobe || '') +
      '" placeholder="e.g. loose grey jacket — or  Alex: jacket; Sam: navy suit"></details>' +
      '<div class="shots">' + sc.shots.map(s => MM.cards.html(sc, s)).join('') +
      '<button class="btn" data-sact="add" type="button" style="align-self:start">＋ Add shot</button></div></section>';
  }

  B.render = function () {
    const root = $('#main'), y = window.scrollY;
    if (!P.scenes.length) {
      root.innerHTML = '<div class="empty"><span class="em">🎞</span><b>No storyboard yet.</b><br>Go to <a href="#/p/' + P.id + '/story">Story</a>, ' +
        'tell the story and tap <b>Write script</b> — or build it by hand:<br><br><button class="btn" id="bfirst" type="button">＋ Add the first scene</button></div>';
      $('#bfirst').onclick = () => B.op('POST', '/scenes', {});
      return;
    }
    root.innerHTML = '<div class="panel" id="bhead"></div>' + P.scenes.map(sceneHtml).join('');
    B.header();
    $$('.scene').forEach(el => {
      const scid = el.dataset.scene;
      $$('.scenehead input, .scenemeta input', el).forEach(inp => {
        inp.addEventListener('input', () => sceneSaver(scid)());
        inp.addEventListener('change', () => { sceneSaver(scid)(); sceneSaver(scid).flush(); });
      });
      $('[data-sact=add]', el).onclick = () => B.op('POST', '/shots', {scene: scid});
      $('[data-sact=del]', el).onclick = () => {
        if (confirm('Delete this whole scene with its ' + $$('.shot', el).length + ' shots?')) B.op('DELETE', '/scenes/' + scid);
      };
    });
    MM.cards.bind(root);
    window.scrollTo(0, y);
  };

  function sceneSaver(scid) {
    return sceneSavers[scid] || (sceneSavers[scid] = MM.debounce(async function () {
      const el = $('.scene[data-scene="' + scid + '"]');
      if (!el) return;
      const body = {};
      $$('.scenehead input, .scenemeta input', el).forEach(i => body[i.dataset.f] = i.value);
      const r = await MM.send('PUT', '/api/projects/' + P.id + '/scenes/' + scid, body);
      if (!r.ok) return MM.fail(r);
      B.adopt(r.project);
    }, 800));
  }

  /* take a fresh project from the server without redrawing the cards being typed in */
  B.adopt = function (project) {
    P = MM.project = project;
    B.header();
    MM.cards.sync();
  };

  /* structural change (add / delete / move / duplicate …): save pending edits, call, redraw */
  B.op = async function (method, path, body) {
    await B.flush();
    const r = await MM.send(method, '/api/projects/' + P.id + path, body);
    if (!r.ok) { MM.fail(r); return false; }
    P = MM.project = r.project;
    B.render();
    return true;
  };
  B.flush = async function () {
    await Promise.all(Object.values(sceneSavers).map(s => s.flush()).concat(MM.cards.flush()));
  };

  /* ── preview stills ── */
  B.stills = async function (shots) {
    await B.flush();
    const r = await MM.send('POST', '/api/projects/' + P.id + '/stills', {shots});
    if (!r.ok) return MM.fail(r);
    if (r.job.already) return MM.toast('stills are already being made — wait for them or tap Cancel', 4500);
    MM.toast('🖼 making ' + (shots === 'missing' ? 'the missing stills' : 'a new still') + ' — about 30 s each', 3500);
    lastStills = r.job.id + 'running';
    MM.watch_jobs(P.id, onJobs);
  };
  function showStillsJob(jobs) {
    const j = jobs.stills, box = $('#bjob'), btn = $('#bstills');
    if (!box) return;
    if (!j || j.status !== 'running') { box.innerHTML = ''; return; }
    btn.disabled = true;
    box.innerHTML = '<div class="phase">' + esc(j.phase) + ' <span class="small dim">' + esc(j.message || '') + '</span></div>' +
      '<div class="bar"><i style="width:' + j.pct + '%"></i></div>' +
      '<button class="btn sm" id="bcancel" type="button" style="margin-top:.5rem">Cancel</button>';
    $('#bcancel').onclick = () => MM.send('POST', '/api/jobs/' + j.id + '/cancel', {});
  }
  async function onJobs(jobs) {
    const j = jobs.stills;
    const r = await MM.get('/api/projects/' + P.id).catch(() => null);      // new stills show up as they finish
    if (r && r.ok && $('#bhead')) B.adopt(r.project);
    showStillsJob(jobs);
    if (j && j.status !== 'running' && lastStills === j.id + 'running') {
      const res = j.result || {};
      if (j.status === 'error') MM.toast('✖ stills stopped: ' + j.error, 6000);
      else if ((res.failed || []).length) MM.toast('✖ ' + res.failed.length + ' still(s) failed: ' + res.failed[0].error, 6000);
      else MM.toast(res.cancelled ? 'stopped' : '✔ stills ready');
    }
    if (j) lastStills = j.id + j.status;
  }

  MM.screens.storyboard = {
    async show(root, project) {
      P = project; sceneSavers = {};
      CAST = ((await MM.get('/api/cast').catch(() => ({}))).items) || [];
      B.render();
      const j = MM.jobs.stills;
      lastStills = j ? j.id + j.status : '';
      if (j && j.status === 'running') MM.watch_jobs(P.id, onJobs);
    },
    async leave() { await B.flush(); }
  };
})();
