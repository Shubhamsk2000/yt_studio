# yt_studio: YT Studio

The automated pipeline behind several YouTube Shorts channels. Long YouTube video (or your own file) → vertical 9:16
shorts with face tracking and word-by-word captions, made in each channel's own format and style, reviewed and
exported from one web app. Everything runs locally on CPU; an AI model (Gemini free tier by default)
picks the moments.

```mermaid
flowchart LR
    a["Link or file"] --> b["Download"] --> c["Transcribe"] --> d["AI finds<br/>moments"] --> e["Reframe<br/>to 9:16"]
    e --> f["Captions<br/>and effects"] --> g["Previews"] --> h{"You approve"} --> i["HD export"]
```

**New here, or not sure what to do? Read [How it works and what you do](docs/HOW_IT_WORKS.md)**: two flowcharts, the steps
for each video, and when Claude Code has to be open.

## Documentation

| Read this | For |
|---|---|
| [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) | **Start here**: flowcharts and what you have to do |
| This page | Setup and what the studio can do |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it works, with flow diagrams, and where to change things |
| [docs/REFERENCE.md](docs/REFERENCE.md) | Commands, project files, settings, API, code map, troubleshooting |
| [docs/DEPLOY.md](docs/DEPLOY.md) | Running it on AWS |
| [VIRAL_PLAN](docs/VIRAL_PLAN.md), [EDITOR_PLAN](docs/EDITOR_PLAN.md), [AI_MEMORY_PLAN](docs/AI_MEMORY_PLAN.md) | Plans and the reasons behind them |

After changing Python code, restart the server (`sudo systemctl restart studio`): it keeps running the old code until then.

## Setup (once)

```bash
sudo apt install -y ffmpeg
python3 -m venv .venv
PIP_CACHE_DIR=.cache/pip .venv/bin/pip install -e ".[dev]"
cp .env.example .env                 # add GEMINI_API_KEY
cd web && npm install --cache ../.cache/npm && npm run build && cd ..
.venv/bin/shorts doctor
```

## Studio (the web app)

```bash
.venv/bin/studio serve               # http://127.0.0.1:8000
```

Deploying to AWS and updating it after code changes: **[docs/DEPLOY.md](docs/DEPLOY.md)**.

- **New project**: paste a link or upload a file and make three choices.
  - **Kind of video**: stream / vlog, gameplay + facecam, or podcast (two people are stacked when the vertical frame
    can't hold both).
  - **What to make**: *One big moment* (one scene, 30-60 s), *Story cut* (hook, action, payoff from several shots,
    30-60 s), *Ranking* (a countdown; a short, or a 2-4 min 16:9 video).
  - **Who writes the script**: the free AI models, or **Claude Code**. With Claude the project stops at "Waiting for
    Claude"; run `/make-shorts <project id>` in Claude Code and follow it on the project page. `/make-shorts <link>`
    does all of it from the start.

  Every preview gets a **quality check** (length, leftover source captions, cut faces, empty or blurry picture).
- **Focus** (optional): **tell the AI what to look for** ("every time they talk
  about money"): *These first* picks those moments first plus the other strong ones, *Only these* picks just them
  (if nothing matches you still get the best moments). The note can
  be changed on the project page and the moments picked again (the transcript is reused).
- **Project page**: weighted overall progress with elapsed time and the current step's time left, **Stop** (finished
  steps are kept, Resume continues), Retry, **Re-render** with the current settings, delete (optionally with the
  exported files). Clips are grouped by format with their
  quality check. Approve or reject, edit title, hook, description and hashtags, export one or all approved, download
  all as one `.zip`. **Make again** changes the three choices. Rare settings are under **Advanced**.
- **Clip editor** (click a preview): the full 16:9 clip with the window that becomes the short drawn on top, next to
  a live 9:16 preview. Drag the window to move it, drag its edges to make it wider (9:16 fills the screen; 3:4,
  13:16, 1:1 ... up to the whole 16:9 frame are shown full-width over a blurred copy of the video). Every change is a
  keyframe: the window moves smoothly between keyframes and jumps at camera cuts; shots without keyframes keep the
  automatic framing. A wider window can keep following faces. Also: hook text, banner, title, approve/reject,
  undo/redo, Shorts safe zones, and the pauses that pacing removes on the timeline. Saving re-renders that clip.
  The hook banner can be dragged up or down on the live preview (or set with a slider; Reset = the Settings position).
  **Trim start / end** plays the clip with 5 s before and after it, with the transcript there: drag the start/end
  handles, nudge them, or start/end the short at a line. Saving re-frames, re-captions and re-renders that clip;
  keyframes move with the footage. Need more than 5 s? Save and open it again.
  Keyframes live in `framing/<clip>.json` (the face analysis is never changed: "Reset" removes keyframes).
- **Settings**: moment picking, captions, hook banner, pacing, layout defaults, export quality, download. Saved to
  `configs/shorts.local.yaml` (git-ignored) on top of `configs/shorts.yaml`; every value is validated before it is
  saved, and each can be reset to the `shorts.yaml` default. **Channel card** (tab): name, handle, picture and theme
  of the tweet-card background.
- **System**: setup checks, the worker queue, AI model status, and disk usage per project (delete from there).

Heavy work runs through one background queue (one task at a time: the pipeline is CPU and RAM bound); the nav shows
what is running. `shorts serve` starts the same Studio.

## Shorts written by Claude Code

`/make-shorts` is a skill in [.claude/skills/make-shorts](.claude/skills/make-shorts/SKILL.md). The studio does the
free work (download, transcript, a shortlist by the free AI, framing, captions, render, quality check); Claude reads one
short brief, writes the scripts and looks at the finished shorts. The rules both writers follow are in
[configs/script_rules.md](configs/script_rules.md): change them there, no code needed.

## Headless

```bash
.venv/bin/shorts make <url>          # the whole pipeline
.venv/bin/shorts export <video_id>   # approved clips (--rank 1 --rank 3, or --all)
```

The AI picks moments (find pass + editor pass, YouTube "Most replayed" data when available), 9:16 reframing with
face tracking (facecam-over-gameplay gets a split layout), tightened pauses, word-by-word captions, an on-screen hook,
loudness at −14 LUFS. When the source has its own captions
burned in along the bottom, that strip is cropped away (`captions.hide_source` in `src/shorts/config.py`). Finished files: `data/shorts/exports/<video>/` (each `.mp4` with a `.txt` holding the title,
description and hashtags).

Long videos and live streams (up to 36 h): when the whole video wouldn't fit comfortably (`download.mode: auto`),
only its audio is downloaded for transcription and picking, then only the picked clips' video, each into its own
file (`workspace/<id>/sources/`). Smaller videos are downloaded whole, the clips are cut out, and the full download
is deleted. Whisper saves each 30 min chunk as it goes, so a stopped job resumes where it was.

## Channels

Manage them on the **Channels** page: add one from a template (funny creators, gameplay, Hindi creators, Hindi or
English podcasts, or blank), edit it with a live preview, start a project for it. Each channel is one file,
`data/channels/<id>.yaml` (not tracked by git; on first start it's seeded from the starters in `configs/channels/`).
A new project is made for a channel (New project dialog), and the channel decides:

- **format**: `moments` (one continuous stretch per short, pauses cut) or `story` (each short is one whole
  incident condensed into 22–55 s: hook → build-up → payoff → reaction, cut from 8-16 pieces of 1-4 s in order;
  silent footage is cut out, and a cut that is still slow or too short goes back to the AI once)
  Story channels also get up to 2 **mix** shorts per video (`mix_max` in `src/shorts/config.py`, 0 = none): 4-6
  different moments from all over the video, numbered on screen ("#1 CURSED PICTURES"). They need at least 4 stories.
  A mix can be edited like any clip, except that it can't be trimmed.
- **style**: `clean` (plain cut) or `viral` (action notes like `*TIPS $1,000*`, slow zoom, punch-ins, soft cuts on
  beat changes, a slow-motion instant replay, punchier colours, the channel handle)
- **niche, creators, title style, example titles, hashtags**: told to the AI when it picks and titles shorts
- **settings**: any `configs/shorts.yaml` section, overridden for this channel's projects only (e.g. loudness,
  caption font)

Transcription is English only for now: a channel's language setting is saved but not used yet.

Adding a channel (gameplay, Hindi podcasts, ...) is adding a file; projects list and filter by channel.
Story shorts are checked by a video model (Gemini watches each condensed cut at 1 fps / 240p) which places the
action notes on what really happens and picks the replay moment; without it the notes come from the transcript.
No sound effects are added. Add music in YouTube when uploading. The channel analysis and the
plan behind this are in [docs/VIRAL_PLAN.md](docs/VIRAL_PLAN.md).

## Compilations

On the Projects page: **make a compilation**, type what it's about ("top 5 times Speed got humbled", "funniest
moments") and pick a channel. You get one Short made of 4–6 moments from every video you've already processed:

1. **Pick moments**: the archive is every project's picks (rejected ones and mixes left out; approved ones and the channel's
   own videos first). The AI shortlists the picks that fit the theme, then cuts each one to a tight 4–16 s stretch
   (setup, punchline, reaction) and puts them in order: a **countdown** (`#5 … #1`, the best last) or a **montage**.
2. **Join moments**: each stretch is cut from its project's clip video (fetched again if it's gone), evened out
   (1080p, frame rate, loudness) and joined into one `source.mp4` with its transcript lines.
3. Then the usual reframe, captions and render. The channel's edit style applies, with a soft cut at every
   moment change. Moments that all come from one kind of video keep its layout (e.g. the facecam on top).

The project page shows the theme and where each moment comes from; **Edit** changes the theme, format or count and
**Pick again** asks for a different selection. Review, export and the editor work as for any project.
Code: `src/shorts/stages/compile.py`.

## AI providers

Every AI call goes through `src/common/llm.py`; how each provider is called lives in `src/common/llm_providers.py`
(Gemini, or any OpenAI-compatible API such as NVIDIA NIM, OpenRouter, Groq, Ollama). Choose the provider per task in
**`configs/llm.yaml`**: no code changes. The model picker in Studio saves its choice to `configs/llm.local.yaml`.

When a model fails (quota, overload, retired model, refused key) the next one is tried: the task's provider's
other models and keys first, then every other provider with a key set (`fallback:` in `llm.yaml`). Extra keys for
one provider go in `.env` as `GEMINI_API_KEY_2`, `GEMINI_API_KEY_3`... If every AI fails, picking stops with the
reason and a Retry; rough offline picks (loudness / transcript rules) only happen with `select.offline_fallback: true`.

## Layout

```
src/common/       shared: AI doorway (llm.py) + providers (llm_providers.py), ffmpeg helpers, job lock, runner, paths
src/studio/       the Studio server: mounts /api/shorts, queue status, serves web/studio
src/shorts/       the app: stages/ (download, transcribe, select, sources, reframe, captions, render), server.py (API),
                  settings.py (what the Settings page may change), card.py (tweet card), cli.py
configs/          shorts.yaml, llm.yaml (+ *.local.yaml written by Studio, git-ignored)
web/studio/       the React app: src/kit (components, theme, polling, toasts), src/shorts, src/app (shell, settings, system)
data/             all media (git-ignored): shorts/{uploads,workspace,exports}
tests/            shorts/, common/
.cache/           models, pip/npm caches, Hugging Face (git-ignored)
```

UI development with hot reload: `studio serve`, then `cd web && npm run dev` (http://localhost:5173, proxies `/api`).
