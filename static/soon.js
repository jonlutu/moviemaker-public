/* soon.js — friendly placeholder for the steps that arrive in the next update
   (Edit, Export). Phase 3 replaces these by adding static/edit.js etc. and
   removing the step from SOON in app.js (the way phase 2 did for Shots). */
'use strict';
MM.screens.soon = {
  show(root, p, step) {
    const info = {
      shots: ['🎥', 'Shots', 'Each storyboard card becomes a real video clip here, using the engine you picked for this project' +
        ' (' + engine(p) + '). Your cards, their preview stills and the ready-made video prompts are already saved for it.'],
      edit: ['✂️', 'Edit', 'A timeline to trim, reorder and join your clips, add voices and music.'],
      export: ['📦', 'Export', 'Render the finished movie as one video file you can download or share.'],
    }[step];
    root.innerHTML = '<div class="panel soonpanel"><div class="em">' + info[0] + '</div><h2>' + info[1] + ' — coming in the next update</h2>' +
      '<p class="dim">' + MM.esc(info[2]) + '</p><p><a class="btn" href="#/p/' + p.id + '/storyboard">← Back to the storyboard</a></p></div>';
    function engine(pr) {
      const e = MM.options.project.engines.shots.find(x => x.id === pr.engines.shots);
      return e ? e.label : 'not chosen yet';
    }
  }
};
