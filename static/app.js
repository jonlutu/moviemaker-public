/* app.js — starts the app: reads the address (#/projects, #/cast, #/p/<id>/<step>), shows the
   right screen, keeps the top bar, step bar and status pill up to date.
   To add a screen: make static/<name>.js that sets MM.screens.<name> = {show(root, project)},
   add its <script> to index.html, and (for a project step) add it to STEPS below. */
'use strict';
(function () {
  const STEPS = [['story', 'Story'], ['storyboard', 'Storyboard'], ['shots', 'Shots'], ['edit', 'Edit'], ['export', 'Export']];
  const SOON = {};                 // steps that are not built yet (none today) show the "coming soon" panel
  const main = MM.$('#main');
  let current = null;

  function parse() {
    const parts = location.hash.replace(/^#\/?/, '').split('/');
    if (parts[0] === 'cast') return {screen: 'cast'};
    if (parts[0] === 'settings') return {screen: 'settings'};
    if (parts[0] === 'p' && /^[a-z0-9]{6,16}$/.test(parts[1] || '')) {
      const step = STEPS.some(s => s[0] === parts[2]) ? parts[2] : 'story';
      return {screen: step, pid: parts[1]};
    }
    return {screen: 'projects'};
  }

  function chrome(route) {
    MM.$$('.mainnav a').forEach(a => a.classList.toggle('on', a.dataset.nav === (route.pid ? 'projects' : route.screen)));
    const steps = MM.$('#steps'), pname = MM.$('#pname');
    steps.classList.toggle('hide', !route.pid);
    pname.classList.toggle('hide', !route.pid);
    if (!route.pid) return;
    pname.textContent = MM.project ? MM.project.title : '';
    pname.href = '#/p/' + route.pid + '/story';
    steps.innerHTML = STEPS.map((s, i) => (i ? '<span class="arrow">→</span>' : '') +
      '<a href="#/p/' + route.pid + '/' + s[0] + '" class="' + (s[0] === route.screen ? 'on' : '') + (SOON[s[0]] ? ' soon' : '') +
      '"><span class="num">' + (i + 1) + '</span>' + s[1] + '</a>').join('');
    const on = MM.$('a.on', steps);
    if (on && on.scrollIntoView) on.scrollIntoView({block: 'nearest', inline: 'center'});
  }
  MM.set_title = function (title) { MM.$('#pname').textContent = title; };

  let turn = 0;                 // if the address changes again while we are loading, the older load gives up
  async function show() {
    const route = parse(), mine = ++turn;
    if (current && current.leave) await current.leave();          // lets a screen save pending edits
    MM.stop_watching();
    if (!MM.options) MM.options = await MM.get('/api/options');
    if (route.pid) {
      const r = await MM.get('/api/projects/' + route.pid).catch(() => null);
      if (mine !== turn) return;
      if (!r || !r.ok) { MM.toast('that project no longer exists'); location.hash = '#/projects'; return; }
      MM.project = r.project; MM.jobs = r.jobs || {};
    } else {
      MM.project = null; MM.jobs = {};
    }
    if (mine !== turn) return;
    chrome(route);
    current = MM.screens[SOON[route.screen] ? 'soon' : route.screen];
    main.innerHTML = '';
    await current.show(main, MM.project, route.screen);
  }

  /* status pill: what the app is doing right now */
  async function pill() {
    if (document.hidden) return;
    const el = MM.$('#pill'), txt = MM.$('#pilltxt');
    let s = null;
    try { s = await MM.get('/api/status'); } catch (e) { /* server restarting */ }
    el.className = 'pill';
    if (!s) { el.classList.add('bad'); txt.textContent = 'offline'; return; }
    if (s.jobs.length) {
      const j = s.jobs[0];
      el.classList.add('busy');
      txt.textContent = ({script: '✍ writing script', stills: '🖼 making stills', shots: '🎥 making shots', render: '🎬 rendering movie', package: '📦 packing', send: '✈️ sending'}[j.kind] || j.kind) + ' ' + j.pct + '%';
    } else if (s.studio_busy === null) { el.classList.add('bad'); txt.textContent = 'Studio offline'; }
    else if (s.studio_busy) { el.classList.add('busy'); txt.textContent = 'Studio busy'; }
    else txt.textContent = 'ready';
  }

  MM.reload = show;
  window.addEventListener('hashchange', show);
  MM.$('#refresh').onclick = function () {
    this.classList.add('spin');
    setTimeout(() => this.classList.remove('spin'), 700);
    show(); pill();
  };
  MM.$('#lightbox').onclick = function () { this.classList.add('hide'); };
  setInterval(pill, 5000);
  pill();
  show();
})();
