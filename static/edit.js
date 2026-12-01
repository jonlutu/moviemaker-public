/* edit.js — step 4 of a project: the editor. This file holds the shared state and the frame of
   the screen; three helpers draw the parts:
     edit_player.js     the preview player (plays the trimmed clips back to back, music mixed in the browser)
     edit_timeline.js   the timeline for wide screens (ruler, tracks, drag to trim / reorder / move)
     edit_inspector.js  the property panel of the selected thing, and the "add music / titles" tools
   On a phone the timeline is replaced by a list of rows (drawn here) with the same properties inline.

   All data comes from GET /api/projects/<id>/timeline and every change is ONE call:
     POST /api/projects/<id>/timeline  {"op": "...", ...}   (see lib/timeline_ops.py for the list)
   The answer is the whole new view, so the screen never guesses. One op = one Undo step. */
'use strict';
(function () {
  const $ = MM.$, $$ = MM.$$, esc = MM.esc;
  const E = MM.edit = {P: null, V: null, sel: null, t: 0, zoom: 40};
  let busy = false, root = null;

  E.url = () => '/api/projects/' + E.P.id + '/timeline';
  E.fmt = function (s) {                       // 3.5 -> "0:03.12" (minutes:seconds.frames)
    const f = Math.round((s || 0) * 24);
    return Math.floor(f / 1440) + ':' + String(Math.floor(f / 24) % 60).padStart(2, '0') + '.' + String(f % 24).padStart(2, '0');
  };
  E.secs = s => (Math.round(s * 100) / 100) + ' s';
  E.clip = id => E.V.timeline.video.find(c => c.id === id);
  E.music = id => E.V.timeline.music.find(m => m.id === id);
  E.title = id => E.V.timeline.titles.find(t => t.id === id);
  E.seg = id => E.V.segments.find(s => s.id === id);
  E.wide = () => window.matchMedia('(min-width: 900px)').matches;

  /* ── talking to the server ── */
  E.adopt = function (v) {
    E.V = v;
    if (E.sel && !(E.sel.type === 'clip' ? E.clip(E.sel.id) : E.sel.type === 'music' ? E.music(E.sel.id) : E.title(E.sel.id))) E.sel = null;
    E.t = Math.min(E.t, v.total_s);
    if (root && !$('.ed', root)) frame();          // the player must exist before it is given the new data
    MM.player.load();
    E.redraw();
  };
  E.load = async function () {
    const pid = E.P.id;
    const v = await MM.get(E.url()).catch(() => null);
    if (!E.P || E.P.id !== pid) return;
    if (!v || !v.ok) return MM.fail(v);
    E.adopt(v);
  };
  E.op = async function (body) {
    if (busy) return null;
    busy = true;
    const r = await MM.send('POST', E.url(), body);
    busy = false;
    if (!E.P) return null;
    if (!r.ok) { MM.fail(r); E.redraw(); return null; }
    E.adopt(r);
    return r;
  };

  /* ── selection, time ── */
  E.select = function (type, id) {
    E.sel = type ? {type, id} : null;
    E.redraw();
    if (!E.wide() && type) { const row = $('.lrow.sel', root); if (row) row.scrollIntoView({block: 'nearest'}); }
  };
  E.setTime = function (t, fromPlayer) {        // moves the playhead everywhere; the player calls this while playing
    E.t = Math.max(0, Math.min(E.V.total_s, t));
    if (!fromPlayer) MM.player.seek(E.t);
    MM.timeline.playhead();
    const sc = $('#edscrub'); if (sc && document.activeElement !== sc) sc.value = E.t;
    const tm = $('#edtime'); if (tm) tm.textContent = E.fmt(E.t) + ' / ' + E.fmt(E.V.total_s);
  };

  /* ── actions shared by buttons and keys ── */
  E.split = () => E.op({op: 'split', t: E.t});
  E.remove = function () {
    const s = E.sel;
    if (!s) return MM.toast('tap a clip, a song or a title first');
    return E.op({op: s.type === 'clip' ? 'remove' : s.type === 'music' ? 'music_remove' : 'title_remove', id: s.id});
  };
  E.nudge = function (id, dir) {                // move a clip one place earlier (-1) or later (+1)
    const i = E.V.timeline.video.findIndex(c => c.id === id);
    if (i + dir < 0 || i + dir >= E.V.timeline.video.length) return;
    return E.op({op: 'move', id, index: i + dir});
  };
  E.build = function (reset) {
    if (reset && !confirm('Start the timeline again from the storyboard? Your trims and the clip order are reset (Undo brings them back).')) return;
    return E.op({op: 'build', reset: !!reset});
  };

  /* ── the frame of the screen ── */
  function frame() {
    const shape = {'9:16': 'a916', '16:9': 'a169', '1:1': 'a11'}[E.V.aspect];
    root.innerHTML = '<div class="ed"><div class="edtop"><div class="edplayer"><div class="stage ' + shape + '" id="edstage"></div>' +
      '<div class="transport"><button type="button" class="btn sm primary" data-act="play" id="edplay" title="Play / pause (space)">▶</button>' +
      '<input type="range" id="edscrub" min="0" step="0.0416667" value="0" aria-label="Position in the movie">' +
      '<span class="small dim" id="edtime"></span></div>' +
      '<div class="approx">Preview is approximate (cuts for fades, rough sound mix) — <b>Export renders the real thing.</b></div>' +
      '<div class="edbar"><button type="button" class="btn sm" data-act="undo" title="Undo (Ctrl/Cmd+Z)">↶ Undo</button>' +
      '<button type="button" class="btn sm" data-act="redo" title="Redo (Shift+Ctrl/Cmd+Z)">↷ Redo</button>' +
      '<button type="button" class="btn sm" data-act="split" title="Cut the clip under the playhead in two (S)">✂ Split</button>' +
      '<button type="button" class="btn sm" data-act="remove" title="Remove what is selected (Delete)">🗑 Remove</button>' +
      '<button type="button" class="btn sm" data-act="build" title="Bring new shots and new takes from the storyboard; your trims stay">🧱 Build from storyboard</button>' +
      '<button type="button" class="btn sm" data-act="proxy" id="edproxy" title="Render a small, rough copy with the real renderer">⚡ Quick render preview</button>' +
      '<span class="grow"></span><label class="zoom small dim">Zoom <input type="range" id="edzoom" min="8" max="160" value="40"></label></div></div>' +
      '<aside class="edinsp panel" id="edinsp"></aside></div>' +
      '<div class="edtl" id="edtl"></div><div class="edlist" id="edlist"></div>' +
      '<div class="panel edgen" id="edgen"></div><div id="edsheet" class="sheet hide"></div></div>';
    MM.player.mount($('#edstage'));
    root.querySelector('.ed').addEventListener('click', onClick);
    $('#edscrub').addEventListener('input', ev => E.setTime(+ev.target.value));
    $('#edzoom').addEventListener('input', ev => { E.zoom = +ev.target.value; MM.timeline.draw(); });
    MM.inspector.bind(root.querySelector('.ed'));
  }

  E.redraw = function () {
    if (!root || !E.V) return;
    if (!$('.ed', root)) frame();
    const v = E.V, empty = !v.timeline.video.length;
    $('#edscrub').max = v.total_s;
    $('[data-act=undo]', root).disabled = !v.can.undo;
    $('[data-act=redo]', root).disabled = !v.can.redo;
    const b = $('[data-act=build]', root);
    b.classList.toggle('primary', empty || v.story.new > 0);
    b.textContent = '🧱 Build from storyboard' + (v.story.new ? ' (' + v.story.new + ' new)' : '');
    MM.timeline.draw();
    drawList();
    const insp = $('#edinsp');
    insp.innerHTML = E.sel ? MM.inspector.html(E.sel) : MM.inspector.general();
    $('#edgen').innerHTML = MM.inspector.general();
    MM.inspector.after(root);
    E.setTime(E.t, true);
    MM.player.seek(E.t);
  };

  /* ── phone: the timeline as a list of rows; the selected row shows its properties ── */
  function row(type, id, thumb, title, sub, extra) {
    const on = E.sel && E.sel.type === type && E.sel.id === id;
    return '<div class="lrow' + (on ? ' sel' : '') + '" data-row="' + type + '" data-id="' + id + '"><div class="lhead">' +
      (thumb ? '<img class="lthumb" loading="lazy" alt="" src="' + esc(thumb) + '">' : '<span class="lthumb ico">' + (type === 'music' ? '🎵' : type === 'clip' ? '🎞' : '🔤') + '</span>') +
      '<div class="ltxt"><b>' + esc(title) + '</b><span class="small dim">' + esc(sub) + '</span></div>' + (extra || '') + '</div>' +
      (on ? '<div class="lbody">' + MM.inspector.html(E.sel) + '</div>' : '') + '</div>';
  }
  function drawList() {
    const v = E.V, tl = v.timeline;
    if (!tl.video.length) {
      $('#edlist').innerHTML = '<div class="empty"><span class="em">✂️</span><br><b>The timeline is empty.</b><br>Tap <b>🧱 Build from storyboard</b>: every shot is put in story order — ' +
        'finished clips as they are, shots without a clip as their storyboard still, so you can watch the movie take shape.<br>' +
        '<span class="small">' + v.story.shots + ' shots · ' + v.story.with_clip + ' with a clip</span></div>';
      return;
    }
    const moves = id => '<span class="lmove"><button type="button" class="mini" data-act="up" data-id="' + id + '" title="Earlier" aria-label="Move earlier">▲</button>' +
      '<button type="button" class="mini" data-act="down" data-id="' + id + '" title="Later" aria-label="Move later">▼</button></span>';
    const clips = v.segments.filter(s => s.kind !== 'card').map(s => row('clip', s.id, s.poster || s.still,
      'Shot ' + s.label + (s.kind === 'placeholder' ? ' · not made yet' : ''),
      E.secs(s.len_s) + ' · starts ' + E.fmt(s.start_s) + (s.join !== 'cut' ? ' · ' + (s.join === 'dip' ? 'dip to black' : 'crossfade') : ''), moves(s.id))).join('');
    const titles = tl.titles.map(t => row('title', t.id, '', {opening: 'Opening card', end: 'End card', overlay: 'Text'}[t.kind] + ': ' + t.text.split('\n')[0],
      E.secs(t.duration_s) + (t.kind === 'overlay' ? ' · at ' + E.fmt(t.start_s) : ''))).join('');
    const music = tl.music.map(m => row('music', m.id, '', m.name, E.secs(m.out_s - m.in_s) + ' · starts ' + E.fmt(m.start_s) + (m.duck ? ' · ducks' : ''))).join('');
    $('#edlist').innerHTML = '<h3>Clips (' + tl.video.length + ') · ' + E.fmt(v.total_s) + '</h3>' + clips +
      (titles ? '<h3>Titles</h3>' + titles : '') + (music ? '<h3>Music</h3>' + music : '');
  }

  /* ── clicks ── */
  function onClick(ev) {
    const b = ev.target.closest('[data-act]');
    if (b) {
      const a = b.dataset.act;
      if (a === 'play') return MM.player.toggle();
      if (a === 'undo' || a === 'redo') return E.op({op: a});
      if (a === 'split') return E.split();
      if (a === 'remove') return E.remove();
      if (a === 'build') return E.build(false);
      if (a === 'rebuild') return E.build(true);
      if (a === 'up' || a === 'down') return E.nudge(b.dataset.id, a === 'up' ? -1 : 1);
      if (a === 'proxy') return MM.inspector.proxy();
      return MM.inspector.act(a, b);
    }
    const r = ev.target.closest('.lhead');
    if (r) {
      const rowEl = r.parentNode, on = E.sel && E.sel.id === rowEl.dataset.id;
      const s = E.seg(rowEl.dataset.id);
      if (s && !on) E.setTime(s.start_s);
      E.select(on ? null : rowEl.dataset.row, rowEl.dataset.id);
    }
  }

  /* ── keyboard (wide screens) ── */
  function onKey(ev) {
    if (!E.V || /^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName) && ev.target.type !== 'range') return;
    const k = ev.key, mod = ev.ctrlKey || ev.metaKey;
    let hit = true;
    if (mod && k.toLowerCase() === 'z') E.op({op: ev.shiftKey ? 'redo' : 'undo'});
    else if (mod && k.toLowerCase() === 'y') E.op({op: 'redo'});
    else if (mod || ev.altKey) hit = false;
    else if (k === ' ' || k.toLowerCase() === 'k') MM.player.toggle();
    else if (k === 'ArrowLeft') { MM.player.pause(); E.setTime(E.t - (ev.shiftKey ? 1 : 1 / 24)); }
    else if (k === 'ArrowRight') { MM.player.pause(); E.setTime(E.t + (ev.shiftKey ? 1 : 1 / 24)); }
    else if (k.toLowerCase() === 'j') E.setTime(E.t - 2);
    else if (k.toLowerCase() === 'l') MM.player.play();
    else if (k.toLowerCase() === 's') E.split();
    else if (k === 'Home') E.setTime(0);
    else if (k === 'End') E.setTime(E.V.total_s);
    else if ((k === 'Delete' || k === 'Backspace') && E.sel) E.remove();
    else if (k === 'Escape') E.select(null);
    else hit = false;
    if (hit) ev.preventDefault();
  }

  MM.screens.edit = {
    async show(r, project) {
      root = r; E.P = project; E.V = null; E.sel = null; E.t = 0;
      root.innerHTML = '<div class="loading">Loading the timeline…</div>';
      document.addEventListener('keydown', onKey);
      await E.load();
      if (E.V && E.wide() && E.V.total_s) { E.zoom = Math.max(8, Math.min(160, Math.floor((root.clientWidth - 90) / E.V.total_s))); $('#edzoom').value = E.zoom; MM.timeline.draw(); }
      MM.watch_jobs(project.id, MM.inspector.jobs);
    },
    async leave() {
      document.removeEventListener('keydown', onKey);
      MM.player.unmount();
      E.P = null; root = null;
    }
  };
})();
