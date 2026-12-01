/* edit_inspector.js — the property panel of the Edit screen.
   html(sel)   the controls for the selected clip / song / title (shown at the right on wide
               screens, inside the row on phones)
   general()   shown when nothing is selected: build buttons, subtitles switch, add music, add titles
   Every control carries data-k="<field>"; when it changes, ONE op is sent with just that field:
     clip → {"op":"clip"}, music → {"op":"music"}, title → {"op":"title"}, settings → {"op":"settings"}
   To add a property: add a control here with data-k, and accept the field in lib/timeline.py clean_*(). */
'use strict';
(function () {
  const $ = MM.$, $$ = MM.$$, esc = MM.esc;
  const I = MM.inspector = {};
  const E = () => MM.edit;
  let library = null, proxyWanted = false;

  const range = (k, label, val, min, max, step, unit) => '<label class="prop"><span>' + label + '</span><input type="range" data-k="' + k + '" min="' + min +
    '" max="' + max + '" step="' + step + '" value="' + val + '"><output>' + (+val).toFixed(2) + (unit || ' s') + '</output></label>';
  const num = (k, label, val, min, max) => '<label class="prop"><span>' + label + '</span><input type="number" inputmode="decimal" data-k="' + k + '" min="' + min +
    '" max="' + max + '" step="0.25" value="' + val + '"><output>s</output></label>';
  const pick = (k, label, list, val) => '<label class="prop"><span>' + label + '</span><select data-k="' + k + '">' + MM.options_html(list, val) + '</select><output></output></label>';

  I.html = function (sel) {
    const v = E().V, ch = v.choices, wrap = (body) => '<div class="insp" data-insp="' + sel.type + '" data-id="' + sel.id + '">' + body + '</div>';
    if (sel.type === 'clip') {
      const c = E().clip(sel.id), s = E().seg(sel.id);
      if (!c || !s) return '';
      const last = v.timeline.video[v.timeline.video.length - 1].id === c.id && !v.timeline.titles.some(t => t.kind === 'end');
      return wrap('<h3>Shot ' + s.label + (s.kind === 'placeholder' ? ' · not made yet' : '') + '</h3><div class="small dim">' + esc(s.action) + '</div>' +
        (s.kind === 'placeholder' ? '<div class="note warn small">No clip yet: the storyboard still is shown for this long. Make the shot on the Shots step, then tap Build.</div>' : '') +
        range('in_s', 'Start at', c.in_s, 0, c.src_s, 0.0416667) + range('out_s', 'End at', c.out_s, 0, c.src_s, 0.0416667) +
        '<div class="hint">Uses ' + E().secs(c.out_s - c.in_s) + ' of ' + E().secs(c.src_s) + '.</div>' +
        range('volume', 'Volume', c.volume, 0, 2, 0.05, '×') + range('fade_in_s', 'Fade in', c.fade_in_s, 0, 3, 0.25) + range('fade_out_s', 'Fade out', c.fade_out_s, 0, 3, 0.25) +
        (last ? '' : pick('tr_type', 'Into next clip', ch.transitions, c.transition_out.type) +
          (c.transition_out.type === 'cut' ? '' : pick('tr_s', 'For', ch.transition_s.map(x => ({id: x, label: x + ' s'})), c.transition_out.s))) +
        '<div class="row acts"><button type="button" class="btn sm" data-act="split">✂ Split at playhead</button>' +
        '<button type="button" class="btn sm" data-act="reset">↺ Whole clip</button><button type="button" class="btn sm" data-act="remove">🗑 Remove</button></div>');
    }
    if (sel.type === 'music') {
      const m = E().music(sel.id);
      if (!m) return '';
      return wrap('<h3>🎵 ' + esc(m.name) + '</h3>' + num('start_s', 'Starts at', m.start_s, 0, 3600) +
        range('in_s', 'From', m.in_s, 0, m.src_s, 0.25) + range('out_s', 'To', m.out_s, 0, m.src_s, 0.25) +
        range('volume', 'Volume', m.volume, 0, 2, 0.05, '×') + range('fade_in_s', 'Fade in', m.fade_in_s, 0, 10, 0.25) + range('fade_out_s', 'Fade out', m.fade_out_s, 0, 10, 0.25) +
        '<label class="check"><input type="checkbox" data-k="duck"' + (m.duck ? ' checked' : '') + '><span>Turn the music down while somebody speaks</span></label>' +
        '<div class="row acts"><button type="button" class="btn sm" data-act="remove">🗑 Remove</button></div>');
    }
    const t = E().title(sel.id);
    if (!t) return '';
    const card = t.kind !== 'overlay';
    return wrap('<h3>' + {opening: 'Opening title card', end: 'End card', overlay: 'Text over the picture'}[t.kind] + '</h3>' +
      '<textarea data-k="text" rows="2" maxlength="240" placeholder="The words">' + esc(t.text) + '</textarea>' +
      (card ? '' : num('start_s', 'Appears at', t.start_s, 0, 3600)) + num('duration_s', 'Stays for', t.duration_s, card ? 1 : 0.5, card ? 10 : 60) +
      pick('position', 'Where', ch.positions, t.position) + pick('size', 'Size', ch.sizes, t.size) +
      '<div class="row acts"><button type="button" class="btn sm" data-act="remove">🗑 Remove</button></div>');
  };

  I.general = function () {
    const v = E().V, st = v.story, set = v.timeline.settings, ph = v.segments.filter(s => s.kind === 'placeholder').length;
    const has = k => v.timeline.titles.some(t => t.kind === k);
    return '<div class="insp" data-insp="settings"><h3>This movie</h3>' +
      '<div class="small">' + E().fmt(v.total_s) + ' long · ' + v.timeline.video.length + ' clips' + (ph ? ' · <b>' + ph + ' not made yet</b> (shown as stills)' : '') + '</div>' +
      '<div class="small dim">Storyboard: ' + st.shots + ' shots, ' + st.with_clip + ' with a clip' + (st.hidden ? ', ' + st.hidden + ' removed from the timeline' : '') + '.</div>' +
      '<div class="row acts"><button type="button" class="btn sm" data-act="build">🧱 Build from storyboard</button>' +
      '<button type="button" class="btn sm" data-act="rebuild">Start again</button></div>' +
      '<label class="check"><input type="checkbox" data-k="burn_subtitles"' + (set.burn_subtitles ? ' checked' : '') + '><span>Burn subtitles into the picture <span class="dim">(' + v.cues.length + ' lines; a .srt file is always exported too)</span></span></label>' +
      '<h3>Titles</h3><div class="row acts">' + (has('opening') ? '' : '<button type="button" class="btn sm" data-act="t_opening">＋ Opening card</button>') +
      (has('end') ? '' : '<button type="button" class="btn sm" data-act="t_end">＋ End card</button>') +
      '<button type="button" class="btn sm" data-act="t_overlay">＋ Text at the playhead</button></div>' +
      '<h3>Music</h3><div class="row"><select class="musiclib" aria-label="Songs in the Studio library"><option value="">Songs from the Studio library…</option></select>' +
      '<button type="button" class="btn sm" data-act="m_listen">▶</button><button type="button" class="btn sm" data-act="m_add">＋ Add</button></div>' +
      '<div class="row" style="margin-top:.4rem"><label class="btn sm filebtn">⬆ Upload a music file<input type="file" class="musicfile" accept="audio/*,.mp3,.wav,.flac,.ogg,.m4a"></label>' +
      '<span class="hint" style="margin:0">mp3, wav, flac, ogg, m4a · up to 40 MB</span></div><audio class="musicprev hide" controls></audio>' +
      '<div class="hint keys">Keys: space play · ← → one frame (Shift: 1 s) · S split · Delete remove · Ctrl/Cmd+Z undo · J back · L play.</div></div>';
  };

  /* after a redraw: fill the song lists, wire file inputs */
  I.after = async function (root) {
    if (!library) { library = MM.get('/api/music/library').catch(() => ({items: []})); }
    const lib = await library;
    $$('.musiclib', root).forEach(sel => {
      if (sel.options.length > 1) return;
      sel.insertAdjacentHTML('beforeend', (lib.items || []).map(x => '<option value="' + esc(x.file) + '">' + esc(x.title) + (x.seconds ? ' · ' + Math.round(x.seconds) + ' s' : '') + '</option>').join(''));
      if (lib.error) sel.options[0].textContent = lib.error;
    });
  };

  I.bind = function (el) {
    el.addEventListener('input', ev => {                         // live read-out while a slider moves
      const out = ev.target.type === 'range' && ev.target.dataset.k && ev.target.parentNode.querySelector('output');
      if (out) out.textContent = (+ev.target.value).toFixed(2) + (ev.target.dataset.k === 'volume' ? '×' : ' s');
    });
    el.addEventListener('change', ev => {
      const x = ev.target, box = x.closest('[data-insp]');
      if (x.classList.contains('musicfile')) return upload(x);
      if (!box || !x.dataset.k) return;
      const type = box.dataset.insp, k = x.dataset.k, val = x.type === 'checkbox' ? x.checked : x.type === 'range' || x.type === 'number' ? +x.value : x.value;
      if (type === 'settings') return E().op({op: 'settings', [k]: val});
      const body = {op: type, id: box.dataset.id};
      if (k === 'tr_type' || k === 'tr_s') {
        const c = E().clip(box.dataset.id);
        body.transition_out = {type: k === 'tr_type' ? val : c.transition_out.type, s: k === 'tr_s' ? +val : c.transition_out.s};
      } else body[k] = val;
      E().op(body);
    });
  };

  I.act = function (a, btn) {
    const box = btn.closest('.insp'), t = E().t, root = btn.closest('.ed');
    if (a === 'reset') { const c = E().clip(box.dataset.id); return E().op({op: 'clip', id: c.id, in_s: 0, out_s: c.src_s}); }
    if (a === 't_opening' || a === 't_end' || a === 't_overlay') {
      const kind = a.slice(2), text = prompt({opening: 'Words on the opening card:', end: 'Words on the end card:', overlay: 'Text to show over the picture:'}[kind],
        kind === 'opening' ? E().P.title : kind === 'end' ? 'The End' : '');
      if (!text) return null;
      return E().op({op: 'title_add', kind, text, start_s: t, duration_s: 3}).then(r => { if (r) E().select('title', r.timeline.titles[r.timeline.titles.length - 1].id); });
    }
    const sel = $('.musiclib', box), prev = $('.musicprev', box);
    if (a === 'm_listen') {
      if (!sel.value) return MM.toast('pick a song first');
      const item = (sel.selectedOptions[0] || {}).value;
      prev.classList.remove('hide'); prev.src = '/api/music/listen?file=' + encodeURIComponent(item); return prev.play().catch(() => {});
    }
    if (a === 'm_add') {
      if (!sel.value) return MM.toast('pick a song first');
      btn.disabled = true;
      return E().op({op: 'music_add', library: sel.value}).then(r => { if (r) { MM.toast('🎵 added — it starts at the beginning; drag it or set "Starts at"'); const m = r.timeline.music; E().select('music', m[m.length - 1].id); } });
    }
    return root;
  };

  async function upload(input) {
    const f = input.files[0];
    if (!f) return;
    if (f.size > 40 * 1024 * 1024) return MM.toast('that file is too big (limit 40 MB)', 5000);
    MM.toast('uploading ' + f.name + '…', 20000);
    let r;
    try {
      r = await (await fetch('/api/projects/' + E().P.id + '/music/upload?name=' + encodeURIComponent(f.name),
        {method: 'POST', headers: {'X-Requested-By': 'moviemaker', 'Content-Type': 'application/octet-stream'}, body: f})).json();
    } catch (e) { r = {ok: false, error: 'the upload did not arrive'}; }
    if (!r.ok) return MM.fail(r);
    MM.toast('🎵 added');
    E().adopt(r);
  }

  /* ── quick render preview: the real renderer, small and fast ── */
  I.proxy = async function () {
    const r = await MM.send('POST', '/api/projects/' + E().P.id + '/movie/render', {preset: 'proxy'});
    if (!r.ok) return MM.fail(r);
    proxyWanted = true;
    MM.watch_jobs(E().P.id, I.jobs);
  };
  I.jobs = function (jobs) {
    const j = jobs.render, b = $('#edproxy');
    if (!b) return;
    const mine = j && j.status === 'running';
    b.disabled = !!mine;
    b.textContent = mine ? '⚡ rendering ' + j.pct + '%' : '⚡ Quick render preview';
    if (!proxyWanted || !j || mine) return;
    proxyWanted = false;
    if (j.status !== 'done' || !j.result) return MM.toast('✖ the preview did not render: ' + (j.error || j.status), 7000);
    const sheet = $('#edsheet');
    sheet.classList.remove('hide');
    sheet.innerHTML = '<div class="sheetbox proxybox"><h2>Quick render preview</h2><video controls autoplay playsinline src="/files/projects/' + E().P.id +
      '/exports/preview.mp4?v=' + Date.now() + '"></video><p class="small dim">Small and rough on purpose (360p), but made by the real renderer: fades, music mix and titles are as they will be. ' +
      'Rendered in ' + MM.secs(j.result.render_s) + '.</p><div class="row"><span class="grow"></span><button type="button" class="btn" id="edsheetx">Close</button></div></div>';
    $('#edsheetx').onclick = () => { sheet.classList.add('hide'); sheet.innerHTML = ''; };
  };
})();
