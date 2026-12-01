/* story.js — step 1 of a project: tell the story, choose length / shape / genre / mood / cast /
   engines, then "Write script". Everything autosaves. The script is written by a background
   job on the server, so the progress bar survives a page reload. */
'use strict';
(function () {
  const $ = MM.$, $$ = MM.$$, esc = MM.esc;
  let P = null, CAST = [], saver = null, lastJob = '';

  function engineSelect(step, label) {
    const list = MM.options.project.engines[step];
    return '<label class="lbl" for="eng_' + step + '">' + label + '</label><select id="eng_' + step + '" data-engine="' + step + '">' +
      list.map(e => '<option value="' + e.id + '"' + (P.engines[step] === e.id ? ' selected' : '') + '>' + esc(e.label) +
        (e.ready ? '' : ' — added in next update') + '</option>').join('') + '</select>';
  }

  function render(root) {
    const o = MM.options.project;
    const ai = f => MM.ai_buttons({scope: 'project', field: f, target: 's' + f});
    root.innerHTML = '<div class="cols"><div>' +
      '<div class="panel"><label class="lbl" for="stitle">Movie title' + ai('title') + '</label>' +
      '<input type="text" id="stitle" maxlength="80" value="' + esc(P.title) + '">' +
      '<label class="lbl" for="sstory">Tell me the story…' + ai('story') + '</label>' +
      '<textarea id="sstory" class="storybox" maxlength="6000" placeholder="Who is in it, where are they, what do they want, what happens, how does it end? ' +
      'A few sentences is enough — or tap 🎲 for an idea, then ✨ to improve it."></textarea>' +
      '<div class="hint" id="ssaved">Saves automatically.</div>' +
      '<div class="row" style="margin-top:.8rem"><button class="btn primary" id="swrite" type="button">✍ Write script</button>' +
      '<a class="btn' + (P.scenes.length ? '' : ' hide') + '" id="sopen" href="#/p/' + P.id + '/storyboard">Open storyboard →</a></div>' +
      '<div class="jobbox" id="sjob"></div></div></div>' +
      '<div class="side"><div class="panel"><h3>Movie settings</h3><div class="grid2">' +
      '<div><label class="lbl" for="starget">Length</label><select id="starget">' + MM.options_html(o.targets, P.target_s) + '</select></div>' +
      '<div><label class="lbl" for="saspect">Picture shape</label><select id="saspect">' + MM.options_html(o.aspects, P.aspect) + '</select></div>' +
      '<div><label class="lbl" for="sgenre">Genre</label><select id="sgenre">' + MM.options_html(o.genres, P.genre) + '</select></div>' +
      '<div><label class="lbl" for="smood">Mood</label><select id="smood">' + MM.options_html(o.moods, P.mood) + '</select></div>' +
      '<div><label class="lbl" for="slang">Spoken language</label><select id="slang">' + MM.options_html(o.languages || ['English'], P.language || 'English') + '</select></div></div>' +
      '<div class="hint">The characters speak this language. The words shown on screen (subtitles) are written per line on the storyboard.</div>' +
      '<div class="lbl">Cast in this movie</div><div class="castpick" id="scast"></div></div>' +
      '<div class="panel"><h3>Engines</h3>' +
      engineSelect('script', 'Script writer') + engineSelect('stills', 'Storyboard stills') +
      engineSelect('shots', 'Shots (video)') + engineSelect('voice', 'Voice preview') +
      '<div class="hint">Saved with this movie. Engines marked “added in next update” can be chosen now and will be used when the Shots step arrives.</div>' +
      '</div></div></div>';
    $('#sstory').value = P.story || '';
    castChips();
  }

  function castChips() {
    const box = $('#scast');
    if (!CAST.length) {
      box.innerHTML = '<span class="hint">No characters yet — make some on the <a href="#/cast">Cast</a> tab. A movie without cast uses scenery and a narrator.</span>';
      return;
    }
    box.innerHTML = CAST.map(c => '<button type="button" class="chip' + (P.cast.includes(c.id) ? ' on' : '') + '" data-c="' + c.id + '">' +
      (c.portrait_url ? '<img alt="" src="' + esc(c.portrait_url) + '">' : '<span class="noimg"></span>') + esc(c.name) + '</button>').join('');
    $$('#scast .chip').forEach(b => b.onclick = () => { b.classList.toggle('on'); saver(); saver.flush(); });
  }

  function settings() {
    const engines = {};
    $$('[data-engine]').forEach(s => engines[s.dataset.engine] = s.value);
    return {title: $('#stitle').value, story: $('#sstory').value, target_s: +$('#starget').value, aspect: $('#saspect').value,
      genre: $('#sgenre').value, mood: $('#smood').value, language: $('#slang').value, cast: $$('#scast .chip.on').map(b => b.dataset.c), engines};
  }

  async function save() {
    if (!$('#stitle')) return;
    const r = await MM.send('PUT', '/api/projects/' + P.id, settings());
    const note = $('#ssaved');
    if (!r.ok) { if (note) { note.textContent = '✖ not saved: ' + r.error; note.style.color = 'var(--bad)'; } return false; }
    P = MM.project = r.project;
    MM.set_title(P.title);
    if (note) { note.textContent = '✔ saved'; note.style.color = ''; }
    return true;
  }

  /* ── the Write script job ── */
  function showJob(jobs) {
    const j = jobs.script, box = $('#sjob'), btn = $('#swrite');
    if (!box) return;
    btn.textContent = P.scenes.length ? '✍ Write the script again' : '✍ Write script';
    if (!j) { box.innerHTML = ''; return; }
    btn.disabled = j.status === 'running';
    if (j.status === 'running') {
      box.innerHTML = '<div class="phase">' + esc(j.phase) + '</div><div class="bar"><i style="width:' + j.pct + '%"></i></div>' +
        '<div class="hint">' + esc(j.message || '') + ' · ' + MM.secs(j.elapsed) + ' so far. The careful model can take several minutes — ' +
        'you can leave this page and come back.</div><button class="btn sm" id="sstop" type="button" style="margin-top:.5rem">Stop</button>';
      $('#sstop').onclick = () => MM.send('POST', '/api/jobs/' + j.id + '/cancel', {});
      return;
    }
    if (j.status === 'done' && j.result && !j.result.cancelled) {
      const r = j.result;
      box.innerHTML = (r.fallback ? '<div class="note warn" style="margin-bottom:.5rem">The model you chose was busy or could not finish, so <b>' +
        esc(r.by_label) + '</b> wrote this script instead.</div>' : '') +
        '<div class="note">✔ Script written by <b>' + esc(r.by_label) + '</b> in ' + MM.secs(r.seconds) + ': ' + r.shots + ' shots, ' + r.total_s + ' s.' +
        (r.notes && r.notes.length ? '<br><span class="small dim">Tidied up: ' + esc(r.notes.join('; ')) + '</span>' : '') + '</div>';
      if (lastJob && lastJob !== j.id + j.status) reloadProject();
    } else if (j.status === 'error' || j.status === 'interrupted') {
      box.innerHTML = '<div class="note bad">✖ The script could not be written: ' + esc(j.error || 'unknown problem') + '</div>';
    } else box.innerHTML = '<div class="note">Stopped.</div>';
    lastJob = j.id + j.status;
  }
  async function reloadProject() {
    const r = await MM.get('/api/projects/' + P.id).catch(() => null);
    if (!r || !r.ok || !$('#stitle')) return;
    P = MM.project = r.project;
    MM.set_title(P.title);
    if (document.activeElement !== $('#stitle')) $('#stitle').value = P.title;
    $('#sopen').classList.remove('hide');
    $('#swrite').textContent = '✍ Write the script again';
    MM.toast('✔ script ready — open the storyboard', 4000);
  }
  async function write() {
    await saver.flush();
    if (!(await save())) return MM.toast('fix the note under the story box first', 5000);
    if (!P.story.trim() && !confirm('The story box is empty. Let the model invent a story?')) return;
    if (P.scenes.length && !confirm('Write the script again?\n\nThis replaces the current storyboard (all cards and their preview stills).')) return;
    const r = await MM.send('POST', '/api/projects/' + P.id + '/script', {});
    if (!r.ok) return MM.fail(r);
    lastJob = r.job.id + 'running';
    MM.watch_jobs(P.id, showJob);
  }

  MM.screens.story = {
    async show(root, project) {
      P = project;
      CAST = ((await MM.get('/api/cast').catch(() => ({}))).items) || [];
      render(root);
      saver = MM.debounce(save, 700);
      $$('#main input, #main textarea, #main select').forEach(el => {
        el.addEventListener('input', () => { $('#ssaved').textContent = 'saving…'; saver(); });
        el.addEventListener('change', () => { saver(); saver.flush(); });
      });
      $('#swrite').onclick = write;
      const j = MM.jobs.script;
      lastJob = j ? j.id + j.status : '';
      showJob(MM.jobs);
      if (j && j.status === 'running') MM.watch_jobs(P.id, showJob);
    },
    async leave() { if (saver) await saver.flush(); }
  };
})();
