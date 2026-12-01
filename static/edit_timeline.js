/* edit_timeline.js — the timeline of the Edit screen on wide screens (hidden on phones, where
   edit.js draws a list instead).

   Layout: a ruler and three tracks, all scaled by E.zoom (pixels per second):
     🎬 picture   title cards + clips (poster frames as background), drag the body to REORDER,
                  drag the left / right edge to TRIM. A small badge shows a crossfade / dip.
     🔤 titles    text overlays: drag to move, drag the right edge for the length
     🎵 music     drag to move, drag the edges to trim
   Click or drag in the ruler to move the playhead. While dragging only the dragged block moves;
   on release ONE op is sent (lib/timeline_ops.py) and the server's answer redraws everything.    */
'use strict';
(function () {
  const $ = MM.$, esc = MM.esc;
  const T = MM.timeline = {};
  const E = () => MM.edit;
  const px = s => Math.round(s * E().zoom * 100) / 100;
  let box = null;

  function block(cls, type, id, start, len, inner, style) {
    const sel = E().sel && E().sel.id === id ? ' sel' : '';
    return '<div class="tb ' + cls + sel + '" data-type="' + type + '" data-id="' + id + '" style="left:' + px(start) + 'px;width:' + Math.max(6, px(len)) + 'px;' +
      (style || '') + '">' + inner + '</div>';
  }
  const handles = both => (both ? '<i class="hl" data-h="l"></i>' : '') + '<i class="hl r" data-h="r"></i>';

  T.draw = function () {
    box = $('#edtl');
    if (!box || !E().V) return;
    const v = E().V, tl = v.timeline, z = E().zoom, total = Math.max(v.total_s, 1);
    const step = z >= 60 ? 1 : z >= 25 ? 2 : z >= 12 ? 5 : 10;
    let ticks = '';
    for (let s = 0; s <= total + step; s += step) ticks += '<span class="tick" style="left:' + px(s) + 'px">' + Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0') + '</span>';
    const video = v.segments.map(s => {
      if (s.kind === 'card') return block('card', 'title', s.id, s.start_s, s.len_s, '<span class="nm">🔤 ' + esc(s.text.split('\n')[0]) + '</span>');
      const img = s.poster || s.still;
      return block(s.kind === 'placeholder' ? 'vclip ph' : 'vclip', 'clip', s.id, s.start_s, s.len_s,
        handles(true) + '<span class="nm">' + s.label + (s.kind === 'placeholder' ? ' · not made' : '') + ' · ' + s.len_s.toFixed(1) + 's</span>' +
        (s.join !== 'cut' ? '<span class="jn" title="' + (s.join === 'dip' ? 'Dip to black' : 'Crossfade') + ' to the next clip">' + (s.join === 'dip' ? '◐' : '⨯') + '</span>' : ''),
        img ? 'background-image:url(' + esc(img) + ')' : '');
    }).join('');
    const titles = tl.titles.filter(t => t.kind === 'overlay').map(t => block('ttl', 'title', t.id, t.start_s, t.duration_s,
      handles(false) + '<span class="nm">' + esc(t.text.split('\n')[0]) + '</span>')).join('');
    const music = tl.music.map(m => block('mus', 'music', m.id, m.start_s, m.out_s - m.in_s,
      handles(true) + '<span class="nm">🎵 ' + esc(m.name) + (m.duck ? ' · ducks' : '') + '</span>')).join('');
    const keep = $('.tlscroll', box) ? $('.tlscroll', box).scrollLeft : 0;
    box.innerHTML = '<div class="tlhead"><span></span><span title="Picture">🎬</span><span title="Text over the picture">🔤</span><span title="Music">🎵</span></div>' +
      '<div class="tlscroll"><div class="tlin" style="width:' + (px(total) + 240) + 'px"><div class="ruler">' + ticks + '</div>' +
      '<div class="track vt">' + video + '<i class="ins hide"></i></div><div class="track tt">' + titles + '</div><div class="track mt">' + music + '</div>' +
      '<i class="tlend" style="left:' + px(v.total_s) + 'px" title="The movie ends here"></i><i class="playhead"></i></div></div>';
    $('.tlscroll', box).scrollLeft = keep;
    $('.tlin', box).addEventListener('pointerdown', down);
    T.playhead();
  };

  T.playhead = function () {
    const ph = box && $('.playhead', box);
    if (!ph) return;
    const x = px(E().t), sc = $('.tlscroll', box);
    ph.style.transform = 'translateX(' + x + 'px)';
    if (MM.player.playing && (x < sc.scrollLeft || x > sc.scrollLeft + sc.clientWidth - 40)) sc.scrollLeft = Math.max(0, x - 80);
  };

  /* ── dragging ── */
  function track(ev, move, end) {
    const x0 = ev.clientX;
    let moved = false;
    const onMove = e => { if (Math.abs(e.clientX - x0) > 4) moved = true; if (moved) move(e.clientX - x0, e); };
    const onUp = e => {
      window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); window.removeEventListener('pointercancel', onUp);
      end(moved, e.clientX - x0);
    };
    window.addEventListener('pointermove', onMove); window.addEventListener('pointerup', onUp); window.addEventListener('pointercancel', onUp);
  }
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
  const snap = s => Math.round(s * 24) / 24;

  function down(ev) {
    if (ev.button) return;
    const z = E().zoom, el = ev.target.closest('.tb'), h = ev.target.closest('.hl');
    if (!el) return scrub(ev);
    ev.preventDefault();
    const type = el.dataset.type, id = el.dataset.id, min = E().V.choices.min_clip_s;
    const left0 = parseFloat(el.style.left), w0 = parseFloat(el.style.width), nm = $('.nm', el);
    const say = txt => { if (nm) nm.textContent = txt; };
    if (type === 'clip' && h) {                                     // trim a clip
      const c = E().clip(id);
      let a = c.in_s, b = c.out_s;
      return track(ev, dx => {
        if (h.dataset.h === 'l') { a = snap(clamp(c.in_s + dx / z, 0, c.out_s - min)); el.style.left = (left0 + (a - c.in_s) * z) + 'px'; }
        else b = snap(clamp(c.out_s + dx / z, c.in_s + min, c.src_s));
        el.style.width = Math.max(6, (b - a) * z) + 'px';
        say((b - a).toFixed(2) + 's  (' + a.toFixed(2) + ' → ' + b.toFixed(2) + ')');
      }, moved => (moved ? E().op({op: 'clip', id, in_s: a, out_s: b}) : E().select('clip', id)));
    }
    if (type === 'clip') {                                          // reorder clips
      const vt = $('.vt', box), ins = $('.ins', vt), order = E().V.timeline.video.map(c => c.id);
      const others = MM.$$('.vclip', vt).filter(x => x !== el).map(x => ({id: x.dataset.id, left: parseFloat(x.style.left), mid: parseFloat(x.style.left) + parseFloat(x.style.width) / 2}));
      let index = order.indexOf(id);
      return track(ev, dx => {
        el.classList.add('drag'); el.style.transform = 'translateX(' + dx + 'px)';
        const mid = left0 + dx + w0 / 2, before = others.filter(o => o.mid < mid);
        index = before.length;
        const nxt = others[index], lastOne = others[others.length - 1];
        ins.classList.remove('hide');
        ins.style.left = (nxt ? nxt.left : lastOne ? lastOne.mid * 2 - lastOne.left : 0) + 'px';
      }, moved => {
        el.classList.remove('drag'); el.style.transform = ''; ins.classList.add('hide');
        if (!moved) { const s = E().seg(id); E().select('clip', id); return s && (E().t < s.start_s || E().t >= s.start_s + s.len_s) ? E().setTime(s.start_s) : null; }
        return index === order.indexOf(id) ? null : E().op({op: 'move', id, index});
      });
    }
    if (type === 'music') {                                         // move / trim music
      const m = E().music(id);
      let start = m.start_s, a = m.in_s, b = m.out_s;
      return track(ev, dx => {
        if (!h) start = snap(Math.max(0, m.start_s + dx / z));
        else if (h.dataset.h === 'l') { a = snap(clamp(m.in_s + dx / z, Math.max(0, m.in_s - m.start_s), m.out_s - min)); start = snap(m.start_s + (a - m.in_s)); }
        else b = snap(clamp(m.out_s + dx / z, m.in_s + min, m.src_s));
        el.style.left = (start * z) + 'px'; el.style.width = Math.max(6, (b - a) * z) + 'px';
        say('starts ' + E().fmt(start) + ' · ' + (b - a).toFixed(1) + 's');
      }, moved => (moved ? E().op({op: 'music', id, start_s: start, in_s: a, out_s: b}) : E().select('music', id)));
    }
    const t = E().title(id);                                        // titles
    if (!t || t.kind !== 'overlay') return track(ev, () => {}, () => E().select('title', id));
    let start = t.start_s, dur = t.duration_s;
    track(ev, dx => {
      if (h) dur = snap(clamp(t.duration_s + dx / z, 0.5, 60)); else start = snap(Math.max(0, t.start_s + dx / z));
      el.style.left = (start * z) + 'px'; el.style.width = Math.max(6, dur * z) + 'px';
    }, moved => (moved ? E().op({op: 'title', id, start_s: start, duration_s: dur}) : E().select('title', id)));
  }

  function scrub(ev) {                                              // click / drag on the ruler or an empty track
    const go = e => E().setTime((e.clientX - $('.tlin', box).getBoundingClientRect().left) / E().zoom);
    MM.player.pause();
    if (E().sel && !ev.target.closest('.ruler')) E().select(null);      // a click on an empty track unselects
    go(ev);
    const onMove = e => go(e);
    const onUp = () => { window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); };
    window.addEventListener('pointermove', onMove); window.addEventListener('pointerup', onUp);
  }
})();
