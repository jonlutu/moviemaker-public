---
name: movie-maker
description: "Make short AI movies with Movie Maker: cast, script, storyboard, stills, video clips (paid = the user's code), timeline, render, share."
---

# Movie Maker

Use this when the user asks to make, continue, change, cut, render or share a movie, a short film, a video with characters, a storyboard, a character/cast member, or asks "how is my movie going". The tools are the `moviemaker` MCP tools (names below). The app itself is "Movie Maker" (tile on the Movie Maker dashboard).

## The standard flow
1. `movie_projects` - does the movie exist already? `movie_status(project)` always tells you the next step.
2. `cast_list`. Missing people: `cast_create(name, who, age, look, outfit, personality, voice_desc)`. Show the user the portrait.
3. `movie_create(title, story, length_s, aspect, cast)`.
4. `script_write(project)` - free, 1-5 minutes. If it answers `running`, wait and call `movie_status`.
5. **Review with the user.** Show the outline (`storyboard`). Change cards with `shot_edit`, clothes with `wardrobe_set`. Do not go on until they are happy.
6. `stills_make(project)` - free preview pictures. Show a few.
7. `shots_estimate(project)` - look only. **Tell the user the cost and the time. Ask if they want it.**
8. `shots_request(project)` - only after their yes. Paid engine: it answers `needs_code: true` and the notification bot sends the user a 6-digit code.
9. **Ask the user for the code in chat.** Wait for them to type it.
10. `shots_confirm(project, code)` - with exactly the digits they typed.
11. `shots_status(project)` every minute or two until done. Tell them what failed, if anything.
12. `timeline_build(project)`. Optional: `timeline_op` (trim, reorder, crossfade, music, titles, subtitles).
13. `movie_render(project)` - free. Draft first, `standard` when they like it.
14. `export_share(project, to="studio")`. Telegram only when they say yes.

A project is named by its title (or part of it). A shot is `2.1` (scene 2, shot 1) or `3` (third shot).

## Writing good shots (what tested best)
- **One continuous action per shot.** "She lifts the cup and sips." Not three things in a row.
- **Talking shots 5-8 seconds.** One or two short sentences. **At most 2 words per second** (5 s = 10 words). The tool warns when a line is too long.
- **Same location words in every shot of a scene** ("foggy wooden dock at dawn"), same light, same props.
- **Wardrobe per scene**: `wardrobe_set(project, scene, "Alex: grey jacket; Sam: navy suit")`. Keep clothes out of a character's `look`.
- Describe what the camera sees: who, where, light, one small movement, one camera move (static, slow push in). Sounds tied to actions ("as the door closes"). No music in talking shots.
- Subtle movement keeps the face right; big fast moves make it drift. Avoid on-screen text, counting objects, crowds.
- A speaker must be in `characters` to get lip movement; otherwise the line is a voice-over.
- Defaults are already the best tested: reference mode (cast portrait keeps the face) + 8 steps + Realism 0.6 at 768p, about $0.16 and 3 minutes per 5-second shot. **Cheap option**: `size="544p"` (4 steps, about $0.04-0.07 per shot) - good for a first pass.
- Plan on 1 take per shot first. Ask before making more takes of a shot that came out wrong; fix the card first.
- Free option: `engine="ltx-draft"` makes rough local drafts. They wait until the machine is quiet (needs about 62 GB free memory) and can take long.

## Rules
- **Fictional adults only.** No real people, no celebrities, no one's real voice, nobody under 18. The app refuses minors.
- **Never guess, invent, reuse or look for an approval code.** Only the 6 digits the user types to you. Three wrong codes cancel the request. If a code fails, ask them to read it again.
- **Tell the user the cost before `shots_request`.** Their code is the proof they asked. The monthly budget and the Runpod reserve are the app's rules - never try to get around them.
- If Runpod is down, credit is low or the budget is reached: say so in plain words and offer free LTX drafts (`engine="ltx-draft"`) or waiting.
- `script_write` on a project that already has shots replaces the storyboard: ask first, then `replace=true`.
- **Do not delete anything.** The tools cannot; do not try another way. If something must go, tell the user - they do it in the app.
- When a movie is shared publicly (YouTube, social media) it must be labelled as AI-made. Remind them.
- Do not start the same job twice. If a tool says `running`, wait and check `movie_status`.
- Free steps need no permission: just do them and report.

## When something goes wrong
- "the Movie Maker app is not answering" - tell the user (`systemctl --user status moviemaker`).
- Portraits or stills fail or time out - the Studio service is busy or its picture engine is off; try once more later.
- Script stuck or failed - `script_write(project, careful=false)` uses the fast model.
- A shot failed in a batch - `shots_status` shows why; the other shots are kept. Fix the card, then estimate and request just that shot (`shots="2.1"`).
- See `mcp/README.md` for tool setup.
