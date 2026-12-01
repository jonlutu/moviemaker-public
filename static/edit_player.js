/* edit_player.js — the preview player of the Edit screen.
   It does NOT render anything: it plays the original clips one after the other, each from its
   trim-in to its trim-out, and plays the music beside them in the browser. So it is instant, but
   approximate: a crossfade is shown as a cut at its middle, "duck under dialogue" is a simple
   volume drop while a clip with speech plays. The real mix is made by Export.

   Two <video> elements take turns: while one plays, the other already loads the next clip, so the
   cut is quick. Shots without a clip show their storyboard still; title cards show their text.
   Time is counted on the playing clip itself (video.currentTime), so picture and playhead agree.

     MM.player.mount(stage)   build the elements        MM.player.load()    new timeline data arrived
     MM.player.seek(t)        show the frame at t       play() / pause() / toggle()                    */
'use strict';
(function () {
  const E = () => MM.edit, esc = MM.esc;
  const P = MM.player = {playing: false};
  let stage = null, vids = [], act = 0, cur = -1, raf = 0, last = 0, songs = {}, duck = 1;

  P.mount = function (el) {
    stage = el;
    stage.innerHTML = '<video class="pv" playsinline preload="auto"></video><video class="pv hide" playsinline preload="auto"></video>' +
      '<img class="pstill hide" alt=""><div class="pcard hide"></div><div class="pnote hide"></div>' +
      '<div class="pover"></div><div class="psub"></div>';
    vids = MM.$$('video', stage);
    stage.addEventListener('click', P.toggle);
  };
  P.unmount = function () {
    P.pause();
    Object.values(songs).forEach(a => { a.pause(); a.removeAttribute('src'); });
    songs = {}; stage = null; vids = []; cur = -1;
  };
  P.load = function () {                         // called whenever the timeline changed
    if (!stage) return;
    P.pause();
    cur = -1;
    const v = E().V, keep = {};
    v.timeline.music.forEach(m => {
      keep[m.id] = songs[m.id] || new Audio();
      if (keep[m.id].dataset.url !== v.music_urls[m.id]) { keep[m.id].dataset.url = v.music_urls[m.id]; keep[m.id].src = v.music_urls[m.id]; keep[m.id].preload = 'auto'; }
    });
    Object.keys(songs).forEach(id => { if (!keep[id]) songs[id].pause(); });
    songs = keep;
  };

  /* which piece plays at time t (a crossfade switches at its middle); -1 = past the end */
  function lead(i) { const S = E().V.segments; return i > 0 && S[i - 1].join === 'crossfade' ? S[i - 1].join_s / 2 : 0; }
  function begin(i) { return E().V.segments[i].start_s + lead(i); }
  function finish(i) { const S = E().V.segments; return i + 1 < S.length ? begin(i + 1) : S[i].start_s + S[i].len_s; }
  function at(t) {
    const S = E().V.segments;
    let hit = -1;
    for (let i = 0; i < S.length; i++) if (begin(i) <= t + 1e-6) hit = i;
    return hit >= 0 && t < finish(hit) - 1e-6 ? hit : (hit === S.length - 1 && S.length ? hit : -1);
  }

  function cue(v, url, time) {                   // make a <video> show `url` at `time`
    if (v.dataset.url !== url) {
      v.dataset.url = url; v.poster = url.replace('.mp4', '.jpg'); v.src = url;
      v.addEventListener('loadedmetadata', () => { try { v.currentTime = time; } catch (e) { /* not seekable yet */ } }, {once: true});
    } else if (Math.abs(v.currentTime - time) > 0.03) {
      try { v.currentTime = time; } catch (e) { /* ignore */ }
    }
  }
  function srcTime(seg, t) { return seg.in_s + Math.max(0, t - seg.start_s); }

  /* show piece i at movie time t */
  function show(i, t) {
    const S = E().V.segments, seg = S[i];
    cur = i;
    const still = MM.$('.pstill', stage), card = MM.$('.pcard', stage), note = MM.$('.pnote', stage);
    const isClip = seg.kind === 'clip' && seg.url;
    if (isClip) {
      const other = vids[1 - act];
      if (other.dataset.url === seg.url && Math.abs(other.currentTime - srcTime(seg, t)) < 0.12) act = 1 - act;   // the standby is ready
      else cue(vids[act], seg.url, srcTime(seg, t));
      vids[act].classList.remove('hide'); vids[1 - act].classList.add('hide'); vids[1 - act].pause();
      if (P.playing) vids[act].play().catch(() => {});
      const nxt = S[i + 1];                      // let the other element load what comes next
      if (nxt && nxt.kind === 'clip' && nxt.url) cue(vids[1 - act], nxt.url, nxt.in_s + lead(i + 1));
    } else {
      vids.forEach(v => { v.pause(); v.classList.add('hide'); });
    }
    still.classList.toggle('hide', !(seg.kind === 'placeholder' && seg.still));
    if (seg.kind === 'placeholder' && seg.still && still.getAttribute('src') !== seg.still) still.src = seg.still;
    card.classList.toggle('hide', seg.kind !== 'card');
    if (seg.kind === 'card') { card.className = 'pcard pos-' + seg.position + ' size-' + seg.size; card.innerHTML = esc(seg.text).replace(/\n/g, '<br>'); }
    note.classList.toggle('hide', seg.kind !== 'placeholder');
    if (seg.kind === 'placeholder') note.textContent = 'Shot ' + seg.label + ' — not made yet';
  }

  /* loudness of piece i at local time x (fades, and a dip-to-black on either side) */
  function gain(i, x) {
    const S = E().V.segments, seg = S[i], c = E().clip(seg.id) || {fade_in_s: 0, fade_out_s: 0, volume: 1};
    const fin = Math.max(c.fade_in_s, i > 0 && S[i - 1].join === 'dip' ? S[i - 1].join_s / 2 : 0, seg.kind === 'card' ? 0.4 : 0);
    const fout = Math.max(c.fade_out_s, seg.join === 'dip' ? seg.join_s / 2 : 0, seg.kind === 'card' ? 0.4 : 0);
    let g = 1;
    if (fin && x < fin) g = Math.min(g, x / fin);
    if (fout && x > seg.len_s - fout) g = Math.min(g, (seg.len_s - x) / fout);
    return [Math.max(0, g), c.volume];
  }

  function dress(t) {                            // everything that follows the time: fades, music, texts
    const v = E().V, seg = v.segments[cur];
    if (!seg) return;
    const [g0, vol] = gain(cur, t - seg.start_s), g = P.playing ? g0 : 1;       // paused: show the frame, not the fade
    stage.style.setProperty('--fade', g.toFixed(2));
    vids[act].volume = Math.max(0, Math.min(1, g * vol));
    const talking = seg.kind === 'clip' && seg.talk && seg.has_audio;
    duck += ((talking ? 0.3 : 1) - duck) * 0.2;
    v.timeline.music.forEach(m => {
      const a = songs[m.id], x = t - m.start_s, len = m.out_s - m.in_s;
      if (!a) return;
      if (P.playing && x >= 0 && x < len) {
        const want = m.in_s + x;
        if (a.paused) { try { a.currentTime = want; } catch (e) { /* loading */ } a.play().catch(() => {}); }
        else if (Math.abs(a.currentTime - want) > 0.4) a.currentTime = want;
        let mg = m.volume * (m.duck ? duck : 1);
        if (m.fade_in_s && x < m.fade_in_s) mg *= x / m.fade_in_s;
        if (m.fade_out_s && x > len - m.fade_out_s) mg *= (len - x) / m.fade_out_s;
        a.volume = Math.max(0, Math.min(1, mg));
      } else if (!a.paused) a.pause();
    });
    const over = v.timeline.titles.filter(x => x.kind === 'overlay' && t >= x.start_s && t < x.start_s + x.duration_s);
    MM.$('.pover', stage).innerHTML = over.map(x => '<div class="ptxt pos-' + x.position + ' size-' + x.size + '"><span>' + esc(x.text).replace(/\n/g, '<br>') + '</span></div>').join('');
    const cue_ = v.timeline.settings.burn_subtitles ? v.cues.find(c => t >= c.start_s && t < c.end_s) : null;
    MM.$('.psub', stage).innerHTML = cue_ ? '<span>' + esc(cue_.text) + '</span>' : '';
  }

  P.seek = function (t) {
    if (!stage || !E().V) return;
    const S = E().V.segments;
    if (!S.length) { vids.forEach(v => v.classList.add('hide')); return; }
    const i = at(Math.min(t, E().V.total_s - 0.001));
    if (i < 0) return;
    if (i !== cur) show(i, t);
    else if (S[i].kind === 'clip' && S[i].url) cue(vids[act], S[i].url, srcTime(S[i], t));
    dress(t);
  };

  function tick(now) {
    if (!P.playing) return;
    const v = E().V, seg = v.segments[cur], dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    let t = E().t;
    if (seg && seg.kind === 'clip' && seg.url) {
      const el = vids[act];
      if (el.readyState >= 2 && !el.seeking) t = Math.max(t, seg.start_s + (el.currentTime - seg.in_s));      // the clip is the clock
      if (el.paused && el.readyState >= 2) el.play().catch(() => {});
    } else t += dt;                              // stills and cards: the wall clock
    if (cur >= 0 && t >= finish(cur) - 0.02) {
      if (cur + 1 >= v.segments.length) { E().setTime(v.total_s, true); return P.pause(); }
      t = finish(cur);
      show(cur + 1, t);
    }
    E().setTime(t, true);
    dress(t);
    raf = requestAnimationFrame(tick);
  }

  P.play = function () {
    const v = E().V;
    if (!stage || !v || !v.segments.length || P.playing) return;
    if (E().t >= v.total_s - 0.05) E().setTime(0);
    P.playing = true;
    P.seek(E().t);
    const seg = v.segments[cur];
    if (seg && seg.kind === 'clip') vids[act].play().catch(() => {});
    MM.$('#edplay').textContent = '⏸';
    last = performance.now();
    raf = requestAnimationFrame(tick);
  };
  P.pause = function () {
    P.playing = false;
    cancelAnimationFrame(raf);
    vids.forEach(v => v.pause());
    Object.values(songs).forEach(a => a.pause());
    const b = MM.$('#edplay'); if (b) b.textContent = '▶';
  };
  P.toggle = () => (P.playing ? P.pause() : P.play());
  /* what is going on right now - used by tools/edit_play_check.py */
  P.state = () => ({playing: P.playing, piece: cur, t: E().t, clipTime: vids[act] ? vids[act].currentTime : 0,
    clipPaused: vids[act] ? vids[act].paused : true, clipVolume: vids[act] ? vids[act].volume : 0,
    songs: Object.values(songs).map(a => ({paused: a.paused, time: a.currentTime, volume: a.volume}))});
})();
