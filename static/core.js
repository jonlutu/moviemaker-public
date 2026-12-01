/* core.js — shared helpers for every screen. Everything hangs off one global: MM.
   MM.$ / MM.$$      find elements            MM.esc        make text safe for innerHTML
   MM.get / MM.send  talk to the server       MM.toast      little message at the bottom
   MM.screens        each screen file adds    MM.screens.<name> = {show(root, project)}
   MM.project        the open project (or null), MM.options = dropdown lists from the server */
'use strict';
window.MM = {screens: {}, project: null, options: null, jobs: {}};

MM.$ = (sel, root) => (root || document).querySelector(sel);
MM.$$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
MM.esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
  c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

/* ── server calls: always JSON, always with the X-Requested-By header on changes ── */
MM.get = async function (url) {
  const r = await fetch(url, {cache: 'no-store'});
  return r.json();
};
MM.send = async function (method, url, body) {
  try {
    const r = await fetch(url, {method, cache: 'no-store',
      headers: {'Content-Type': 'application/json', 'X-Requested-By': 'moviemaker'}, body: JSON.stringify(body || {})});
    return await r.json();
  } catch (e) {
    return {ok: false, error: 'could not reach Movie Maker (' + e.message + ')'};
  }
};

/* ── small UI helpers ── */
let toastTimer = null;
MM.toast = function (msg, ms) {
  const t = MM.$('#toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), ms || 2600);
};
MM.fail = r => MM.toast('✖ ' + ((r && r.error) || 'that did not work'), 6000);
MM.store = function (key, val) {
  try {
    if (val === undefined) return JSON.parse(localStorage.getItem(key) || 'null');
    if (val === null) localStorage.removeItem(key); else localStorage.setItem(key, JSON.stringify(val));
  } catch (e) { /* private mode: just do without */ }
  return val;
};
MM.debounce = function (fn, ms) {
  let t = null;
  const wrapped = function () { clearTimeout(t); const a = arguments; t = setTimeout(() => { t = null; fn.apply(null, a); }, ms); };
  wrapped.flush = function () { if (t) { clearTimeout(t); t = null; return fn(); } };   // returns fn's promise
  return wrapped;
};
MM.options_html = (list, value) => list.map(o => {
  const id = typeof o === 'object' ? o.id : o, label = typeof o === 'object' ? o.label : o;
  return '<option value="' + MM.esc(id) + '"' + (String(id) === String(value) ? ' selected' : '') + '>' + MM.esc(label) + '</option>';
}).join('');
MM.secs = function (s) {
  s = Math.round(s || 0);
  if (s < 60) return s + ' s';
  if (s < 3600) return Math.floor(s / 60) + ' min' + (s % 60 ? ' ' + (s % 60) + ' s' : '');
  return Math.floor(s / 3600) + ' h ' + Math.round((s % 3600) / 60) + ' min';
};
/* make a text box as tall as its text, so nothing is hidden (call once, it keeps itself up to date) */
MM.autogrow = function (box) {
  const fit = () => { box.style.height = 'auto'; box.style.height = (box.scrollHeight + 2) + 'px'; };
  box.style.overflow = 'hidden'; box.style.resize = 'none';
  box.addEventListener('input', fit);
  box.fit = fit;
  fit();
};
MM.lightbox = function (src) {
  const box = MM.$('#lightbox');
  MM.$('img', box).src = src;
  box.classList.remove('hide');
};

/* ── ✨🎲 buttons next to a text box. opts: {target: element id, field, scope: 'project'|'cast', scene, shot} ── */
MM.ai_buttons = function (opts) {
  const data = Object.keys(opts).map(k => ' data-' + k + '="' + MM.esc(opts[k]) + '"').join('');
  return '<span class="ai"><button type="button" class="mini" data-ai="enhance"' + data + ' title="Enhance: improve what is written">✨</button>' +
    '<button type="button" class="mini" data-ai="surprise"' + data + ' title="Surprise: invent something new">🎲</button></span>';
};

/* ── background jobs: poll /jobs while something is running ── */
let jobTimer = null;
MM.watch_jobs = function (pid, onUpdate) {
  clearTimeout(jobTimer);
  const tick = async function () {
    if (!MM.project || MM.project.id !== pid) return;
    let r = null;
    try { r = await MM.get('/api/projects/' + pid + '/jobs'); } catch (e) { /* offline: try again */ }
    if (!MM.project || MM.project.id !== pid) return;
    if (r && r.jobs) { MM.jobs = r.jobs; onUpdate(r.jobs); }
    const busy = !r || Object.values(MM.jobs).some(j => j.status === 'running');
    if (busy) jobTimer = setTimeout(tick, 2000);
  };
  tick();
};
MM.stop_watching = () => clearTimeout(jobTimer);
