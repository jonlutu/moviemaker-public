/* cast.js — the Cast screen: characters with an adult age, a look, a personality,
   one chosen portrait and a voice. Portraits are made by the Studio service (3 at a time). */
'use strict';
(function () {
  const $ = MM.$, $$ = MM.$$, esc = MM.esc;
  let CAST = [], VOICES = [], EDIT = null, PICK = null, POLL = null;
  let DRAFT = null;          // {jobs:[{id,seed}], fields, edit} - survives a phone reload mid-render

  const FORM = () => {
    const o = MM.options.cast;
    const seg = (id, list, extra) => '<div class="seg" id="' + id + '">' + list.map(x =>
      '<button type="button" data-v="' + x.id + '">' + esc(x.label) + '</button>').join('') + (extra || '') + '</div>';
    const ai = f => MM.ai_buttons({scope: 'cast', field: f});
    return '<div class="head"><h2 id="cftitle">New character</h2>' +
      '<button class="btn sm" id="crand" type="button">🎲 Random character</button></div>' +
      '<label class="lbl" for="cname">Name</label><input type="text" id="cname" maxlength="60" placeholder="e.g. Jordan Lee">' +
      '<div class="lbl">Who they are</div>' + seg('cwho', o.genders) +
      '<div class="lbl">Age (adults only)</div>' + seg('cage', o.ages) +
      '<label class="lbl" for="clook">Look' + ai('look') + '</label>' +
      '<textarea id="clook" rows="3" maxlength="600" placeholder="Face, skin, eyes, hair, build…"></textarea>' +
      '<label class="lbl" for="coutfit">Usual outfit (optional)' + ai('outfit') + '</label>' +
      '<input type="text" id="coutfit" maxlength="200" placeholder="e.g. cream knit sweater, dark jeans">' +
      '<div class="hint">Keep clothes here, not in Look — then a scene can dress them differently (Storyboard → Wardrobe).</div>' +
      '<label class="lbl" for="cpers">Personality' + ai('personality') + '</label>' +
      '<textarea id="cpers" rows="2" maxlength="400" placeholder="Traits, how they speak, a mannerism…"></textarea>' +
      '<div class="lbl">Portrait style</div>' + seg('cstyle', o.styles) + '<div class="hint" id="cstylehint"></div>' +
      '<div id="ccur"></div>' +
      '<div class="row" style="margin-top:.7rem"><button class="btn" id="cmake" type="button">🎨 Make 3 portraits</button>' +
      '<span class="hint" id="cctime"></span></div>' +
      '<div class="cands" id="ccands"></div><div class="prompt" id="cprompt"></div>' +
      '<label class="lbl" for="cvoice">Voice <span class="hint" id="cvcount" style="margin:0"></span></label>' +
      '<div class="row"><select id="cvoice" style="flex:1;min-width:10rem"></select>' +
      '<button class="btn" id="cprev" type="button">▶ Preview</button></div>' +
      '<audio id="caudio" class="hide" controls></audio><div class="hint" id="cvhint"></div>' +
      '<label class="lbl" for="cvdesc">How the voice sounds' + ai('voice_desc') + '</label>' +
      '<input type="text" id="cvdesc" maxlength="120" placeholder="e.g. warm, low, unhurried">' +
      '<div class="hint">Used in video prompts: “Jordan says in a warm, low, unhurried voice: …”</div>' +
      '<div class="row" style="margin-top:1rem"><button class="btn primary" id="csave" type="button">Save character</button>' +
      '<button class="btn" id="ccancel" type="button">Cancel</button><span class="grow"></span>' +
      '<button class="btn danger hide" id="cdel" type="button">Delete</button></div>';
  };

  /* ── cast grid ── */
  async function loadCast() {
    const r = await MM.get('/api/cast').catch(() => ({items: []}));
    CAST = r.items || [];
    const g = $('#cgrid');
    if (!g) return;
    if (!CAST.length) {
      g.innerHTML = '<div class="empty" style="grid-column:1/-1"><span class="em">🧑‍🤝‍🧑</span><b>No characters yet.</b><br>' +
        'A character is a person who appears in your movies: a name, an adult age, a look, a personality, one portrait ' +
        'and a voice. The portrait keeps their face the same from shot to shot.</div>';
      return;
    }
    g.innerHTML = CAST.map((c, i) => '<button type="button" class="ccard' + (EDIT && EDIT.id === c.id ? ' on' : '') + '" data-i="' + i + '">' +
      (c.portrait_url ? '<img loading="lazy" alt="" src="' + esc(c.portrait_url) + '">' : '<span class="noimg">👤</span>') +
      '<span class="cb"><b>' + esc(c.name) + '</b><span class="small dim">' + esc(c.age || '') + '</span>' +
      (c.look ? '<span class="cdesc">' + esc(c.look) + '</span>' : '') +
      '<span class="badge">🎙 ' + esc(c.voice ? c.voice.name : 'no voice yet') + '</span></span></button>').join('');
    $$('#cgrid .ccard').forEach(b => b.onclick = () => openForm(CAST[+b.dataset.i]));
  }

  /* ── voices ── */
  async function loadVoices() {
    const r = await MM.get('/api/cast/voices').catch(() => ({voices: []}));
    VOICES = r.voices || [];
  }
  function fillVoices() {
    const groups = {};
    VOICES.forEach(v => (groups[v.group] = groups[v.group] || []).push(v));
    $('#cvoice').innerHTML = '<option value="">— choose a voice —</option>' + Object.keys(groups).map(g =>
      '<optgroup label="' + esc(g) + '">' + groups[g].map(v => '<option value="' + esc(v.id) + '">' + esc(v.name) +
      (v.pitch ? ' · ' + esc(v.pitch) : '') + '</option>').join('') + '</optgroup>').join('');
    $('#cvcount').textContent = VOICES.length ? '· ' + VOICES.length + ' voices from the voice library' : '· voice library is not answering';
  }
  async function preview() {
    const v = $('#cvoice').value;
    if (!v) return MM.toast('choose a voice first');
    const b = $('#cprev');
    b.disabled = true; b.textContent = '⏳ speaking…';
    $('#cvhint').textContent = 'The first preview of a voice takes 20–90 s (the voice engine may need to wake up).';
    const r = await MM.send('POST', '/api/cast/voice-preview', {voice: v, name: $('#cname').value.trim()});
    b.disabled = false; b.textContent = '▶ Preview';
    if (!r.ok) { $('#cvhint').textContent = ''; return MM.fail(r); }
    const a = $('#caudio');
    a.classList.remove('hide'); a.src = r.url; a.play().catch(() => {});
    $('#cvhint').textContent = '“' + r.text + '”';
  }

  /* ── form ── */
  const segVal = id => { const b = $('#' + id + ' button.on'); return b ? b.dataset.v : ''; };
  const setSeg = (id, v) => $$('#' + id + ' button').forEach(b => b.classList.toggle('on', b.dataset.v === v));
  function styleHint() {
    $('#cstylehint').textContent = segVal('cstyle') === 'photoreal' ? 'Photoreal animates most naturally in video.'
      : 'Heads-up: non-photoreal styles may not animate as realistically in video.';
  }
  function fields() {
    return {name: $('#cname').value.trim(), gender: segVal('cwho'), age: segVal('cage'), look: $('#clook').value.trim(),
      outfit: $('#coutfit').value.trim(), personality: $('#cpers').value.trim(), voice_desc: $('#cvdesc').value.trim(), voice: $('#cvoice').value,
      style: segVal('cstyle') || 'photoreal'};
  }
  function fill(f) {
    $('#cname').value = f.name || '';
    setSeg('cwho', f.gender || 'woman'); setSeg('cage', f.age || ''); setSeg('cstyle', f.style || 'photoreal');
    styleHint();
    $('#clook').value = f.look || ''; $('#coutfit').value = f.outfit || ''; $('#cpers').value = f.personality || ''; $('#cvdesc').value = f.voice_desc || '';
    $('#cvoice').value = (f.voice && typeof f.voice === 'object') ? f.voice.id : (f.voice || '');
    [$('#clook'), $('#cpers')].forEach(b => b.fit ? b.fit() : MM.autogrow(b));
  }
  function saveDraft() { if (DRAFT) { DRAFT.fields = fields(); DRAFT.edit = EDIT && EDIT.id; MM.store('mm_cast_draft', DRAFT); } }

  function openForm(c) {
    EDIT = c || null; PICK = null;
    const box = $('#cform');
    box.classList.remove('hide');
    box.innerHTML = FORM();
    fillVoices();
    $('#cnew').classList.add('hide');
    $('#cftitle').textContent = c ? 'Edit ' + c.name : 'New character';
    $('#cdel').classList.toggle('hide', !c);
    $('#crand').classList.toggle('hide', !!c);
    fill(c ? Object.assign({}, c, {age: c.age_key}) : {gender: 'woman'});
    $('#ccur').innerHTML = c && c.portrait_url ? '<div class="lbl">Current portrait</div><img class="curimg" alt="" src="' + esc(c.portrait_url) + '">' +
      '<div class="hint">Keep it, or make new portraits and pick one to replace it.</div>' : '';
    ['cwho', 'cage', 'cstyle'].forEach(id => $$('#' + id + ' button').forEach(b => b.onclick = () => { setSeg(id, b.dataset.v); styleHint(); saveDraft(); }));
    ['cname', 'clook', 'coutfit', 'cpers', 'cvoice', 'cvdesc'].forEach(id => $('#' + id).addEventListener('change', saveDraft));
    $('#cprev').onclick = preview;
    $('#crand').onclick = randomCharacter;
    $('#cmake').onclick = makePortraits;
    $('#csave').onclick = save;
    $('#ccancel').onclick = () => {
      if (DRAFT && DRAFT.jobs && !confirm('Close and throw away the portraits made for this character?')) return;
      closeForm(true);
    };
    $('#cdel').onclick = async () => {
      if (!EDIT || !confirm('Delete ' + EDIT.name + '?\n\nThis removes the character and their portrait. It cannot be undone.')) return;
      const r = await MM.send('DELETE', '/api/cast/' + EDIT.id);
      if (!r.ok) return MM.fail(r);
      MM.toast('deleted'); await closeForm(true); loadCast();
    };
    $$('#cform button[data-ai]').forEach(b => b.onclick = () => aiField(b.dataset.ai, b.dataset.field, b));
    $$('#cgrid .ccard').forEach((b, i) => b.classList.toggle('on', !!c && CAST[i].id === c.id));
    if (window.innerWidth < 900) box.scrollIntoView({behavior: 'smooth', block: 'start'});
  }
  async function closeForm(discardCands) {
    if (discardCands && DRAFT && DRAFT.jobs) await discard(DRAFT.jobs.map(j => j.id));
    stopPoll(); DRAFT = null; MM.store('mm_cast_draft', null); EDIT = null; PICK = null;
    const box = $('#cform');
    if (box) { box.classList.add('hide'); box.innerHTML = ''; $('#cnew').classList.remove('hide'); }
    $$('#cgrid .ccard').forEach(b => b.classList.remove('on'));
  }

  /* ── ✨ Enhance / 🎲 Surprise ── */
  const BOX = {look: 'clook', outfit: 'coutfit', personality: 'cpers', voice_desc: 'cvdesc'};
  async function aiField(kind, field, btn) {
    const f = fields();
    if (!f.age) return MM.toast('pick an adult age range first');
    const box = $('#' + BOX[field]);
    if (kind === 'enhance' && !box.value.trim()) return MM.toast('write a short note first, or tap 🎲');
    const other = [field !== 'look' ? f.look : '', field !== 'personality' ? f.personality : ''].filter(Boolean).join(' ');
    const label = btn.textContent;
    btn.disabled = true; btn.textContent = '…';
    const r = await MM.send('POST', '/api/cast/' + kind, {field, text: box.value.trim(), name: f.name, gender: f.gender, age: f.age, other});
    btn.disabled = false; btn.textContent = label;
    if (!r.ok || !r.text) return MM.fail(r);
    box.value = r.text; if (box.fit) box.fit(); saveDraft();
    MM.toast(kind === 'enhance' ? '✔ enhanced' : '🎲 ' + (r.source === 'builtin' ? 'picked (model busy)' : 'new idea'));
  }
  async function randomCharacter() {
    const b = $('#crand');
    b.disabled = true; b.textContent = '🎲 inventing…';
    const r = await MM.send('POST', '/api/cast/surprise', {field: 'all'});
    b.disabled = false; b.textContent = '🎲 Random character';
    if (!r.ok || !r.item) return MM.fail(r);
    fill(r.item); saveDraft();
    MM.toast('🎲 meet ' + r.item.name + (r.source === 'builtin' ? ' (model busy — built-in pick)' : ''));
  }

  /* ── portraits: 3 candidates, one Studio job each ── */
  async function discard(ids) { if (ids && ids.length) await MM.send('POST', '/api/cast/discard', {jobs: ids}); }
  async function makePortraits() {
    const f = fields();
    if (!f.name) return MM.toast('give the character a name');
    if (!f.age) return MM.toast('pick an adult age range');
    if (DRAFT && DRAFT.jobs) {
      if (!confirm('Make 3 new portraits? The current ones will be thrown away.')) return;
      await discard(DRAFT.jobs.map(j => j.id));
    }
    const b = $('#cmake');
    b.disabled = true;
    const r = await MM.send('POST', '/api/cast/portraits', f);
    b.disabled = false;
    if (!r.ok) return MM.fail(r);
    DRAFT = {jobs: r.jobs, t0: Date.now()}; PICK = null; saveDraft();
    $('#cprompt').textContent = r.prompt;
    MM.toast('🎨 making 3 portraits — about 30 s each', 4000);
    poll();
  }
  function stopPoll() { if (POLL) { clearTimeout(POLL); POLL = null; } }
  async function poll() {
    stopPoll();
    if (!DRAFT || !DRAFT.jobs || !$('#ccands')) return;
    const r = await MM.get('/api/cast/portraits?jobs=' + DRAFT.jobs.map(j => j.id).join(',')).catch(() => null);
    if (!$('#ccands') || !DRAFT) return;
    const js = r ? r.jobs : DRAFT.jobs.map(j => ({id: j.id, status: 'waiting'}));
    renderCands(js);
    if (js.some(j => ['queued', 'running', 'waiting'].includes(j.status))) POLL = setTimeout(poll, 2000);
    else if (DRAFT.t0) {
      $('#cctime').textContent = 'done in ' + Math.round((Date.now() - DRAFT.t0) / 1000) + ' s · tap the one you like';
      DRAFT.t0 = 0; saveDraft();
    }
  }
  function renderCands(js) {
    const box = $('#ccands');
    box.innerHTML = js.map((j, i) => {
      if (j.status === 'done') return '<button type="button" class="cand' + (PICK === j.id ? ' sel' : '') + '" data-j="' + esc(j.id) + '">' +
        '<img alt="" src="' + esc(j.url) + '"><span>' + (PICK === j.id ? '✔ chosen' : '#' + (i + 1)) + '</span></button>';
      const phase = j.status === 'queued' ? 'waiting' + (j.position ? ' · #' + j.position + ' in line' : '')
        : j.status === 'running' ? (j.phase || 'rendering') : j.status === 'waiting' ? 'waiting for Studio'
        : j.status === 'gone' ? 'gone' : '✖ ' + (j.error || j.status);
      return '<div class="cand busy"><div class="shimmer"></div><span style="position:static">' + esc(phase) + '</span>' +
        '<div class="bar"><i style="width:' + (j.pct || 0) + '%"></i></div></div>';
    }).join('');
    $$('#ccands [data-j]').forEach(b => b.onclick = () => { PICK = b.dataset.j; renderCands(js); });
  }

  /* ── save ── */
  async function save() {
    const f = fields();
    if (!f.name) return MM.toast('give the character a name');
    if (!f.age) return MM.toast('pick an adult age range');
    if (!PICK && !(EDIT && EDIT.portrait_url)) return MM.toast(DRAFT && DRAFT.jobs ? 'tap the portrait you like first' : 'make portraits and pick one first');
    const b = $('#csave');
    b.disabled = true;
    const r = await MM.send('POST', '/api/cast', Object.assign({}, f, {id: EDIT ? EDIT.id : '', job: PICK || '', voice: f.voice || null}));
    b.disabled = false;
    if (!r.ok) return MM.fail(r);
    if (DRAFT && DRAFT.jobs) await discard(DRAFT.jobs.map(j => j.id).filter(id => id !== PICK));   // unpicked candidates go
    DRAFT = null; MM.store('mm_cast_draft', null);
    MM.toast('✔ saved ' + r.item.name);
    await closeForm(false); loadCast();
  }

  MM.screens.cast = {
    async show(root) {
      root.innerHTML = '<div class="head"><h2>Cast</h2><button class="btn primary" id="cnew" type="button">＋ New character</button></div>' +
        '<div class="hint" style="margin:-.4rem 0 .8rem">The people who appear in your movies. All characters are fictional adults.</div>' +
        '<div class="cols"><div class="cgrid" id="cgrid"><div class="loading">Loading…</div></div>' +
        '<div class="panel side hide" id="cform"></div></div>';
      $('#cnew').onclick = () => openForm(null);
      EDIT = null; PICK = null;
      await Promise.all([loadCast(), loadVoices()]);
      DRAFT = MM.store('mm_cast_draft') || null;
      if (DRAFT && DRAFT.jobs) {
        const d = DRAFT;
        openForm(d.edit ? CAST.find(c => c.id === d.edit) || null : null);
        DRAFT = d;
        if (d.fields) fill(d.fields);
        poll();
      }
    },
    leave() { stopPoll(); }
  };
})();
