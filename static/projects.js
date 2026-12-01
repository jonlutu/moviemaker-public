/* projects.js — the Projects screen: every movie as a card; new / rename / duplicate / delete. */
'use strict';
MM.screens.projects = {
  async show(root) {
    root.innerHTML = '<div class="head"><h2>Your movies</h2><button class="btn primary" id="pnew" type="button">＋ New movie</button></div>' +
      '<div class="pgrid" id="pgrid"><div class="loading">Loading…</div></div>';
    MM.$('#pnew').onclick = async function () {
      this.disabled = true;
      const r = await MM.send('POST', '/api/projects', {});
      this.disabled = false;
      if (!r.ok) return MM.fail(r);
      location.hash = '#/p/' + r.project.id + '/story';
    };
    await this.load();
  },

  async load() {
    const grid = MM.$('#pgrid');
    const r = await MM.get('/api/projects').catch(() => ({items: []}));
    const items = r.items || [];
    if (!items.length) {
      grid.innerHTML = '<div class="empty" style="grid-column:1/-1"><span class="em">🎬</span><b>No movies yet.</b><br>' +
        'Tap <b>＋ New movie</b>, tell the story, and Movie Maker turns it into a script and a storyboard.<br>' +
        'Tip: make your characters first on the <a href="#/cast">Cast</a> tab.</div>';
      return;
    }
    const esc = MM.esc;
    grid.innerHTML = items.map(p => {
      const open = '#/p/' + p.id + '/' + (p.shots ? 'storyboard' : 'story');
      return '<div class="pcard" data-id="' + p.id + '">' +
        '<a class="thumb" href="' + open + '">' + (p.thumb_url ? '<img loading="lazy" alt="" src="' + esc(p.thumb_url) + '">' : '🎬') + '</a>' +
        '<div class="body"><a class="t" href="' + open + '">' + esc(p.title) + '</a>' +
        '<span class="small dim">' + esc(p.genre) + ' · ' + esc(p.aspect) + ' · ' +
        (p.shots ? p.shots + ' shots · ' + MM.secs(p.seconds) : 'no script yet') + '</span>' +
        '<span class="small dim">' + esc((p.story || '').slice(0, 110)) + '</span>' +
        '<div class="acts"><button class="btn sm" data-act="rename" type="button">Rename</button>' +
        '<button class="btn sm" data-act="duplicate" type="button">Duplicate</button>' +
        '<button class="btn sm danger" data-act="delete" type="button">Delete</button></div></div></div>';
    }).join('');
    MM.$$('#pgrid [data-act]').forEach(b => b.onclick = () => this.act(b.dataset.act, items.find(p => p.id === b.closest('.pcard').dataset.id)));
  },

  async act(what, p) {
    let r = null;
    if (what === 'rename') {
      const title = prompt('New name for this movie:', p.title);
      if (!title || !title.trim()) return;
      r = await MM.send('PUT', '/api/projects/' + p.id, {title: title.trim()});
    } else if (what === 'duplicate') {
      r = await MM.send('POST', '/api/projects/' + p.id + '/duplicate', {});
    } else if (what === 'delete') {
      if (!confirm('Delete "' + p.title + '"?\n\nThis removes its script, storyboard and preview stills. It cannot be undone.')) return;
      r = await MM.send('DELETE', '/api/projects/' + p.id);
    }
    if (!r.ok) return MM.fail(r);
    MM.toast(what === 'delete' ? 'deleted' : what === 'duplicate' ? 'copy made' : 'renamed');
    this.load();
  }
};
