/* export.js — step 5 of a project: render the finished movie and hand it on.
   One call draws the screen: GET /api/projects/<id>/exports  (finished movies, packages, presets,
   the timeline's length, the running jobs). Buttons:
     🎬 Render          POST …/movie/render {"preset"}            (job "render", polled with MM.watch_jobs)
     ⬇ Download         the file itself with ?dl=1
     📚 Studio library  POST …/exports/<name>/studio
     ✈️ Telegram        POST …/exports/<name>/telegram            (asks first; job "send")
     📦 Editor package  POST …/package                             (job "package"; FCPXML + OTIO + media)
     🗑 Delete          DELETE …/exports/<name>                                                        */
'use strict';
(function () {
  const $ = MM.$, esc = MM.esc;
  let P = null, D = null, root = null, preset = MM.store('mm_preset') || 'standard', seen = {};
  const base = () => '/api/projects/' + P.id;
  const mb = n => (n / 1048576 >= 10 ? Math.round(n / 1048576) : (n / 1048576).toFixed(1)) + ' MB';
  const clock = s => Math.floor(s / 60) + ':' + String(Math.round(s) % 60).padStart(2, '0');

  async function load() {
    const pid = P.id, d = await MM.get(base() + '/exports').catch(() => null);
    if (!P || P.id !== pid) return;
    if (!d || !d.ok) return MM.fail(d);
    D = d;
    draw();
  }

  function movie(x) {
    const loud = x.loudness_lufs == null ? '' : ' · ' + x.loudness_lufs.toFixed(1) + ' LUFS';
    return '<div class="excard" data-name="' + x.name + '"><video controls playsinline preload="metadata" src="' + esc(x.url) + '"></video>' +
      '<div><b>' + esc((x.label || x.preset).split(' (')[0]) + '</b> <span class="facts">' + x.width + '×' + x.height + ' · ' + clock(x.seconds) + ' · ' + mb(x.bytes) + loud + '</span>' +
      '<div class="facts">made ' + esc((x.made || '').replace('T', ' ')) + ' in ' + MM.secs(x.render_s) + (x.burn_subtitles ? ' · subtitles burned in' : '') + '</div></div>' +
      '<div class="row"><a class="btn sm primary" href="' + esc(x.url) + '&dl=1" download>⬇ Download</a>' +
      '<a class="btn sm" href="' + esc(x.srt_url) + '&dl=1" download>⬇ Subtitles (.srt)</a></div>' +
      '<div class="row"><button type="button" class="btn sm" data-act="studio">📚 Add to the Studio library</button>' +
      '<button type="button" class="btn sm" data-act="telegram">✈️ Send to Telegram</button>' +
      '<button type="button" class="btn sm" data-act="delete" title="Delete this export">🗑</button></div></div>';
  }

  function draw() {
    const t = D.timeline, empty = !t.pieces;
    root.innerHTML = '<div class="panel" id="exrender"><div class="head"><h2>🎬 Render the movie</h2></div>' +
      (empty ? '<div class="note warn">The timeline is empty. Open <a href="#/p/' + P.id + '/edit">Edit</a> and tap <b>Build from storyboard</b> first.</div>' :
        '<div class="small">' + clock(t.seconds) + ' long · ' + t.clips + ' clip' + (t.clips === 1 ? '' : 's') + ' · ' + t.cues + ' subtitle lines' +
        (t.burn ? ' (burned into the picture)' : ' (as a separate .srt file)') + '</div>' +
        (t.placeholders ? '<div class="note warn small" style="margin-top:.5rem"><b>' + t.placeholders + ' shot' + (t.placeholders === 1 ? ' has' : 's have') +
          ' no clip yet</b> — the storyboard still is shown instead. Fine for a first look; make the shots before the final render.</div>' : '') +
        '<div class="presets">' + D.presets.map(p => '<button type="button" class="preset' + (p.id === preset ? ' on' : '') + '" data-preset="' + p.id + '"><b>' +
          esc(p.label.split(' (')[0]) + '</b><span>' + p.size[0] + '×' + p.size[1] + ' · ' + esc((p.label.split(' (')[1] || '').replace(')', '')) + '</span></button>').join('') + '</div>' +
        '<div class="row"><button type="button" class="btn primary" data-act="render">🎬 Render movie</button>' +
        '<span class="hint" style="margin:0">H.264 + AAC MP4, 24 fps, loudness set to about −14 LUFS. The machine stays usable while it renders.</span></div>') +
      '<div id="exjob"></div></div>' +
      '<div class="panel"><h2>Finished movies</h2>' + (D.items.length ? '<div class="exgrid">' + D.items.map(movie).join('') + '</div>' :
        '<div class="empty">Nothing rendered yet.</div>') + '</div>' +
      '<div class="panel" id="expack"><h2>📦 Editor package for Final Cut Pro / DaVinci Resolve</h2>' +
      '<p class="small dim">One zip for the Mac: the chosen takes (original files), the music, the timeline as <b>.fcpxml</b> (Final Cut Pro) and <b>.otio</b> (DaVinci Resolve), ' +
      'the subtitles and a README that says how to open it. Clips, trims, crossfades, music and titles carry over; fades and ducking do not.</p>' +
      '<div class="note small">Checked against Apple\'s FCPXML rules by a program, but <b>not yet opened in a real Final Cut Pro</b>. If the import fails, switch the version below and try again.</div>' +
      '<div class="row" style="margin-top:.6rem"><label class="small dim">FCPXML version <select id="exver">' + MM.options_html([{id: '1.10', label: '1.10 (Final Cut 10.6+, Resolve 18+)'},
        {id: '1.9', label: '1.9 (older Final Cut)'}], D.fcpxml_version || '1.10') + '</select></label>' +
      '<button type="button" class="btn" data-act="package"' + (t.clips ? '' : ' disabled') + '>📦 Make editor package</button></div><div id="expkjob"></div>' +
      D.packages.map(p => '<div class="pkrow" data-name="' + p.name + '"><span class="grow small">' + esc(p.name) + ' · ' + mb(p.bytes) + '</span>' +
        '<a class="btn sm primary" href="' + esc(p.url) + '" download>⬇ Download zip</a><button type="button" class="btn sm" data-act="delete">🗑</button></div>').join('') + '</div>';
    jobs(D.jobs, true);
  }

  /* progress of the running jobs; when one finishes, the list is loaded again */
  function bar(j, label, cancel) {
    return '<div class="jobbox"><div class="row"><b class="small">' + label + ' — ' + esc(j.phase) + '</b><span class="grow"></span><span class="small dim">' + esc(j.message || '') + ' · ' + MM.secs(j.elapsed) + '</span>' +
      (cancel ? '<button type="button" class="btn sm" data-act="cancel" data-job="' + j.id + '">Cancel</button>' : '') + '</div><div class="bar"><i style="width:' + j.pct + '%"></i></div></div>';
  }
  function jobs(all, quiet) {
    if (!root || !$('#exjob')) return;
    const r = all.render, p = all.package, s = all.send;
    $('#exjob').innerHTML = r && r.status === 'running' ? bar(r, 'Rendering', true) :
      r && (r.status === 'error' || r.status === 'interrupted') && !seen[r.id] ? '<div class="note bad small">The last render stopped: ' + esc(r.error || r.status) + '</div>' : '';
    $('#expkjob').innerHTML = p && p.status === 'running' ? bar(p, 'Packing', true) :
      p && p.status === 'error' ? '<div class="note bad small">The package was not made: ' + esc(p.error) + '</div>' : '';
    const rb = $('[data-act=render]'); if (rb) rb.disabled = !!(r && r.status === 'running');
    let again = false;
    [r, p, s].forEach(j => {
      if (!j || j.status === 'running' || seen[j.id]) return;
      seen[j.id] = 1;
      if (quiet) return;
      again = true;
      if (j.kind === 'send') MM.toast(j.status === 'done' ? '✈️ sent to Telegram' : '✖ not sent: ' + (j.error || j.status), 7000);
      else if (j.status === 'done') MM.toast(j.kind === 'render' ? '🎬 the movie is ready' : '📦 the package is ready');
      else if (j.status === 'cancelled') MM.toast('stopped');
    });
    if (again) load();
  }
  const watch = () => MM.watch_jobs(P.id, j => jobs(j, false));

  async function act(a, b) {
    const card = b.closest('[data-name]'), name = card && card.dataset.name;
    if (a === 'render') {
      const r = await MM.send('POST', base() + '/movie/render', {preset});
      if (!r.ok) return MM.fail(r);
      return watch();
    }
    if (a === 'cancel') { await MM.send('POST', '/api/jobs/' + b.dataset.job + '/cancel', {}); return watch(); }
    if (a === 'package') {
      const set = await MM.send('POST', base() + '/timeline', {op: 'settings', fcpxml_version: $('#exver').value});
      if (!set.ok) return MM.fail(set);
      const r = await MM.send('POST', base() + '/package', {});
      if (!r.ok) return MM.fail(r);
      return watch();
    }
    if (a === 'delete') {
      if (!confirm('Delete ' + name + '? The file is removed from this app (copies you already downloaded or sent stay).')) return null;
      const r = await MM.send('DELETE', base() + '/exports/' + name);
      return r.ok ? load() : MM.fail(r);
    }
    if (a === 'studio') {
      b.disabled = true;
      const r = await MM.send('POST', base() + '/exports/' + name + '/studio', {});
      b.disabled = false;
      return r.ok ? MM.toast('📚 added to the Studio library', 5000) : MM.fail(r);
    }
    if (a === 'telegram') {
      const x = D.items.find(i => i.name === name);
      if (!confirm('Send this movie (' + mb(x.bytes) + ') to your Telegram through the Telegram bot?' +
        (x.bytes > 49 * 1048576 ? '\n\nIt is over Telegram\'s 50 MB limit, so a smaller copy is made and sent.' : ''))) return null;
      const r = await MM.send('POST', base() + '/exports/' + name + '/telegram', {});
      if (!r.ok) return MM.fail(r);
      MM.toast('✈️ sending…', 4000);
      return watch();
    }
    return null;
  }

  MM.screens.export = {
    async show(r, project) {
      root = r; P = project; D = null; seen = {};
      root.innerHTML = '<div class="loading">Loading…</div>';
      root.onclick = ev => {
        const pr = ev.target.closest('[data-preset]');
        if (pr) { preset = pr.dataset.preset; MM.store('mm_preset', preset); MM.$$('.preset', root).forEach(x => x.classList.toggle('on', x === pr)); return; }
        const b = ev.target.closest('[data-act]');
        if (b) act(b.dataset.act, b);
      };
      await load();
      watch();
    },
    async leave() { if (root) root.onclick = null; P = null; root = null; }
  };
})();
