# Movie Maker

[![tests](https://github.com/jonlutu/moviemaker-public/actions/workflows/tests.yml/badge.svg)](https://github.com/jonlutu/moviemaker-public/actions/workflows/tests.yml)

A self-hosted web app for making short AI-generated films with local language models, a paid-or-free video
engine of your choice, and a built-in timeline editor. It walks a project through

**Cast → Story → Script → Storyboard → Shots → Edit → Export**

Written in plain Python (standard library only, no pip dependencies) and plain JavaScript (no build step).
JSON files on disk, no database. ~19k lines including ~4k lines of unit tests.

## Features

- **Cast, Story, Script, Storyboard** – characters with portraits and voices; a script written by a local LLM;
  editable shot cards with preview stills.
- **Shots** – each card becomes a video clip with sound. Pick an engine, see the estimated cost, confirm with a
  one-time approval code, watch the queue, compare takes.
- **Edit** – timeline editor: trim / reorder / split, crossfades, dips to black, music that ducks under speech,
  title cards, subtitles from the dialogue, undo/redo.
- **Export** – render Draft 480p / Standard 768p / High 1080p (ffmpeg, loudness-normalised), add to a library,
  send to Telegram, or build an **editor package** (zip with `.fcpxml` for Final Cut Pro, `.otio` for DaVinci Resolve, `.srt`).
- **Spend safety** – monthly budget, credit reserve, measured costs, approval codes (stored as salted hashes,
  single use, 15 minute TTL, 3 tries), tests that can never touch real data.
- **Multi-language dialogue + subtitles** – 11 spoken languages, per-line subtitles, CJK font handling.
- **Wardrobe, widescreen film look, shot direction** – per-scene outfits, cinematic 16:9 framing, eyeline / expression boxes.
- **MCP tools** – 18 tools so an AI agent can run the whole flow ([`mcp/README.md`](mcp/README.md)).
- **Safety** – text describing a minor is refused for every field that can reach a prompt; all characters are fictional adults.

## Architecture

```
browser (static/*.js) ──HTTP/JSON──▶ server.py (ROUTES) ──▶ lib/*.py ──▶ data/*.json + media files
                                                              ├─▶ lib/llm.py         OpenAI-compatible LLM gateway (127.0.0.1:8080)
                                                              ├─▶ lib/studio_api.py  optional Studio service (pictures, voices, music)
                                                              ├─▶ lib/engines/*      video engines (Runpod H3, local LTX draft, local H3 stub)
                                                              ├─▶ lib/render.py      ffmpeg render pipeline
                                                              └─▶ lib/approval.py    approval codes via a Telegram bot
```

Full data model, API list and "how to add an engine / screen / transition" are in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

| Path | Purpose |
|---|---|
| `server.py` | Web server: the ROUTES table and static files. No logic. |
| `config.py` | Every tunable number and list (ports, model names, lengths, genres, cost estimates). Secrets come from env vars / key files. |
| `lib/` | The logic, one small file per job. |
| `lib/engines/` | One file per video engine. |
| `engines_local/ltx25/` | Runner for free LTX-2.5 draft clips in a separate ComfyUI process (own README). |
| `static/` | The UI: `index.html`, `app.css`, one `.js` file per screen. |
| `mcp/` | MCP server + agent skill. |
| `tools/` | Browser checks, package checker. |
| `tests/` | ~290 unit tests (throw-away data folder). |
| `deploy/` | Example systemd unit. |

## Requirements

- Python 3.11+ (standard library only), **ffmpeg / ffprobe 7+**, **curl**.
- Rendering waits for 15 GB of free memory by default; on a smaller machine set `MOVIEMAKER_RENDER_MIN_FREE_GB` (e.g. `4`).
- Fonts: Noto Sans Bold; Noto Sans CJK for Japanese/Chinese/Korean subtitles (`config.FONT_FILES*`).
- **An OpenAI-compatible LLM endpoint** at `127.0.0.1:8080` (llama.cpp / llama-swap / Ollama gateway). Model names are in `config.LLM`.
- **A "Studio" HTTP service** at `127.0.0.1:8899` for pictures (Z-Image on ComfyUI), voices and a music library.
  This is a separate private service that is *not* included here; its small API surface is in `lib/studio_api.py`.
  Without it, portraits/stills/voice preview will not work (you can adapt `studio_api.py` to any image backend).
- For the paid engine: a Runpod serverless endpoint + network volume running the
  `runpod-h3-worker` image. **MiniMax H3 is licensed separately – check its terms before use.**
- For free drafts: a ComfyUI test copy with the LTX-2.5 models (see `engines_local/ltx25/README.md`).

## Setup

```bash
git clone <this repo> ~/moviemaker && cd ~/moviemaker
cp .env.example ~/.config/moviemaker/moviemaker.env     # fill in; create the folder first
mkdir -p ~/.config/moviemaker && chmod 700 ~/.config/moviemaker
# secrets live in files, mode 600:
#   runpod.key, runpod-s3.env, telegram-notify.token, telegram-share.token
python3 server.py                                         # http://127.0.0.1:8097/
# or: cp deploy/moviemaker.service ~/.config/systemd/user/ && systemctl --user enable --now moviemaker
python3 -m unittest                                       # run the tests
```

The server binds to loopback only. To reach it from other devices put it behind a VPN or an authenticated
reverse proxy; there is no built-in login.

## Money rules

- Nothing is spent without a one-time **approval code** sent through the notification bot (unless you set a no-code limit).
- Monthly budget (default $25) and a $1 credit reserve are enforced before every paid batch.
- If the paid engine is unavailable or refused, the app offers free drafts instead; it never switches from free to paid by itself.
- Real costs are measured per batch (`data/spend.jsonl`) and feed the next estimate.

## Security notes

- Every POST/PUT/DELETE needs the `X-Requested-By: moviemaker` header and a JSON body; ids are `^[a-z0-9]{6,16}$`;
  files are served from a fixed whitelist; uploads are validated with ffprobe.
- Keys are only read from files / environment and never logged or shown.
- `data/` (your characters and movies) is git-ignored. Back it up.

## License

MIT – see [`LICENSE`](LICENSE). Model weights and third-party services (MiniMax H3, LTX, Qwen, Runpod, Telegram) have their own terms.

## How this was built

Designed, reviewed and operated by Jonathan Lutu. Much of the implementation was written with AI coding agents working under rules I set: they propose, I review and approve, every change runs through CI on a clean machine, and repository access is least-privilege (per-repo deploy keys). Commits made with an agent carry a `Co-Authored-By` line.
