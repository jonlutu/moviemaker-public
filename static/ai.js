/* ai.js — makes the ✨ Enhance / 🎲 Surprise buttons work for project text boxes
   (title, story, scene fields, shot action / sound / dialogue), and the ✨ of a subtitle box
   (data-source = the box with the spoken line: "translate it to English"). One click handler for
   the whole page; the Cast form handles its own buttons (scope "cast") in cast.js. */
'use strict';
document.addEventListener('click', async function (ev) {
  const b = ev.target.closest('button[data-ai]');
  if (!b || b.dataset.scope !== 'project' || !MM.project) return;
  const box = document.getElementById(b.dataset.target);
  if (!box) return;
  const kind = b.dataset.ai, old = b.textContent;
  const from = b.dataset.source ? document.getElementById(b.dataset.source) : box;       // subtitle: read the line, fill the subtitle
  if (!from) return;
  if (b.dataset.source && !from.value.trim()) return MM.toast('write the line first');
  if (kind === 'enhance' && !from.value.trim()) return MM.toast('write a few words first, or tap 🎲');
  b.disabled = true; b.textContent = '…';
  const body = {kind, field: b.dataset.field, text: from.value, project: MM.project.id,
    scene: b.dataset.scene || '', shot: b.dataset.shot || ''};
  if (b.dataset.speakerfrom) { const s = document.getElementById(b.dataset.speakerfrom); body.speaker = s ? s.value : ''; }
  const r = await MM.send('POST', '/api/ai/text', body);
  b.disabled = false; b.textContent = old;
  if (!r.ok) return MM.fail(r);
  box.value = r.text;
  box.dispatchEvent(new Event('input', {bubbles: true}));     // lets autosave notice the new text
  box.dispatchEvent(new Event('change', {bubbles: true}));
  MM.toast(b.dataset.source ? '✔ translated' : kind === 'enhance' ? '✔ enhanced' : '🎲 new idea');
});
