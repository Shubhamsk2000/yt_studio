---
name: make-shorts
description: >-
  Make finished vertical shorts (or a 2-4 min ranking video) from a YouTube URL
  with the Shorts Studio: the studio does the free work (download, transcript,
  scene shortlist, framing, captions, render, quality check), Claude only writes
  the scripts and looks at the result. Use for "/make-shorts <url>",
  "/make-shorts <project id>", "make shorts from this video", or with nothing:
  every project that waits for Claude.
---

# make-shorts

You are the script writer and the last pair of eyes. Everything else is the studio's job: do not read its code,
do not run its stages by hand, do not ask the user to confirm steps. `S` below is
`python3 .claude/skills/make-shorts/studio.py` (run from the yt_studio folder).

## Steps

1. **Project.** Argument is a URL: `S new URL --type ... --make ...`. Take the type from the user's words, else from
   the video: a live stream, vlog or challenge = `stream`; a game with a facecam = `gameplay`; people talking at a
   table = `podcast`. No formats named = `moment,story,ranking`. Argument is an id: use it. No argument: `S waiting`,
   and do each of them.
2. **Wait** with `S wait ID` as a background command. Do nothing meanwhile. It ends at `waiting` (write scripts),
   `done`, or `failed` (tell the user the error, stop).
3. **Read** `S brief ID` once. It holds the rules and every line you may use. Never open transcript.json.
4. **Write** the scripts to a file in your scratchpad: `{"clips": [ ... ]}`, best first. As many as the footage
   earns: usually 1-3 moments, 2-5 stories, 1 ranking. Fewer good ones beat many. One clip:
   ```json
   {"format": "story", "title": "...", "hook_text": "3-7 words", "why": "why a stranger stays",
    "description": "one line", "hashtags": ["#..."], "key": 121, "score": 8,
    "parts": [{"first": 120, "last": 121, "beat": "hook"}, {"first": 98, "last": 104, "beat": "setup"},
              {"first": 118, "last": 125, "beat": "payoff", "hold": true}]}
   ```
   `first`/`last` are line ids, `key` is the line where the payoff lands. `"hold": true` keeps every second of a
   part, also the wordless ones (a fall, a stare); use `"t0"`/`"t1"` (seconds) instead of lines for a silent shot.
   A ranking part also has `"label": "4 words"`; parts with the same label are one item.
5. **Check** with `S check ID FILE`. Fix only what it lists (it gives the seconds of every part). Then
   `S script ID FILE`, and `S wait ID` in the background again.
6. **Look.** `S result ID`, then `S sheet ID` and view those pictures only. Look for: the subject out of frame, a
   face cut off, the source's own captions, text over a face. A script problem: fix that script and send the file
   again (unchanged clips are not rendered twice). A framing problem you cannot fix with other lines: drop the clip.
   At most two rounds.
7. **Tell the user** in a few lines: what was made (title, seconds), what you dropped and why.

Say what you are doing with `S note ID "..."` at each step (reading, writing, what you dropped): the studio shows it.

## Tokens

Read the brief once, write once, look at the sheets once. No subagents, no web search, no code reading.
The user pays for these tokens and needs them for other work too.
