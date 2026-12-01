# Movie Maker — how it is built

Plain Python standard library on the server, plain JavaScript in the browser, JSON files on
disk. No frameworks, no build step, no database. Every file is small on purpose so a local
model can read a whole file before changing it.

```
browser (static/*.js)  ──HTTP/JSON──►  server.py (ROUTES)  ──►  lib/*.py  ──►  data/*.json + pictures
                                                              │
                                                              ├─► lib/llm.py        ─► the LLM gateway 127.0.0.1:8080  (Qwen3.6 fast, Qwen3.8-27B careful)
                                                              └─► lib/studio_api.py ─► the Studio service 127.0.0.1:8899 (Z-Image pictures, voices)
```

## Files

| File | Lines of responsibility |
|---|---|
| `config.py` | All constants: port, paths, models, target lengths, genres, moods, engines, cost estimates, shot vocabulary. |
| `server.py` | `ROUTES` table (method, path pattern, handler), static files, data files, the header/JSON rules. |
| `lib/store.py` | Ids (`^[a-z0-9]{6,16}$`), safe paths inside `data/`, atomic JSON read/write, the file whitelist. |
| `lib/safety.py` | The adults-only text check (`check`, `find_minor`) and text cleaning. |
| `lib/llm.py` | `chat(which, messages)` streaming client for the LLM gateway, `Busy` on HTTP 409, `extract_json`, `quick`. |
| `lib/studio_api.py` | Submit / watch / collect / forget Studio picture jobs, the ledger, voices, voice preview. |
| `lib/cast.py` | Characters: check, portrait prompt, 3 candidates, save, delete, voices. |
| `lib/cast_ai.py` | ✨ Enhance / 🎲 Surprise / random character for the Cast form. |
| `lib/projects.py` | Projects: create, settings, duplicate, delete, `edit(pid)` lock, totals + estimates, `public()`. |
| `lib/script.py` | Story → script: prompt, `validate` + repair, `normalise_shot`, `write` (retry, fallback). |
| `lib/script_job.py` | The background job behind **Write script**. |
| `lib/storyboard.py` | Shot card and scene edits, **Rewrite this shot**. |
| `lib/stills.py` | Preview stills queue (one Studio picture at a time, cancellable). |
| `lib/video_prompt.py` | `build_video_prompt(project, shot)` and `build_still_prompt(project, shot)`; the widescreen (16:9) film framing per shot type. |
| `lib/text_ai.py` | ✨ / 🎲 for project text boxes (title, story, scene and shot fields). |
| `lib/jobs.py` | Background jobs with progress (kept in memory + `data/jobs.json`). |
| `lib/shots.py` | Shots screen data: options (settings → project → shot), the exact prompt per shot, pin / polish, `view()`. |
| `lib/render.py` | The gate before every batch: estimate → request → approval code → confirm. |
| `lib/shot_batch.py` | The batch worker: one take at a time, retry, queue limit, cancel, `batch.json`, restart recovery. |
| `lib/clips.py` | Take files and `shot["takes"]` / `shot["chosen"]`: add, choose, delete, "card changed". |
| `lib/engines/` | One file per video engine + `base.py` (the interface) + `__init__.py` (the registry) + `h3_graph.py`. |
| `lib/h3_prompt.py`, `lib/h3_polish.py` | The official H3 structured prompt (rule-based) and the optional local-model polish. |
| `lib/budget.py` | Measured rates, spend ledger, monthly budget, the pre-flight checks. |
| `lib/approval.py` | 6-digit approval codes through the notification bot (salted hash, 15 min, single use, 3 tries). |
| `lib/runpod.py`, `lib/s3sig.py` | All Runpod HTTP through curl; the idle-timeout guard · a stdlib SigV4 S3 client (GET / HEAD / DELETE own outputs). |
| `lib/media.py` | ffmpeg / ffprobe helpers: upload-size pictures, voice sample, playable MP4 check, poster, frame count, audio check. |
| `lib/wardrobe.py` | What a character wears in a shot: shot wardrobe > scene wardrobe > the character's usual outfit. |
| `lib/direction.py` | Directing a shot: Talking to (the eyeline), Expression, Others / background action, Background - one sentence each for every prompt. |
| `lib/speech.py` | The movie's spoken language (`language(project)`) and how much talking fits a shot: words, or characters for Japanese / Chinese / Korean text. |
| `lib/rtime.py` | Time maths in whole frames (1/24 s): seconds ↔ frames, audio samples, Final Cut rational times, SRT times. |
| `lib/timeline.py` | The Edit step's data: clean / load / save, Undo + Redo (30 states), build / refresh from the storyboard. |
| `lib/timeline_ops.py` | Every change to a timeline (`apply(pid, {"op": …})`) and the view the Edit screen draws. |
| `lib/cut.py` | The timeline worked out into exact frames (pieces, starts, crossfade / dip, music, overlays, subtitle cues). |
| `lib/subtitles.py` | Subtitle cues from the shot cards' dialogue (a line's `subtitle` when written, else the line), the `.srt` text, line wrapping (also for Japanese). |
| `lib/music.py` | Music from Studio's library or an upload, checked with ffprobe and copied into the project. |
| `lib/fgraph.py` | The cut → one ffmpeg argument list + filter graph text. Pure text, nothing is run. |
| `lib/movie_render.py` | The render job: memory wait, loudness pass, render pass, progress, cancel, sidecar file. |
| `lib/exports.py` | The Export screen's files: list, delete, "Add to the Studio library", current subtitles. |
| `lib/nle.py`, `lib/fcpxml.py`, `lib/otio.py`, `lib/package.py` | Editor package: editing-program layout · Final Cut Pro XML · OpenTimelineIO JSON · the zip + README. |
| `lib/telegram_send.py` | "Send to Telegram" (Telegram bot, `sendVideo`, smaller copy above 49 MB). |
| `lib/settings.py`, `lib/settings_view.py` | The Settings screen: stored settings · Runpod status and key file locations. |
| `engines_local/ltx25/` | The LTX-2.5 runner (`ltx_runner.py`), its workflows (`ltx_graph.py`) and model paths. |
| `static/core.js` | `MM` helpers: `$`, `esc`, `get`, `send`, `toast`, `debounce`, `ai_buttons`, `watch_jobs`. |
| `static/app.js` | Router (`#/projects`, `#/cast`, `#/p/<id>/<step>`), top bar, step bar, status pill. |
| `static/ai.js` | Click handler for ✨ / 🎲 buttons of project text boxes. |
| `static/projects.js`, `cast.js`, `story.js`, `storyboard.js` + `cards.js`, `soon.js` | One screen each (`soon.js` = the "coming soon" panel, unused today). |
| `static/shots.js` + `shots_make.js`, `settings.js`, `shots.css` | The Shots step (cards · the panel with engine, estimate, code, queue), the Settings tab, their styles. |
| `static/edit.js` + `edit_player.js`, `edit_timeline.js`, `edit_inspector.js`, `edit.css` | The Edit step: state + phone list · preview player · wide-screen timeline · properties and tools. |
| `static/export.js` | The Export step: render, finished movies, sharing, editor package. |
| `mcp/moviemaker_mcp.py` + `mm_api.py`, `mm_make.py`, `mm_shots.py` | The agents' tools (MCP over stdio, optional HTTP mode with a bearer token). A separate program: it only calls the HTTP API below. See `mcp/README.md`. |
| `tools/browser_check.js` | Headless-browser screenshots + console-error check at phone and laptop size. |
| `tools/edit_check.js`, `tools/edit_play_check.py` | Use the Edit / Export screens in headless Chromium (drag, keys, touch) · play the preview in Firefox. |
| `tools/package_check.py` | Strict self-check of an editor package zip (FCPXML, OTIO, SRT, files). |

## Data model (`data/`, git-ignored)

```
data/cast.json                      list of characters
data/cast/<castid>.png              the chosen portrait
data/candidates/<studiojob>.png     portrait candidates waiting to be picked (deleted on save / cancel)
data/previews/<key>.wav             cached voice previews
data/projects/<pid>/project.json    one movie
data/projects/<pid>/stills/<shotid>.png
data/projects/<pid>/clips/<shotid>/<takeid>.mp4|.jpg|.json   one take: clip, poster, how it was made
data/projects/<pid>/batch.json      the running / last Shots batch (per-take state, problem, measured cost)
data/projects/<pid>/timeline.json   the Edit step's timeline (+ timeline_undo.json: the last 30 states)
data/projects/<pid>/music/<id>.<ext>   music copied into the project (mp3 / wav / flac / ogg / m4a)
data/projects/<pid>/exports/<stamp>-<preset>.mp4|.json|.srt   a finished movie, how it was made, its subtitles
data/projects/<pid>/exports/<stamp>-package.zip · preview.mp4   editor packages · the last quick render preview
data/studio_jobs.json               ledger: Studio job ids this app submitted and has not finished handling
data/jobs.json                      last 60 background jobs (script, stills, shots)
data/settings.json                  Settings screen values (monthly budget, no-code limit, defaults)
data/rates.json                     measured cost / time per engine (refined after every take)
data/spend.jsonl                    spend ledger: one line per paid take + one "adjust" line per batch
data/approvals.json                 open approval codes (salted hashes only)
data/runpod_idle.json               exists only while the Runpod idle timeout is raised for a batch
```

**Character** (`cast.json` entry)

```json
{"id": "a1b2c3d4e5", "name": "Jordan Lee", "gender": "woman|man|person", "age_key": "30s",
 "age": "a woman in her thirties", "look": "face, hair, body", "outfit": "usual clothes (optional)",
 "personality": "…", "voice_desc": "warm, low, unhurried",
 "style": "photoreal|cinematic|editorial|street|animated",
 "voice": {"id": "free:donated/…", "name": "…", "file": "voicelab/free/….wav", "pitch": "lower|higher|"},
 "portrait": "cast/a1b2c3d4e5.png", "seed": 123, "prompt": "the portrait prompt", "created": "…", "updated": "…"}
```

**Project** (`project.json`)

```json
{"schema": 1, "id": "816fe85125", "title": "…", "story": "…",
 "target_s": 30,                 // 30, 60, 120, 180, 240, 300
 "aspect": "9:16",               // "9:16" | "16:9" | "1:1"
 "genre": "Drama", "mood": "Warm",
 "language": "English",          // the language the characters SPEAK (config.LANGUAGES); missing in old projects = English
 "cast": ["<cast id>", …],
 "engines": {"script": "careful|fast", "stills": "zimage",
             "shots": "h3-runpod|ltx-draft|h3-fw", "voice": "voicelab"},
 "script": {"title": "…", "logline": "…", "by": "careful|fast", "model": "…", "asked": "careful|fast",
            "fallback": false, "seconds": 142.0, "notes": [], "written": "…"},      // null until a script is written
 "scenes": [
   {"id": "8hexchar", "n": 1, "heading": "EXT. DOCK - DAWN", "location": "…", "time_of_day": "…", "summary": "…",
    "wardrobe": "loose grey jacket",              // optional; per person: "Alex: jacket; Sam: navy suit". A shot can have its own.
    "shots": [
      {"id": "8hexchar", "n": 1, "duration_s": 5,          // 4..15
       "shot_type": "medium", "camera_move": "static", "lighting": "foggy dawn",
       "characters": ["<cast id>"], "action": "…",
       "dialogue": [{"speaker": "<cast id>|narrator", "line": "…",        // the words that are said, in the project's language
                     "subtitle": "…"}],                                   // optional: what the screen shows (the English meaning)
       "sound": "…",
       "talking_to": "the camera", "expression": "cold stare",          // optional: who the speaker talks to (= the eyeline) · the face
       "others": "her mother keeps cooking", "background": "",          // optional: other people / background action · the place for this shot only
       "video_prompt": "ready-to-send prompt (rebuilt on every save and every load)",
       "still": {"file": "stills/<shotid>.png", "seed": 1, "prompt": "…", "engine": "zimage", "made": "…"},  // or null
       // ── written by the Shots step (all optional) ──
       "takes": [{"id": "8hexchar", "n": 1, "engine": "h3-runpod", "engine_label": "…", "mode": "reference|first|text",
                  "seed": 123, "steps": 4, "size": [768, 1344], "seconds": 5.17, "fps": 24, "cost_usd": 0.13,
                  "rendered_s": 152, "waited_s": 9, "made": "…", "card": "<signature of the card when made>",
                  "prompt_source": "rule|polish|pinned", "job_id": "…", "has_audio": true}],
       "chosen": "<take id>",                       // the take the movie uses
       "opts": {"mode": "first", "steps": 8, "realism": true, "seed": 42},      // per-shot overrides
       "pins": {"h3-runpod:reference": "custom prompt text"},                   // edited + pinned prompts
       "polished": {"h3-runpod:reference": {"base": "<hash>", "text": "…", "note": ""}}   // saved local-model polish
      }]}],
 "shot_opts": {"steps": 4, "realism": false, "realism_strength": 0.6, "size": "768p", "writer": "rule", "voice_ref": true},
 "created": "…", "updated": "…"}
```

The browser additionally receives (from `projects.public()`, never stored): per shot `still_url`,
`still_stale` (card changed since the still was made), `words` / `max_words` / `words_unit` (dialogue fit, counted in
"words" or - for Japanese / Chinese / Korean text - "characters"), and
`totals` = `{scenes, shots, seconds, stills, estimates: {engine id: {usd, render_s}}}`.

Rule for every change: `with projects.edit(pid) as p: …change p…` — it locks the project,
loads it, saves it afterwards and rebuilds the video prompts. Never write `project.json` directly.

## API

All answers are JSON. Changes need `X-Requested-By: moviemaker` + `Content-Type: application/json`.
Most answers look like `{"ok": true, …}` or `{"ok": false, "error": "plain words"}`.

| Method + path | Does |
|---|---|
| `GET /health` | `{"ok": true}` |
| `GET /api/status` | running jobs + whether Studio is busy (status pill) |
| `GET /api/options` | every dropdown list (from `config.py`) |
| `GET /api/cast` · `POST /api/cast` · `DELETE /api/cast/<id>` | list · save (new or edit) · delete |
| `GET /api/cast/voices` · `POST /api/cast/voice-preview` | voice list · speak a sample line |
| `POST /api/cast/portraits` · `GET /api/cast/portraits?jobs=a,b,c` · `POST /api/cast/discard` | queue 3 candidates · their progress · throw away |
| `POST /api/cast/enhance` · `POST /api/cast/surprise` | ✨ / 🎲 for look, personality, voice_desc; `field: "all"` = random character |
| `GET /api/projects` · `POST /api/projects` | list · create |
| `GET/PUT/DELETE /api/projects/<pid>` · `POST …/duplicate` | read (+ jobs) · settings / rename (`title`, `story`, `target_s`, `aspect`, `genre`, `mood`, `language`, `cast`, `engines`) · delete folder · copy |
| `POST /api/projects/<pid>/script` | start the Write-script job |
| `GET /api/projects/<pid>/jobs` · `POST /api/jobs/<jid>/cancel` | newest job per kind · stop one |
| `POST /api/ai/text` | ✨ / 🎲 for title, story, heading, location, time_of_day, summary, action, sound, line talking_to, expression, others, background · `field: "subtitle"` + `kind: "enhance"` + `text: <the spoken line>` = translate the line to English |
| `POST …/shots` · `PUT/DELETE …/shots/<sid>` | add card · edit card (`duration_s`, `shot_type`, `camera_move`, `lighting`, `characters`, `action`, `dialogue`, `sound`, `wardrobe`, `talking_to`, `expression`, `others`, `background`) · delete card |
| `POST …/shots/<sid>/duplicate` · `/move` · `/rewrite` | copy · `{"dir":"up|down"}` or `{"scene", "index"}` · `{"instruction"}` |
| `POST …/scenes` · `PUT/DELETE …/scenes/<scid>` | add scene · edit · delete |
| `POST /api/projects/<pid>/stills` | `{"shots": "missing"}` or `{"shots": ["<sid>", …]}` → stills job |
| `GET …/shotsview?engine=<id>` | everything the Shots screen draws: engines, options, per shot takes + exact prompt + plan, the batch |
| `PUT …/shotopts` · `PUT …/shots/<sid>/opts` | project options · per-shot overrides (`steps`, `realism`, `realism_strength`, `size`, `writer`, `mode`, `seed`, `voice_ref`) |
| `PUT …/shots/<sid>/prompt` · `POST …/shots/<sid>/polish` | pin `{"engine", "text"}` (empty text = unpin) · run the local-model polish now |
| `POST …/shots/<sid>/takes/<tid>/choose` · `DELETE …/shots/<sid>/takes/<tid>` | pick the take the movie uses · delete a take and its files |
| `POST …/render/estimate` · `/render/request` · `/render/confirm` | `{"engine", "shots": "missing"|"all"|[ids], "takes": 1–4}` → look only · start or send code · `{"approval", "code"}` |
| `GET …/timeline` · `POST …/timeline` | everything the Edit screen draws · one change `{"op": "build|clip|move|split|remove|music_add|music|music_remove|title_add|title|title_remove|settings|undo|redo", …}` (answers the new view) |
| `GET /api/music/library` · `GET /api/music/listen?file=` · `POST …/music/upload?name=` | Studio's songs · hear one · upload a file (raw body, ≤ 40 MB, checked with ffprobe) |
| `POST …/movie/render` | `{"preset": "draft|standard|high|proxy"}` → job `render` |
| `GET …/exports` · `DELETE …/exports/<name>` | finished movies + packages + presets + jobs · delete one |
| `POST …/exports/<name>/studio` · `/telegram` · `POST …/package` · `GET …/subtitles` | copy into Studio's library · send (job `send`) · editor package (job `package`) · the `.srt` text as it is now |
| `GET /api/settings` · `PUT /api/settings` · `GET /api/settings/runpod` | settings + key file locations + last paid takes · change · live Runpod status |
| `GET /files/cast/<id>.png`, `/files/candidates/<job>.png`, `/files/previews/<key>.wav`, `/files/projects/<pid>/stills/<sid>.png`, `/files/projects/<pid>/clips/<sid>/<tid>.mp4` / `.jpg`, `/files/projects/<pid>/music/<id>.<ext>`, `/files/projects/<pid>/exports/<name>.mp4` / `.srt` / `.zip` (`?dl=1` = download) | the only files served from `data/` |

## How the script is written (`lib/script.py`)

1. `build_messages()` gives the model the story, length, cast (id, name, age, look, personality), a
   10-rule style guide and the exact JSON shape.
2. The model chosen in the project (`engines.script`) is asked through `llm.chat()` (streaming, so
   the job can show "thinking" / "writing" and can be cancelled).
3. `llm.extract_json()` finds the JSON; `validate()` repairs what it can (durations 4–15 s, shot
   vocabulary, names → cast ids, unknown speakers dropped, dialogue trimmed to 2.4 words per second - or
   6 characters per second for text without spaces, `config.CHARS_PER_SECOND`, see `lib/speech.py`)
   and lists what the model must fix (no scenes, shot without action, minors, length far off target).
4. Problems → ONE retry with the list of problems. Still wrong, busy (HTTP 409) or down → the
   other model gets the same two tries. The result says who really wrote it (`fallback: true`).

### Another spoken language (`project["language"]`, `lib/speech.py`)

A project has a dialogue language (Story screen → "Spoken language"; default English; the 11 languages the MiniMax H3
model card lists as stable are in `config.LANGUAGES`). What follows from it:

- **Script writer**: for anything but English the request gets rule 11 (`script.LANGUAGE_RULE`): every `line` in natural
  spoken Japanese in its own writing, plus `subtitle` = the English meaning; action, sound and places stay English. The
  length rule becomes "30 characters per 5 seconds". The English request is unchanged, character for character.
- **Prompts**: prose = `Alex Moreno says in natural Japanese, in a low, calm voice: 「…」`; H3 = `<d>[Japanese] …</d>`
  (the tag is the language's English name; the ref guide gives the form `<d>[Language] ...</d>`). The words go in
  verbatim; a Japanese line keeps its own `。？！`. The subtitle never goes into a prompt.
- **Does the talking fit?** `speech.measure(lines)` counts words (2.4 a second) - or, when the text has Japanese /
  Chinese / Korean characters, characters (6 a second; punctuation is free). The text decides, not the setting, so a
  Japanese line is measured right in any project. Used by the card warning, the script repair and the subtitle timing.
- **Subtitles**: every dialogue line can have a `subtitle`. Cards show it as a second small field under the line with
  ✨ = translate with the fast local model (`text_ai.assist`, field `subtitle`). SRT, burned-in subtitles and the editor
  package show `subtitles.shown(line)` = the subtitle when written, else the line. A line's time on screen follows the
  SPOKEN words (`seg["spoken"]`), not the length of the translation.
- **Burned-in text**: text with Japanese / Chinese / Korean characters is drawn with the first existing file of
  `config.FONT_FILES_CJK` (Noto Sans CJK JP Bold here; check with `fc-list :lang=ja`) and wrapped by width
  (`subtitles.wrap`: such characters are twice as wide and may break anywhere, never before `。、」`).
- **Adults-only check**: also knows the plain Japanese words for a minor (`safety._MINOR_JA`: 小学生, 中学生, 高校生, 未成年,
  an age under 18 with 歳 / 才 …). Everyday words such as 子供, 少女, 大学生, カロリー are deliberately not on it.
- To add a language: one word in `config.LANGUAGES` (H3 wants the English name). If it is written without spaces, add it
  to `speech.CHARACTER_LANGUAGES` and its letters to `speech._CJK`.

### Film framing and directing a shot (`lib/video_prompt.py`, `lib/direction.py`)

**Widescreen.** A 16:9 project is framed like a cinema film; 9:16 and 1:1 projects read exactly as before.

- Preview still (`_wide_still`): `Cinematic widescreen film still, 35mm anamorphic look, <what the shot type shows>.` then
  the place, the action, the people (look + wardrobe), the light, and `Full scene visible, natural depth, subject placed
  within the environment, background people and details clearly visible, candid, the subject is NOT looking at the
  camera and is not posing.` What a shot type shows is in `STILL_FRAMING` (wide / establishing = the whole location with
  the people small in the frame; medium = from the waist up with the surroundings; close-up = some background still
  visible …). POV, insert and extreme close-up shots get no "posing" words. The words "portrait" and "selfie" are never used.
- Both video prompts get one framing sentence per shot type (`FRAME_SENTENCES`) and `It is a candid, unposed moment: nobody
  looks at the camera.` (`staging()`).
- The H3 canvas follows the aspect: 1344×768 at 768p, 960×544 at 544p (`config.H3_SIZES`).

**Directing a shot.** Four optional texts on a card; each adds one sentence to the still, the prose video prompt and the H3
prompt. Empty = nothing is added, so older cards give byte-identical prompts (the earlier exact-string tests prove it).

| Card box | Field | What it adds |
|---|---|---|
| Talking to | `talking_to` | The eyeline, right after the description of the people. "the camera" / lens / audience → `Alex looks straight into the lens and speaks to the audience.` (and the "nobody looks at the camera" words are left out). The phone, herself, a reflection → `Alex is talking to … and does not look at the camera.` Anybody else → `Alex faces her mother and speaks to them, not to the camera.` |
| Expression | `expression` | `Alex's expression: cold stare.` right after her description, so the face is not blank. |
| Others / background action | `others` | `Meanwhile, her mother keeps cooking and does not turn around.` after the action. |
| Background | `background` | Replaces the scene's location wording for this shot (`direction.location`). |

- "Alex" is the first speaker who is on screen, else the first cast member on screen (`direction.lead`); in H3 reference
  mode her name becomes `<Subject N>`. A voice from off screen gets no eyeline.
- A talking shot that has Talking to or Expression also gets `Expressive face, natural mouth movement while speaking.`
- The boxes offer suggestions from `config.TALKING_TO` and `config.EXPRESSIONS` (+ the cast names) but take any text;
  ✨ / 🎲 work on all four (`text_ai.FIELDS`). The adults-only check covers them (`storyboard._shot_text_error`).
- To change a wording: `lib/direction.py` (eyeline, expression, others) or `lib/video_prompt.py` (framing) and the exact
  strings in `tests/test_direction.py` / `tests/test_widescreen.py`.

## How to add a screen

1. Create `static/<name>.js` that sets `MM.screens.<name> = {async show(root, project) {…}, async leave() {…}}`.
2. Add `<script src="/static/<name>.js?v=__V__" defer></script>` to `static/index.html` (before `app.js`).
3. For a project step: it is already in `STEPS` in `static/app.js` — remove its name from `SOON` there.
   For a main tab: add a link to `.mainnav` in `index.html` and a branch in `parse()` in `app.js` (Settings is the example).
4. Server side: write the function in a `lib/` module and add one line to `ROUTES` in `server.py`.
5. Restart: `systemctl --user restart moviemaker`. Run `python3 -m unittest` and `node --check static/<name>.js`.

## The Shots step (phase 2)

```
Shots screen (static/shots.js + shots_make.js)
   │  GET  …/shotsview            everything the screen draws (polled while a batch runs)
   │  POST …/render/estimate      look only: takes, dollars, minutes, budget checks
   │  POST …/render/request       free → starts · paid → approval code is sent
   │  POST …/render/confirm       code typed → checked → batch starts
   ▼
lib/render.py ──► lib/budget.py (balance, health, monthly budget, rates, ledger)
      │       └─► lib/approval.py (6-digit code through the notification bot)
      ▼
lib/shot_batch.py   one take at a time:  plan → prompt → submit → poll → fetch → check clip → save take
      │
      ▼
lib/engines/<engine>.py   h3_runpod (paid) · ltx_local (free) · h3_local (not set up)
      │                        │
      ▼                        ▼
lib/runpod.py + lib/s3sig.py   engines_local/ltx25/ltx_runner.py (ComfyUI test copy on port 8198)
```

### Engine adapters — how to add a new engine

Every engine is ONE file in `lib/engines/` with a class named `ENGINE` that extends
`lib/engines/base.py: Engine`, plus ONE entry in `config.ENGINES["shots"]`. Nothing else changes:
the screen, the budget checks, the batch worker and the tests only use the methods below.

| Method | Must do |
|---|---|
| `health()` | `{"ok", "credit_usd", "queue", "note"}` — never raises. Paid engines put the live balance in `credit_usd`. |
| `plan(project, shot, opts, cast)` | Decide mode, width/height, frames, seconds, steps and `slots` (the reference files that would be sent). No network. |
| `format_prompt(project, shot, cast, plan)` | The exact text for this engine. Default: the phase-1 prose prompt. |
| `check_prompt(prompt, plan, pinned)` | Problems of a prompt as plain sentences (`[]` = fine). |
| `estimate(plan, first)` | `{"usd", "seconds"}` for one take (`first` = first take of a batch, pays the cold start). |
| `submit(job)` | Start one take, return a small JSON **handle** (it is written to disk before polling). |
| `poll(handle)` | `{"state": queued|running|done|failed|cancelled|timed_out, "progress", "message", "error", "infra"}` |
| `fetch(handle, dest)` | Put the finished MP4 at `dest`, return `{"job_id", "waited_s", "rendered_s", "cost_usd"}`. |
| `cancel(handle)` · `cleanup(handle)` | Stop a take · remove remote leftovers after the download was verified. |
| `batch_begin(id)` · `batch_end(id)` | Optional: once per batch (Runpod: idle timeout up / back down + real cost). |
| class attributes | `paid`, `ready`, `note`, `prompt_style`, `caps` (max seconds, sizes, first frame, references, audio reference, speech). |

**Worked example: adding "Kling API".**

1. `lib/engines/kling_api.py`:

```python
"""kling_api.py — Kling video through its web API (paid)."""
import config
from lib.engines.base import Engine, EngineError

class ENGINE(Engine):
    paid = True                       # → budget check + approval code happen automatically
    ready = True
    note = "Kling through its API. Costs Kling credits."
    prompt_style = "prose"            # uses the phase-1 prose prompt as it is
    caps = {"min_s": 5, "max_s": 10, "fps": 24, "sizes": {"9:16": (720, 1280)}, "first_frame": True,
            "references": False, "audio_reference": False, "audio": True, "speech": False}

    def health(self):                 # ask the API for the credit balance; never raise
        return {"ok": True, "credit_usd": 12.0, "queue": 0, "note": "Kling is reachable."}

    def plan(self, project, shot, opts, cast):
        seconds = 5 if shot["duration_s"] <= 5 else 10
        return {"mode": "text", "size": "720p", "width": 720, "height": 1280, "frames": seconds * 24, "fps": 24,
                "seconds": seconds, "steps": None, "slots": [], "model_files": ["kling-v3"], "loras": []}

    def estimate(self, plan, first=False):
        return {"usd": 0.07 * plan["seconds"], "seconds": 120}

    def submit(self, job):            # POST the prompt, keep the task id
        return {"task": "…id from the API…"}

    def poll(self, handle):           # map the API's states to ours
        return {"state": "running", "progress": 40, "message": "rendering"}

    def fetch(self, handle, dest):    # download the MP4 to dest
        return {"job_id": handle["task"], "waited_s": 0, "rendered_s": 110, "cost_usd": 0.35, "cost_measured": True}

    def cancel(self, handle):
        return True
```

2. `config.py`, in `ENGINES["shots"]`: `{"id": "kling", "label": "Kling API (paid)", "ready": True, "module": "kling_api"},`
3. Restart. The engine is in the picker; estimate, budget rules, approval code, queue, takes and the
   provenance record all work. `tests/fake_engine.py` is a complete tiny engine to copy from, and
   `tests/test_engines.py: test_adding_an_engine_is_one_module_plus_one_config_entry` proves the two steps.

**The three engines today**

| id | File | Notes |
|---|---|---|
| `h3-runpod` | `lib/engines/h3_runpod.py` + `h3_graph.py` | Paid. Modes: `reference` (Ref2VA: cast portraits as `<Picture N>`, optional voice sample as `<Audio N>`, optional still), `first` (FL2VA: the still is the first frame), `text`. Automatic = reference when a cast member in the shot has a portrait, else first frame when there is a still, else text; each shot can override. Model / LoRA file names, sigma shifts and sizes are in `config.H3` and `config.H3_SIZES`. |
| `ltx-draft` | `lib/engines/ltx_local.py` + `engines_local/ltx25/` | Free. Starts the runner as its own process; the runner waits until the machine is quiet (≥ 62 GB free, careful model not loaded, Studio's image engine off), samples and decodes in two separate ComfyUI runs on port 8198, stops under 15 GB free, always stops its ComfyUI. Uses the prose prompt. |
| `h3-fw` | `lib/engines/h3_local.py` | Registered with `ready = False`; `submit()` refuses with "not set up yet". |

### The H3 prompt (`lib/h3_prompt.py`, `lib/h3_polish.py`)

H3 wants a structured prompt (official guides: `docs/VIDEO_PROMPT_WRITING_GUIDE_base_en.md` and
`…_ref_en.md` in the Hugging Face repository MiniMaxAI/MiniMax-H3). `h3_prompt.build()` writes it
from the shot card, deterministically:

- **text / first frame**: `integrated_multimodal_description: [Shot 1] …`, `overall_soundscape: …`,
  `non_diegetic_music: N/A`; first-frame prompts start with the fixed line
  `For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.`
- **reference**: six sections `subject_definitions / summary / retention_analysis / detailed_description /
  overall_soundscape / non_diegetic_music` with `<Subject N>` (a cast member), `<Picture N>`, `<Audio N>`.
- Speakers get `(S1)`, `(S2)` in the order they first speak; words go verbatim into `<d>[English] …</d>` - or
  `<d>[Japanese] …</d>` etc., the project's language (`plan["language"]`; `check()` refuses another tag);
  someone who is not in the picture "says in an off-screen voiceover"; music stays `N/A` unless the card's
  Sound field asks for music; `<Picture N>` / `<Audio N>` are numbered exactly like the uploaded files (`plan["slots"]`).

Two writers per project (`shot_opts.writer`): **Structured (rule-based)** = `build()` as it is;
**Structured + polish (local model)** = the fast local model rewrites the descriptive words only
(`h3_polish.polish`), and the result is used only if `h3_prompt.same_skeleton()` and `check()` find
nothing changed that must stay (sections, `<d>` blocks with their language tag, tags, speaker ids, `N/A` music) — otherwise
the rule-based text is used and the card says why. A user can also **edit and pin** the text per shot
(`shot["pins"]`); a pinned text is sent exactly as written and only has to match the files that are sent.
The phase-1 prose prompt (`shot["video_prompt"]`) stays the engine-neutral input; LTX uses it directly.
To change the wording: edit `lib/h3_prompt.py` and the exact strings in `tests/test_h3_prompt.py`.

### Spending safety (`lib/budget.py`, `lib/approval.py`, `lib/render.py`)

Before any paid batch, in this order:

1. **Live check**: Runpod balance + endpoint health (`engine.health()`). Unreachable or unhealthy → refused.
2. **Estimate**: takes × measured rates (`data/rates.json`, refined after every take and every batch).
3. **Rules**: refused when estimate > balance − $1 reserve (`config.RESERVE_USD`), or when this month's
   spend (`data/spend.jsonl`) + estimate > the monthly budget (Settings, default $25).
4. **Approval code**: 6 digits sent through the notification bot with the estimate; stored only as a salted
   hash together with the exact batch it approves; valid 15 minutes, single use, 3 wrong tries void it.
   Batches under the "no-code limit" (Settings, default $0.00 = always ask) skip the code.
5. When the code is typed, steps 1–3 run again (things may have changed), then the batch starts.

While a paid batch runs, the endpoint's idle timeout is raised to 90 s so one warm worker serves shot
after shot (`runpod.raise_idle`), and it is ALWAYS put back to 5 s (`engine.batch_end` in a `finally`;
`data/runpod_idle.json` is the guard file — if the app dies mid-batch, `server.startup_checks()` restores
the timeout at the next start).

How cost is measured: Runpod bills every second a worker is on (starting up + rendering + the gaps
between shots). Each take's cost = (seconds waited + seconds rendered, both reported by Runpod) × the
worker's per-second price, which is read from Runpod during the batch ("current spend per hour" minus
what the account spent before). The worker time besides the takes (gaps, failed or cancelled tries,
switching off) becomes one "adjust" line per batch in the ledger. The Runpod **balance is not used** for
this: it lags several minutes behind (in the first tests a batch looked 20% cheaper than it was).

### What happens when something goes wrong

| Situation | What the app does |
|---|---|
| Runpod unreachable / endpoint unhealthy | Request refused before any code is sent; banner in plain words + **Make free drafts on the local machine instead**. |
| Balance too low / monthly budget reached | Same: refused, banner, free-drafts button. |
| Wrong code | "wrong code (1 of 3 tries used)"; after 3 the request is void and the user gets a Notification message. Expired / reused codes are refused. |
| No GPU: job still IN_QUEUE after the limit (Settings, default 420 s) | The job is cancelled (it cost nothing), the shot is marked failed with the reason, the rest of the batch is "not made", free drafts are offered. |
| Worker crash / timeout / lost contact | One automatic retry for that shot, then it is marked failed and the batch goes on. Workflow errors are not retried. |
| Cancel | The running take is cancelled on the engine, the idle timeout is restored, finished clips are kept. |
| App restarted mid-batch | The batch is marked "interrupted", a take that was rendering is cancelled on Runpod, the idle timeout is restored, the LTX test ComfyUI is stopped. |
| The local machine is busy (LTX) | The draft waits up to 20 minutes and says what it is waiting for; then it fails with that reason. |
| Never | A free engine is never replaced by a paid one automatically; nothing is spent without the code. |

### What the clips are (read by Edit and Export)

- `shot["takes"]` = the takes of a shot, `shot["chosen"]` = the id of the take the movie uses (`timeline.chosen_take(shot)`).
- The file: `store.clip_path(pid, shot_id, take_id, "mp4")` (+ `"jpg"` poster, `"json"` full record).
- Clip facts: MP4, H.264 (yuv420p) + AAC, 24 fps. H3: 768×1344 / 1344×768 / 1024×1024 (or 544p / 480p), stereo 32 kHz,
  lengths of 17k+5 frames (a "5 s" shot is 124 frames = 5.17 s). LTX drafts: 512×896 etc., 8k+1 frames.
  The real length is counted in the file (`media.frame_count`), never taken from `duration_s`.

## Edit and Export (phase 3)

```
Edit screen (static/edit*.js)                       Export screen (static/export.js)
   │ GET  …/timeline        the view                    │ POST …/movie/render   → job "render"
   │ POST …/timeline {op}   one change = one Undo       │ POST …/package        → job "package"
   ▼                                                    ▼
lib/timeline_ops.py ─► lib/timeline.py            lib/movie_render.py ─► lib/fgraph.py ─► ffmpeg
        (clean, undo, build)   timeline.json            │        (argument list + graph file)
                 └──────────► lib/cut.py ◄──────────────┘── lib/package.py ─► nle.py ─► fcpxml.py, otio.py
                     exact frames: pieces, starts, joins, music, overlays, subtitle cues (lib/subtitles.py)
```

### The timeline (`lib/timeline.py`, file `timeline.json`)

```json
{"schema": 1,
 "video":  [{"id": "8hex", "shot": "<shot id>", "take": "<take id>" or null,     // null = placeholder (no clip yet)
             "src_s": 5.1667, "in_s": 0.0, "out_s": 5.1667,                      // source length · the part used
             "volume": 1.0, "fade_in_s": 0.0, "fade_out_s": 0.0,                 // 0–2 · fades: picture AND sound
             "transition_out": {"type": "cut|crossfade|dip", "s": 0.5}}],        // how it meets the NEXT clip
 "music":  [{"id", "file": "<id>.mp3", "name", "source": "studio|upload", "src_s", "start_s", "in_s", "out_s",
             "volume": 0.5, "fade_in_s", "fade_out_s", "duck": true}],
 "titles": [{"id", "kind": "opening|end|overlay", "text", "start_s", "duration_s", "position": "top|center|lower", "size": "s|m|l"}],
 "hidden": ["<shot id>"],                // shots removed from the timeline; "Build" leaves them out
 "settings": {"burn_subtitles": false, "fcpxml_version": "1.10", "mac_folder": ""}}
```

- **All times sit on frames** of 1/24 s (`lib/rtime.py`). Seconds in the JSON are for people; every calculation is in
  whole frames, audio in whole samples (2000 per frame at 48 kHz), so nothing drifts.
- **Everything passes `timeline.clean()`** when read and when saved: out-of-range numbers are clamped, unknown things dropped.
- **Change it only with** `with timeline.edit(pid) as tl:` — it locks, loads, saves, and puts the state before the change
  on the Undo pile (`timeline_undo.json`, 30 states; Redo is emptied by a new change). A change that changes nothing is no Undo step.
- **Build from storyboard** (`timeline.build`): clips already there keep their place and trims; a shot whose chosen take
  changed gets the new take (trims kept, cut down if the new clip is shorter); new shots go after the shot before them in the
  story; shots without a clip are **placeholders** (their still for `duration_s`); clips of deleted shots go away.
- **Music files** are copied into the project. A removed song's file is deleted only when neither the timeline nor Undo / Redo uses it.
- Reading a timeline never writes: a project that was never edited has no `timeline.json`.

### From timeline to frames (`lib/cut.py`)

`cut.plan(pid)` returns the list of **pieces** in playing order — an optional opening card, the clips / placeholders, an
optional end card — each with `start_f`, `len_f`, fades and its join to the next piece:

| Join | Picture and sound | Movie length |
|---|---|---|
| cut | the next piece simply follows | unchanged |
| crossfade (d) | the next piece starts d frames early; the two overlap and blend | d shorter |
| dip to black (d) | the first fades out for d/2, the next fades in for d/2 | unchanged |

A join is never longer than half of the shorter of its two pieces (and always an even number of frames).
Subtitle cues (`lib/subtitles.py`): a clip's dialogue lines share the clip in proportion to how long they take to say
(words, or characters for Japanese); the text shown is the line's `subtitle` when it has one, else the line; after trimming
or splitting, only the part of a line inside the used range is shown. There is no speech recognition.

### The render (`lib/fgraph.py`, `lib/movie_render.py`)

One ffmpeg process renders the whole movie. `fgraph.build()` writes the filter graph, `fgraph.command()` the argument list
(never a shell string). The graph is written to a file and read with `-/filter_complex graph.txt` (ffmpeg 7+; the older
spelling is `-filter_complex_script`, see `config.FFMPEG_GRAPH_FLAG`). The graph, piece by piece:

```
every piece i → [v<i>] and [a<i>]
  clip         [k:v] fps=24 → trim=start_frame:end_frame → tpad + trim=end_frame (exactly len frames, whatever the file)
                     → scale/crop or scale/pad to the preset size (lanczos) → setsar, yuv420p → fade in / out
               [k:a] aresample 48 kHz stereo → atrim by samples → apad + atrim (exactly len) → volume → afade
  placeholder  the still looped (or black) + a small "Shot 2.3 - not made yet" label · silence (anullsrc)
  card         black + drawtext lines · silence
runs of pieces joined by cut / dip:   concat=n=…:v=1:a=1 → settb=1/24        ("[rv0][ra0]")
runs joined by a crossfade:           xfade=transition=fade:duration:offset   +   acrossfade=ns=…
text on top (overlays, burned subtitles): one drawtext per line, switched on with enable='between(n,first,last)' → [vout]
music k:  atrim → volume → afade → adelay=<samples>S;  duck: sidechaincompress keyed by a copy of the dialogue
mix:      amix (dialogue first, normalize=0) → loudnorm → [aout]
```

- **Text never enters the graph**: every line goes into its own small file in the work folder and drawtext reads it with
  `textfile=…:expansion=none`, so quotes, `%`, `:` or `;` in a title cannot break the command. Font: the first file of
  `config.FONT_FILES` that exists (Noto Sans Bold on this machine); a text with Japanese / Chinese / Korean characters
  uses `config.FONT_FILES_CJK` instead (`fgraph.font_for`, Noto Sans CJK JP Bold on this machine).
- **Fit**: a clip whose shape is within 6% of the frame is scaled to fill and cropped (H3's 768×1344 into 1080×1920 loses
  1.6% at the sides); anything else gets black bars.
- **Loudness**: pass 1 runs the sound-only graph with `loudnorm … print_format=json` and reads the measured values; pass 2
  renders with `measured_*` + `linear=true` (target −14 LUFS, −1 dBTP, `config.LOUDNESS`). The quick preview uses one pass.
  A silent movie skips loudnorm. The result's real loudness is measured again (`ebur128`) and stored in the sidecar.
- **Running it**: `nice -n 10`, progress from `-progress pipe:1` (`out_time_us`), Cancel terminates ffmpeg, the work folder
  `exports/.work-<job>/` is always removed, one render at a time in the whole app, and a render waits while less than 15 GB
  of memory is free (`config.RENDER_MIN_FREE_GB`).
- **Presets** (`config.RENDER_PRESETS`): proxy 360p (the "Quick render preview", always `exports/preview.mp4`), Draft 480p,
  Standard 768p (the clips' own size — nothing is rescaled), High 1080p (lanczos upscale: bigger, not more detailed).
- Output: H.264 yuv420p + AAC 48 kHz stereo MP4, 24 fps, index first (`+faststart`), plus `<name>.json` (settings, length,
  size, loudness, source takes, music) and `<name>.srt`.

The exact graph of a small timeline is frozen in `tests/test_fgraph.py`; read it next to this section.

### Editor package (`lib/package.py`, `lib/nle.py`, `lib/fcpxml.py`, `lib/otio.py`)

A zip with one folder: `<Title>.fcpxml`, `<Title>.otio`, `<Title>.srt`, `README.txt`, `media/` (the chosen takes as they
are, and the music).

- **Layout for editing programs** (`nle.spine`): they put clips end to end and centre a transition on the cut, so every
  piece gives up half of each crossfade it takes part in. The pieces then touch without overlapping and still add up to
  the movie's length.
- **FCPXML** 1.10 (setting: 1.9; same elements for everything used here): `resources` (`format` with
  `frameDuration="100/2400s"`, one `asset` + `media-rep` per file, the built-in Cross Dissolve / Audio Crossfade / Basic
  Title effects) and `library > event > project > sequence > spine` with `asset-clip` (`offset`, `start`, `duration`,
  `audioRole="dialogue"`), `gap` (title cards, shots not made yet), `transition`; connected to them: music
  (`asset-clip lane="-1" audioRole="music"`), titles (`title lane="1"`), markers (dip to black, placeholders). Times are
  rational seconds on frames (`rtime.fcp`); a connected item's `offset` is in its parent's own time.
- **Media paths** are relative to the `.fcpxml` (`./media/shot-1-1-<take>.mp4`). Apple's reference says a `media-rep`
  `src` may be "a relative URL based on the location of the FCPXML document itself", so the unzipped folder works anywhere.
  If a Final Cut version refuses that: Edit settings → `mac_folder` writes absolute `file://` URLs instead, and the README
  explains relinking.
- **OTIO**: `Timeline.1 > Stack.1 > Track.1` (Video, Dialogue, one per song) with `Clip.1` + `ExternalReference.1`,
  `Gap.1`, `Transition.1` (`SMPTE_Dissolve`), `Marker.2` for titles; `RationalTime.1` at rate 24. Written by hand as JSON.
- **Checked how**: `tests/test_export_formats.py` parses both back; the FCPXML is validated against Apple's DTD for 1.9
  and 1.10 with `xmllint` when the DTD files are present (they are Apple's, so they are not in this repository: copies are
  in `/var/mnt/data/model-bench/moviemaker-phase3/dtd/`, originally from the CommandPost project on GitHub; set
  `FCPXML_DTD_DIR` to use another folder). `python3 -I tools/package_check.py <zip> <dtd folder>` checks a real package.
  **It has never been imported into a real Final Cut Pro or Resolve** — the effect ids for Cross Dissolve and Basic Title
  are the ones Final Cut writes itself, but only a real import proves them.

### Sharing (`lib/exports.py`, `lib/telegram_send.py`)

- **Add to the Studio library**: copies the MP4 to `config.STUDIO_VIDEO_DIR` with a `<file>.mp4.json` holding the
  same fields as Studio's `tools/publish_video.py` (`kind`, `model`, `model_label`, `host`, `prompt`, `aspect`, `w`, `h`,
  `frames`, `fps`, `duration`, `when` …). This is the only write outside the app's own folder. Never overwrites.
- **Send to Telegram**: `sendVideo` with `supports_streaming` through the Telegram bot (`config.TELEGRAM_SHARE`); above
  49 MB a smaller copy is made first. The token is read from its file, never logged; error messages quote only what
  Telegram answered. The browser asks before sending.

### How to add things

**A transition** (example: "wipe left").
1. `config.TRANSITIONS`: add `("wipe", "Wipe left")`.
2. `lib/cut.py: layout()`: add `"wipe"` where `"crossfade"` is listed if it overlaps (it does), so starts are counted right.
3. `lib/fgraph.py: _join()`: runs are split where `join == "crossfade"` — make that `in ("crossfade", "wipe")` and choose
   the xfade name: `xfade=transition=wipeleft` (ffmpeg's list: `ffmpeg -h filter=xfade`).
4. `lib/nle.py: spine()` treats it like a crossfade (a centred transition); `fcpxml.py` writes Cross Dissolve for it unless
   you add another effect.
5. `static/edit_player.js` needs nothing (the preview shows every overlap as a cut at its middle).
6. Add the expected text to `tests/test_fgraph.py` and a layout case to `tests/test_timeline.py`.

**A title style** (example: a bigger size, or yellow text).
- Size: `config.TITLE_SIZES` + `fgraph.TEXT_DIV` (font size = short side of the picture ÷ this) + `timeline.clean_title`
  (the allowed keys) + `fcpxml.TITLE_POINTS` + one CSS line `.stage .size-xl` in `static/edit.css`.
- Look (colour, box, shadow): the one `drawtext=` line in `fgraph.text()` — every title, placeholder label and burned
  subtitle goes through it. Position: the `top` dictionary there (`top`, `center`, `lower`, `sub`).

**A render preset**: one entry in `config.RENDER_PRESETS` (+ its id in `EXPORT_PRESETS` and in `store.EXPORT_RE` /
`exports.MOVIE_RE` / `server.EXPORT`, which only accept known names).

**A timeline change (op)**: `def _name(pid, tl, body)` in `lib/timeline_ops.py` + one entry in `OPS`. The browser calls
`MM.edit.op({op: 'name', …})` and gets the new view back.

**A property in the inspector**: a control with `data-k="<field>"` in `static/edit_inspector.js`, the field in the right
`*_FIELDS` tuple in `timeline_ops.py`, and its range in `timeline.clean_*()`.

### The Edit screen in the browser

- `edit.js` owns the state (`MM.edit`: `V` = the view from the server, `sel`, `t` = playhead in seconds, `zoom`) and sends
  every change as one op; the answer replaces `V` and everything is redrawn. While dragging, only the dragged block moves.
- `edit_player.js` plays the ORIGINAL clips back to back (two `<video>` elements take turns so the next clip is already
  loaded; one `<audio>` per song). It is approximate on purpose: crossfades are cuts at their middle, ducking is a volume
  drop while a clip with dialogue plays. The "Quick render preview" button runs the real renderer at 360p.
- Wide screens (≥ 900 px): player + inspector on top, timeline below. Phones: player and toolbar pinned on top, then rows
  (thumbnail, length, ▲▼ to reorder); the tapped row opens with the same controls as the inspector.
- Keys: space / K play-pause, ← → one frame (Shift: 1 s), J back 2 s, L play, S split, Delete remove, Ctrl/Cmd+Z undo,
  Shift+Ctrl/Cmd+Z or Ctrl+Y redo, Home / End, Esc unselect.

### Wardrobe (`lib/wardrobe.py`)

A character has `look` (face, hair, body) and an optional usual `outfit`; a scene has an optional `wardrobe`, a shot can
override it. `wardrobe.dress(cast, scene, shot)` returns a copy of the cast whose `look` ends with ", wearing …" — shot >
scene > usual outfit — and `build_still_prompt`, `build_video_prompt` and `h3_prompt.build` call it first. When a scene or
shot dresses someone differently, the H3 retention line keeps "face, hair and build" and says the clothing follows the
description. A character without `outfit` in a scene without `wardrobe` gives exactly the old prompt. Clothing written
inside an old character's Look stays there until the user moves it to "Usual outfit" on the Cast screen.

## Agent tools (phase 4, `mcp/`)

```
the agent (agent, stdio) ─┐
                      ├─► mcp/moviemaker_mcp.py (TOOLS, JSON-RPC) ─► mm_make.py / mm_shots.py ─► mm_api.py ──HTTP──► server.py
the agent (HTTP + token) ───┘        --http 127.0.0.1:8098 (not enabled)                              (GET / POST / PUT only)
```

- The MCP imports nothing from `lib/` and never opens a file in `data/`; it is a client of the API above, so the budget
  rules, the approval code and the adults-only check cannot be skipped from there. It sends no DELETE.
- Paid flow for an agent: `shots_estimate` → tell the user → `shots_request` (the app sends the Notification code; the MCP keeps
  only the request id in `~/.local/state/moviemaker/moviemaker-mcp.json`) → the user types the code in chat → `shots_confirm`.
- Answers are small on purpose (`summary`, `next`, no prompts, no whole project). Names instead of ids: `mm_api.project_id`,
  `find_shot`, `find_scenes`, `cast_ids`.
- Adding a tool: `mcp/README.md` "Changing the tools". Tests: `tests/test_mcp.py` with `tests/fake_app.py` (a pretend app).

## Things to know

- Voice preview and the voice list depend on Studio: `GET /api/v3/voicelab/voices` and
  `POST /api/movies/voice/preview` (+ `GET /movies/previews/<key>.wav`). The second one lives in Studio's
  `lib/studio_movie.py`.
- One Studio picture job runs at a time; stills are submitted one by one and wait their turn in Studio's queue.
- The careful model takes one request at a time (`llm._careful_lock`); a second script job gets "busy"
  and falls back to the fast model.
- A long script (3–5 minutes) is one model request; if it ever times out, split `script.write()` by scene.
- Studio keeps its own short history of jobs (Jobs page). Movie Maker deletes the picture files of its
  finished jobs but cannot remove the history lines over HTTP; they are labelled "Movie Maker · …" and
  roll off Studio's list by themselves.
- A character's voice for H3 is a saved Studio voice (`voice.id`). For a movie in another language pick a voice that speaks it.
- In a video prompt a cast member only gets "natural lip movement" when they are in the shot's
  `characters`; a speaker who is not on screen (or the narrator) is written as "says off screen".
