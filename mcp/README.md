# Movie Maker MCP tools

An [MCP](https://modelcontextprotocol.io) server that lets an AI agent run Movie Maker end to end: create
characters, write a script, edit the storyboard, make stills and clips, cut and render the movie.
The tools only talk to the app's own HTTP API on `127.0.0.1:8097`, so every rule of the app (budget,
approval codes, safety checks) stays in charge. Python standard library only.

| File | What it is |
|---|---|
| `moviemaker_mcp.py` | The server: tool list (names, descriptions, inputs), JSON-RPC over stdio, optional HTTP mode. |
| `mm_api.py` | The one door to the app: HTTP calls, "title or id" lookups, waiting for jobs. |
| `mm_make.py` | Tools for projects, cast, script, storyboard, stills (all free). |
| `mm_shots.py` | Tools for clips (estimate → request → code → confirm), timeline, render, share. |
| `moviemaker-mcp.service` | Example systemd user unit for the HTTP mode. **Not installed by default.** |
| `agent-skill/movie-maker/SKILL.md` | An agent skill describing the workflow and prompt-writing rules. |

## The tools (18)

`movie_projects` · `movie_status` · `cast_list` · `cast_create` · `movie_create` · `script_write` ·
`storyboard` · `shot_edit` · `wardrobe_set` · `stills_make` · `shots_estimate` · `shots_request` ·
`shots_confirm` · `shots_status` · `timeline_build` · `timeline_op` · `movie_render` · `export_share`

Every answer is small JSON with a one-line `summary` and a `next` hint. A project can be named by
title, part of the title, or id; a shot as `2.1` (scene 2, shot 1), `3` (third shot) or id.

### Example calls

```text
movie_create(title="Demo", story="Two characters meet.", length_s=45, aspect="wide", cast=["alex"])
shot_edit(project="Demo", shot="1.2", dialogue="Alex: We should go.", duration_s=5)
wardrobe_set(project="Demo", scene=1, text="Alex: grey jacket; Sam: navy suit")
shots_estimate(project="Demo", size="544p")  ->  shots_request(...)  ->  shots_confirm(project, code)
timeline_op(project="Demo", op="title_add", kind="opening", text="Demo")
```

## Money and safety rules (do not weaken these)

- Free steps (cast, script, storyboard, stills, local drafts, timeline, render, library copy) run at once.
- A paid batch goes through the app's own checks: live Runpod balance, reserve, monthly budget.
  Then the app sends the user a 6-digit code through the notification bot. `shots_request` answers
  `needs_code: true`; the agent asks the user for the code in chat; `shots_confirm(project, code)` passes it on.
- The MCP cannot find a code by itself: it never reads the app's `data/` folder or any log, it refuses
  anything that is not exactly 6 digits before the app sees it, and it never hands on the `test_code`
  field the app adds in its own test mode. Three wrong codes cancel a request.
- A second `shots_request` while a code is waiting does not send a second message (unless `again=true`).
- A batch under the user's "no-code limit" (Settings, default $0 = always ask) starts without a code.
- Nothing is deleted: the MCP makes no DELETE request. `script_write` on a project that already has a
  storyboard needs `replace=true`.
- `export_share(to="telegram")` needs `user_said_yes=true`.
- A new character gets a stock voice, never a cloned voice.

## Try it by hand

```bash
cd mcp
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"movie_projects","arguments":{}}}' \
  | python3 moviemaker_mcp.py
cd .. && python3 -m unittest tests.test_mcp     # uses tests/fake_app.py, never the real app
```

## Register with an agent (stdio)

Most MCP-capable agents accept a config like:

```yaml
mcp_servers:
  moviemaker:
    command: /usr/bin/python3
    args: ["/path/to/moviemaker/mcp/moviemaker_mcp.py"]
    timeout: 1200
```

Copy `agent-skill/movie-maker/SKILL.md` into the agent's skills folder so it knows the workflow.

## HTTP mode (agent on another machine)

```bash
cp mcp/moviemaker-mcp.service ~/.config/systemd/user/
# edit the paths in the unit if the repo is not in ~/moviemaker
systemctl --user daemon-reload && systemctl --user enable --now moviemaker-mcp
curl -s http://127.0.0.1:8098/health          # {"ok": true, "app": "moviemaker-mcp"}
```

The first start creates `~/.config/moviemaker/moviemaker-mcp.token` (random, mode 600; never printed or logged).
Requests need `Authorization: Bearer <token>`. The server refuses to listen on anything but `127.0.0.1`; expose
it to the other machine through a private network or an authenticated reverse proxy of your choice. In answers, `portrait` / `file`
are paths on the server; a remote agent should use the `portrait_url` / `url` links instead.
To rotate the token: delete the token file, restart the service, update the agent's configuration.

## Changing the tools

- A tool = one function in `mm_make.py` or `mm_shots.py` that takes the arguments dict and returns a dict with
  `ok`, `summary`, `next`, plus one entry in `TOOLS` in `moviemaker_mcp.py`. Raise `Oops("plain words", "what to do next")` for problems.
- Use `api.project(ref)`, `api.find_shot(p, ref)`, `api.cast_ids(names)` so names and numbers keep working.
- Keep answers small: no whole project, no prompts. Add the tool's case to `tests/fake_app.py` and `tests/test_mcp.py`.
- Never add a tool that deletes, reads `data/` directly, or confirms a batch without the code argument.
