/* cards.js — one shot card on the storyboard: draw it, edit it (autosave), and its buttons
   (move, duplicate, delete, ✨ rewrite, redo still, drag to reorder on a laptop).
   "Direct this shot" = four optional boxes: Talking to, Expression, Others / background action, Background.
   Used by storyboard.js through MM.cards = {html, bind, sync, flush}. */
'use strict';
(function () {
  const $ = MM.$, $$ = MM.$$, esc = MM.esc;
  const savers = {};                       // shot id -> debounced save
  let dragId = null;

  const withCustom = (list, v) => (v && !list.includes(v)) ? list.concat([v]) : list;

  function lineHtml(sid, i, d) {
    const who = [{id: 'narrator', label: 'Narrator'}].concat(MM.board.cast().map(c => ({id: c.id, label: c.name})));
    const ids = {target: 'l_' + sid + '_' + i, speakerfrom: 'sp_' + sid + '_' + i};
    /* second row: what the screen shows for this line (always there for a movie in another language) */
    const foreign = (MM.board.project().language || 'English') !== 'English';
    const sub = (foreign || d.subtitle) ? '<div class="subrow"><input type="text" id="st_' + sid + '_' + i + '" data-f="subtitle" maxlength="300" value="' +
      esc(d.subtitle || '') + '" placeholder="Subtitle (shown on screen)" aria-label="Subtitle (shown on screen)" title="Subtitle (shown on screen). Empty = the line itself is shown.">' +
      '<button type="button" class="mini" data-ai="enhance" data-scope="project" data-field="subtitle" data-target="st_' + sid + '_' + i +
      '" data-source="' + ids.target + '" data-shot="' + sid + '" data-speakerfrom="' + ids.speakerfrom +
      '" title="Translate the line to English with the local model">✨</button></div>' : '';
    return '<div class="dline"><select id="' + ids.speakerfrom + '" data-f="speaker" aria-label="Who speaks">' + MM.options_html(who, d.speaker) + '</select>' +
      '<input type="text" id="' + ids.target + '" data-f="line" maxlength="300" value="' + esc(d.line) + '" placeholder="What they say">' +
      '<span class="dbtn">' + MM.ai_buttons(Object.assign({scope: 'project', field: 'line', shot: sid}, ids)).replace('<span class="ai">', '').replace(/<\/span>$/, '') +
      '<button type="button" class="mini" data-act="delline" title="Remove this line">✕</button></span>' + sub + '</div>';
  }

  /* the four "direct this shot" boxes; the first two offer suggestions (config.py) but take any text */
  const DIRECT = [
    ['talking_to', 'Talking to', 80, 'the camera, the person on the phone, her mother… (decides where the speaker looks)', 'dl_talking'],
    ['expression', 'Expression', 160, 'cold stare, raised eyebrow, tight smile…', 'dl_expr'],
    ['others', 'Others / background action', 300, 'what the other people and the background are doing', ''],
    ['background', 'Background (this shot only)', 200, 'empty = the scene\'s location', '']];

  function directHtml(s, ai) {
    return '<details class="wardrobe direct"' + (DIRECT.some(d => s[d[0]]) ? ' open' : '') + '><summary>🎬 Direct this shot: talking to · expression · others · background</summary>' +
      DIRECT.map(([f, label, max, hint, list]) => '<label class="lbl" for="' + f + '_' + s.id + '">' + label + ai(f, f + '_' + s.id) + '</label>' +
        '<input type="text" id="' + f + '_' + s.id + '" data-f="' + f + '" maxlength="' + max + '" value="' + esc(s[f] || '') + '" placeholder="' + esc(hint) + '"' +
        (list ? ' list="' + list + '"' : '') + '>').join('') + '</details>';
  }

  /* the suggestion lists live once on the page */
  function datalists() {
    const o = MM.options.project, names = MM.board.cast().map(c => c.name);
    [['dl_talking', (o.talking_to || []).concat(names)], ['dl_expr', o.expressions || []]].forEach(([id, items]) => {
      let dl = document.getElementById(id);
      if (!dl) { dl = document.createElement('datalist'); dl.id = id; document.body.appendChild(dl); }
      dl.innerHTML = items.map(x => '<option value="' + esc(x) + '">').join('');
    });
  }

  function html(sc, s) {
    const o = MM.options.project, P = MM.board.project();
    const shape = {'9:16': 'a916', '16:9': 'a169', '1:1': 'a11'}[P.aspect];
    const durs = [];
    for (let d = o.shot_seconds[0]; d <= o.shot_seconds[1]; d++) durs.push({id: d, label: d + ' s'});
    const ai = (f, id) => MM.ai_buttons({scope: 'project', field: f, target: id, shot: s.id});
    return '<article class="shot" data-shot="' + s.id + '">' +
      '<div class="shottop"><span class="grip" title="Drag to move">⠿</span><span class="sid">' + sc.n + '.' + s.n + '</span>' +
      '<select class="dur" data-f="duration_s" aria-label="Length of this shot">' + MM.options_html(durs, s.duration_s) + '</select><span class="grow"></span>' +
      '<button type="button" class="mini" data-act="up" title="Move earlier">↑</button><button type="button" class="mini" data-act="down" title="Move later">↓</button>' +
      '<button type="button" class="mini" data-act="dup" title="Duplicate">⧉</button><button type="button" class="mini" data-act="del" title="Delete">🗑</button></div>' +
      '<div class="shotmain' + (P.aspect === '16:9' ? ' wide' : '') + '"><div class="still ' + shape + '" data-act="zoom"></div>' +
      '<div class="sel3"><select data-f="shot_type" aria-label="Shot type">' + MM.options_html(withCustom(o.shot_types, s.shot_type), s.shot_type) + '</select>' +
      '<select data-f="camera_move" aria-label="Camera move">' + MM.options_html(withCustom(o.camera_moves, s.camera_move), s.camera_move) + '</select>' +
      '<select data-f="lighting" aria-label="Lighting">' + MM.options_html(withCustom(o.lightings, s.lighting), s.lighting) + '</select>' +
      '<div class="chips">' + (MM.board.cast().map(c => '<button type="button" class="chip' + (s.characters.includes(c.id) ? ' on' : '') +
        '" data-c="' + c.id + '">' + esc(c.name) + '</button>').join('') || '<span class="hint">no cast in this movie</span>') + '</div></div></div>' +
      '<label class="lbl" for="a_' + s.id + '">Action' + ai('action', 'a_' + s.id) + '</label>' +
      '<textarea id="a_' + s.id + '" data-f="action" maxlength="600" placeholder="Who is where, doing what — one continuous action">' + esc(s.action) + '</textarea>' +
      '<div class="lbl">Dialogue <button type="button" class="mini" data-act="addline" style="margin-left:auto">＋ line</button></div>' +
      '<div class="lines">' + s.dialogue.map((d, i) => lineHtml(s.id, i, d)).join('') + '</div><div class="fitwarn"></div>' +
      '<label class="lbl" for="so_' + s.id + '">Sound' + ai('sound', 'so_' + s.id) + '</label>' +
      '<input type="text" id="so_' + s.id + '" data-f="sound" maxlength="200" value="' + esc(s.sound) + '" placeholder="Ambient sounds, effects">' +
      directHtml(s, ai) +
      '<details class="wardrobe"' + (s.wardrobe ? ' open' : '') + '><summary>👕 Wardrobe for this shot only</summary>' +
      '<div class="row"><input type="text" id="w_' + s.id + '" data-f="wardrobe" maxlength="200" value="' + esc(s.wardrobe || '') +
      '" placeholder="empty = what the scene says">' + ai('wardrobe', 'w_' + s.id) + '</div></details>' +
      '<div class="shotfoot"><button type="button" class="btn sm" data-act="rewrite">✨ Rewrite this shot</button>' +
      '<button type="button" class="btn sm" data-act="still">🖼 <span class="stilllbl">Make still</span></button></div>' +
      '<div class="rewrite hide"><input type="text" maxlength="400" placeholder="What should change? e.g. make it a night close-up">' +
      '<button type="button" class="btn sm primary" data-act="rewritego">Go</button></div>' +
      '<details class="vp"><summary>Video prompt (for the Shots step)</summary><div class="prompt"></div></details></article>';
  }

  function find(sid) {
    for (const sc of MM.board.project().scenes) for (const s of sc.shots) if (s.id === sid) return s;
    return null;
  }

  /* bring one card's read-only parts in line with the saved shot (still, warning, prompt) */
  function syncCard(el) {
    const s = find(el.dataset.shot);
    if (!s) return;
    const still = $('.still', el), have = still.dataset.url || '';
    if (have !== s.still_url || (still.dataset.stale === '1') !== s.still_stale) {
      still.dataset.url = s.still_url; still.dataset.stale = s.still_stale ? '1' : '';
      still.innerHTML = s.still_url ? '<img loading="lazy" alt="Preview still" src="' + esc(s.still_url) + '">' +
        (s.still_stale ? '<span class="stale">card changed</span>' : '') : 'no still yet';
    }
    $('.stilllbl', el).textContent = s.still_url ? 'Redo still' : 'Make still';
    $('.fitwarn', el).textContent = s.words > s.max_words ? '⚠ Too much talking for ' + s.duration_s + ' s: ' + s.words +
      ' ' + (s.words_unit || 'words') + ', about ' + s.max_words + ' fit. Shorten the lines or make the shot longer.' : '';
    $('.vp .prompt', el).textContent = s.video_prompt;
  }

  function collect(el) {
    const val = f => $('[data-f=' + f + ']', el).value;
    return {duration_s: +val('duration_s'), shot_type: val('shot_type'), camera_move: val('camera_move'), lighting: val('lighting'),
      characters: $$('.chips .chip.on', el).map(b => b.dataset.c), action: val('action'), sound: val('sound'), wardrobe: val('wardrobe'),
      talking_to: val('talking_to'), expression: val('expression'), others: val('others'), background: val('background'),
      dialogue: $$('.dline', el).map(d => ({speaker: $('[data-f=speaker]', d).value, line: $('[data-f=line]', d).value,
        subtitle: ($('[data-f=subtitle]', d) || {value: ''}).value}))};
  }

  function saver(sid) {
    return savers[sid] || (savers[sid] = MM.debounce(async function () {
      const el = $('.shot[data-shot="' + sid + '"]');
      if (!el) return;
      const r = await MM.send('PUT', '/api/projects/' + MM.board.project().id + '/shots/' + sid, collect(el));
      if (!r.ok) return MM.fail(r);
      MM.board.adopt(r.project);
    }, 800));
  }
  const saveNow = sid => { saver(sid)(); return saver(sid).flush(); };

  async function act(el, what, btn) {
    const sid = el.dataset.shot, B = MM.board;
    if (what === 'up' || what === 'down') return B.op('POST', '/shots/' + sid + '/move', {dir: what});
    if (what === 'dup') return B.op('POST', '/shots/' + sid + '/duplicate', {});
    if (what === 'del') return confirm('Delete this shot?') && B.op('DELETE', '/shots/' + sid);
    if (what === 'zoom') { const s = find(sid); return s && s.still_url && MM.lightbox(s.still_url); }
    if (what === 'still') return B.stills([sid]);
    if (what === 'addline') {
      const n = $$('.dline', el).length;
      if (n >= 6) return MM.toast('six lines is the most one shot can hold');
      $('.lines', el).insertAdjacentHTML('beforeend', lineHtml(sid, n, {speaker: (collect(el).characters[0] || 'narrator'), line: ''}));
      return $('#l_' + sid + '_' + n).focus();
    }
    if (what === 'delline') { btn.closest('.dline').remove(); return saveNow(sid); }
    if (what === 'rewrite') { $('.rewrite', el).classList.toggle('hide'); return $('.rewrite input', el).focus(); }
    if (what === 'rewritego') {
      const instruction = $('.rewrite input', el).value.trim();
      if (!instruction) return MM.toast('say what should change');
      await B.flush();
      el.classList.add('busy'); btn.textContent = '…';
      const ok = await B.op('POST', '/shots/' + sid + '/rewrite', {instruction});
      if (ok) MM.toast('✔ shot rewritten');
      else { el.classList.remove('busy'); btn.textContent = 'Go'; }
    }
  }

  function bind(root) {
    datalists();
    $$('.shot', root).forEach(el => {
      const sid = el.dataset.shot;
      syncCard(el);
      $$('textarea', el).forEach(MM.autogrow);
      el.addEventListener('input', ev => {
        if (ev.target.closest('.rewrite')) return;
        saver(sid)();
      });
      el.addEventListener('change', ev => { if (ev.target.closest('.rewrite')) return; saveNow(sid); });
      el.addEventListener('click', ev => {
        const chip = ev.target.closest('.chips .chip');
        if (chip) { chip.classList.toggle('on'); return saveNow(sid); }
        const b = ev.target.closest('[data-act]');
        if (b) act(el, b.dataset.act, b);
      });
      $('.rewrite input', el).addEventListener('keydown', ev => { if (ev.key === 'Enter') act(el, 'rewritego', $('[data-act=rewritego]', el)); });
      /* drag to reorder (laptop): grab the ⠿ handle, drop on another card */
      $('.grip', el).addEventListener('mousedown', () => { el.draggable = true; });
      el.addEventListener('dragstart', ev => { dragId = sid; ev.dataTransfer.effectAllowed = 'move'; ev.dataTransfer.setData('text/plain', sid); });
      el.addEventListener('dragend', () => { el.draggable = false; dragId = null; $$('.dragover').forEach(x => x.classList.remove('dragover')); });
      el.addEventListener('dragover', ev => { if (dragId && dragId !== sid) { ev.preventDefault(); el.classList.add('dragover'); } });
      el.addEventListener('dragleave', () => el.classList.remove('dragover'));
      el.addEventListener('drop', ev => {
        ev.preventDefault();
        if (!dragId || dragId === sid) return;
        const scene = el.closest('.scene'), cards = $$('.shot', scene).filter(c => c.dataset.shot !== dragId);
        MM.board.op('POST', '/shots/' + dragId + '/move', {scene: scene.dataset.scene, index: cards.indexOf(el)});
      });
    });
  }

  MM.cards = {
    html, bind,
    sync() { $$('.shot').forEach(syncCard); },
    flush() { return Object.values(savers).map(s => s.flush()); }
  };
})();
