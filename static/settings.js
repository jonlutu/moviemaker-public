/* settings.js — the Settings tab: spending limits, defaults for new shots, live Runpod status,
   and where the keys live (file names only — the values are never sent to the browser).
   Server: GET/PUT /api/settings (fast) and GET /api/settings/runpod (asks Runpod, a few seconds). */
'use strict';
(function () {
  const $ = MM.$, $$ = MM.$$, esc = MM.esc;
  const usd = x => '$' + (+x || 0).toFixed(2);

  function field(label, name, html, hint) {
    return '<label class="lbl" for="set_' + name + '">' + label + '</label>' + html + (hint ? '<div class="hint">' + hint + '</div>' : '');
  }
  const money = (name, v) => '<input type="text" inputmode="decimal" id="set_' + name + '" data-s="' + name + '" value="' + (+v).toFixed(2) + '" maxlength="7">';
  const pick = (name, list, v) => '<select id="set_' + name + '" data-s="' + name + '">' + MM.options_html(list, v) + '</select>';

  async function show(root) {
    const d = await MM.get('/api/settings').catch(() => null);
    if (!d || !d.ok) { root.innerHTML = '<div class="empty">Settings could not be loaded.</div>'; return; }
    const s = d.settings, c = d.choices;
    root.innerHTML = '<div class="cols"><div>' +
      '<div class="panel"><h2>💵 Spending limits</h2>' +
      field('Monthly budget (dollars)', 'monthly_budget_usd', money('monthly_budget_usd', s.monthly_budget_usd),
        'Paid engines stop when this month’s spend plus the next batch would pass this. Spent this month: <b>' + usd(d.month_spent) + '</b>.') +
      field('No-code limit (dollars)', 'no_code_limit_usd', money('no_code_limit_usd', s.no_code_limit_usd),
        'Batches estimated under this start without an approval code. <b>0.00 = always ask for the code</b> (safest).') +
      '<div class="hint">' + usd(d.reserve_usd) + ' of Runpod credit is always kept in reserve.</div></div>' +
      '<div class="panel"><h2>🎬 Defaults for new shots</h2>' +
      field('Engine', 'default_engine', pick('default_engine', c.engines, s.default_engine)) +
      '<div class="grid2"><div>' + field('Steps', 'default_steps', pick('default_steps', c.steps, s.default_steps)) + '</div><div>' +
      field('Size', 'default_size', pick('default_size', c.sizes, s.default_size)) + '</div><div>' +
      field('Realism LoRA', 'default_realism', pick('default_realism', c.realism, s.default_realism)) + '</div><div>' +
      field('Realism strength', 'realism_strength', pick('realism_strength', [0.4, 0.6, 0.8, 1.0], s.realism_strength)) + '</div></div>' +
      field('Prompt writer', 'default_writer', pick('default_writer', c.writers, s.default_writer)) +
      field('Give up waiting for a Runpod GPU after (seconds)', 'queue_limit_s',
        '<input type="text" inputmode="numeric" id="set_queue_limit_s" data-s="queue_limit_s" value="' + s.queue_limit_s + '" maxlength="5">',
        'A job that is still waiting for a GPU after this long is cancelled (it costs nothing) and free drafts are offered.') +
      '<div class="hint">A project can change these on its Shots step. Changes here are saved as you make them.</div></div>' +
      '</div><div class="side">' +
      '<div class="panel"><h2>☁️ Runpod</h2><div id="rp" class="dim">Asking Runpod…</div></div>' +
      '<div class="panel"><h2>🧾 Last paid takes</h2>' + jobs(d.last_jobs) + '</div>' +
      '<div class="panel"><h2>🔑 Where the keys live</h2>' + d.keys.map(k => '<div class="keyrow"><span>' + (k.present ? '✔' : '✖ missing') + '</span><div><b>' +
        esc(k.name) + '</b><br><code>' + esc(k.file) + '</code></div></div>').join('') +
      '<div class="hint">Movie Maker reads these files when it needs them. Their contents are never shown, logged or sent to the browser.</div></div>' +
      '</div></div>';
    $$('[data-s]', root).forEach(x => x.addEventListener('change', async function () {
      const k = this.dataset.s, raw = this.value.trim();
      const text = ['default_realism', 'default_engine', 'default_size', 'default_writer'].includes(k) || raw === 'auto';
      const val = text ? raw : +raw;
      const r = await MM.send('PUT', '/api/settings', {[k]: val});
      if (!r.ok) { MM.fail(r); return show(root); }
      MM.toast('✔ saved');
    }));
    runpod();
  }

  function jobs(list) {
    if (!list.length) return '<div class="dim small">No paid takes yet.</div>';
    return '<table class="tbl"><tr><th>When</th><th>Video</th><th>Render</th><th>Cost</th></tr>' + list.map(j =>
      '<tr><td>' + esc(String(j.time || '').replace('T', ' ').slice(5, 16)) + '</td><td>' + Math.round(j.video_s || 0) + ' s</td><td>' +
      Math.round(j.rendered_s || 0) + ' s</td><td>' + usd(j.usd) + '</td></tr>').join('') + '</table>';
  }

  async function runpod() {
    const r = await MM.get('/api/settings/runpod').catch(() => null), box = $('#rp');
    if (!box) return;
    if (!r || !r.reachable) { box.innerHTML = '<div class="note bad">' + esc((r && r.error) || 'Runpod cannot be reached right now.') + '</div>'; return; }
    const w = r.workers || {}, bad = (w.unhealthy || 0) > 0, raised = r.idle_guard || r.idle_timeout_s > 5;
    box.className = '';
    box.innerHTML = '<div class="totals"><span class="stat">Balance <b>' + usd(r.balance) + '</b></span>' +
      '<span class="stat">Workers running <b>' + r.workers_busy + '</b></span>' +
      '<span class="stat">Jobs waiting <b>' + ((r.jobs || {}).inQueue || 0) + '</b></span>' +
      '<span class="stat">This month <b>' + usd(r.month_spent) + '</b> of ' + usd(r.month_budget) + '</span></div>' +
      '<div class="hint">Endpoint health: ' + (bad ? '<b style="color:var(--bad)">' + w.unhealthy + ' unhealthy worker(s)</b>' : 'fine') +
      ' · idle timeout ' + r.idle_timeout_s + ' s' + (raised ? ' <b style="color:var(--warn)">(raised for a batch — goes back to 5 s when it ends)</b>' : '') +
      ' · the account is being charged about ' + usd(r.spend_per_hr) + ' an hour right now (storage' + (r.workers_busy ? ' + the running worker' : ' only') + ').</div>';
  }

  MM.screens.settings = {show};
})();
