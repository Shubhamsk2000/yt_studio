# YT Studio reference

Lists to look things up in. For how it all fits together, with diagrams, see [ARCHITECTURE.md](ARCHITECTURE.md).

- [Commands](#commands)
- [Project files](#project-files)
- [Other data](#other-data)
- [Settings files](#settings-files)
- [Channel file](#channel-file)
- [Web pages](#web-pages)
- [API](#api)
- [Code map](#code-map)
- [Tests](#tests)
- [Something is wrong](#something-is-wrong)

## Commands

Run these from the project folder.

| Command | What it does |
|---|---|
| `.venv/bin/studio serve` | Start the web app on http://127.0.0.1:8000. Options: `--host`, `--port` |
| `.venv/bin/shorts serve` | The same |
| `.venv/bin/shorts doctor` | Check that ffmpeg, fonts, keys and disk space are fine |
| `.venv/bin/shorts make <url or file>` | The whole pipeline. `--focus "..."` says what to look for, `--only` picks just that |
| `.venv/bin/shorts download <url or file>` | Only the download. `--force` does it again |
| `.venv/bin/shorts transcribe <id>` | Only the transcript. `--force` does it again |
| `.venv/bin/shorts select <id>` | Find moments, then everything up to the previews. `--force` asks the AI again |
| `.venv/bin/shorts export <id>` | Export the approved clips in HD. `--all`, or `--rank 1 --rank 3` |
| `.venv/bin/shorts debug-reframe <id> [rank]` | A test video that shows the faces, the crop window and the camera cuts |

`<id>` is the folder name in `data/shorts/workspace/`. For YouTube it is the video's id.

On the server, where the app runs as a service:

| Command | What it does |
|---|---|
| `sudo systemctl restart studio` | Restart. Needed after changing Python code. It interrupts a running job |
| `systemctl status studio` | Is it running? |
| `journalctl -u studio -f` | Follow the log |

Scripts you run on your laptop (details in [DEPLOY.md](DEPLOY.md)): `scripts/tunnel.sh` opens the server's studio,
`scripts/deploy.sh` ships new code, `scripts/fetch-exports.sh` downloads finished shorts, `scripts/sync-settings.sh`
copies keys, settings and cookies, `scripts/send.sh` uploads videos, `scripts/ssh.sh` logs in.

## Project files

Everything about one project is in `data/shorts/workspace/<id>/`.

| File or folder | What it holds | Safe to delete? |
|---|---|---|
| `job.json` | State, stages, progress, export state | No |
| `log.jsonl` | What happened, step by step | Yes |
| `meta.json` | Title, length, size, frame rate, download mode | No |
| `info.json` | YouTube description, chapters, "Most replayed" | Yes, fetched again |
| `layout.json` | This project's choices: channel, kind of video, facecam layout, clip length | No, those are your choices |
| `focus.json` | Your focus note | No, it is your note |
| `compilation.json` | Compilations only: the theme and the chosen moments | No |
| `source.*`, `source_audio.*` | The download. Deleted once every clip has its own file | – |
| `audio.wav` | The whole soundtrack, for Whisper and loudness | No |
| `transcript.json` | Sentences and words with their times | Slow to make again |
| `signals.json` | Loudness of the whole video | Yes |
| `selection.json` | **The clips:** times, titles, hooks, scores, pieces | No, it includes your text edits |
| `shortlist.json` | The scenes the free AI listed | Yes, asks the AI again |
| `script.json` | The scripts, and who wrote them | No |
| `qa.json` | Quality check of each preview | Yes |
| `reviews.json` | Approved and rejected clips | No, those are your choices |
| `llm_cache/` | Saved AI answers | Yes, but asking again uses your quota |
| `sources/` | Each clip's own video, and `index.json` with its position in the source | Yes, downloaded or cut again |
| `reframe/` | Automatic framing of each clip | Yes |
| `framing/` | Your framing from the clip editor | No, that is your work |
| `edits/` | Kept parts, effects and crop of each clip | Yes |
| `captions/` | Captions, hook banner and notes (`.ass`) | Yes |
| `clips/` | Previews | Yes |
| `final/` | HD renders | Yes |
| `thumbs/`, `editor/` | Small pictures and videos for the web app | Yes |
| `.lock` | Which process is working on this project | Only if nothing is running |

"Yes" means the studio can make it again. After deleting something, press Re-render on the project.

To delete a whole project, use the web app.

### Main fields of a clip in `selection.json`

| Field | Meaning |
|---|---|
| `id` | Made from the clip's time range, so the same range keeps the same id (and its review) |
| `mode` | `moment`, `story` or `mix` |
| `start`, `end` | Seconds in the source video. For a mix: seconds on its own timeline, from 0 |
| `pieces` | Parts that are kept, in order |
| `beats` | What each piece is: hook, build, payoff, reaction |
| `segments` | Mixes only: the source ranges, in playing order |
| `chapters` | Compilations only: where each moment starts, and its number |
| `actions`, `key_t`, `replay` | Action notes, the key moment, the part replayed in slow motion |
| `score`, `scores` | Overall score and its four parts, 0-10 |
| `title`, `hook_text`, `description`, `hashtags` | The texts. `hook_text` is the banner on the video |
| `show_hook`, `hook_y` | Banner on or off, and its height if you moved it |
| `heat` | How much viewers replayed this part, 0-1 |

The full definitions are in [models.py](../src/shorts/models.py).

`selection.json` has `"source": "gemini"` whenever an AI picked the clips, even when another provider answered. The
`model` field has the real model.

## Other data

| Path | What it holds |
|---|---|
| `data/channels/<id>.yaml` | Your channels. Deleted ones move to `data/channels/.deleted/` |
| `data/shorts/exports/<title>-<id>/` | Finished shorts: `NN-title.mp4` and `NN-title.txt` |
| `data/shorts/uploads/` | Videos you uploaded in the web app |
| `data/shorts/cookies.txt` | YouTube cookies. Private: treat it like a password |
| `data/shorts/avatar.png` | Picture on the channel card |
| `.cache/` | Whisper, the face and text detection models, package caches |

`data/` and `.cache/` are not in git. The only thing in `data/` that can't be made again is your own work: channels,
reviews, text edits and framing.

## Settings files

| File | In git? | Who changes it |
|---|---|---|
| [src/shorts/config.py](../src/shorts/config.py) | yes | Developers. Every setting, its default and what it does |
| [configs/shorts.yaml](../configs/shorts.yaml) | yes | You, for every channel |
| `configs/shorts.local.yaml` | no | The Settings page |
| `data/channels/<id>.yaml` | no | The Channels page |
| [configs/channels/](../configs/channels/) | yes | Starter channels, copied to `data/channels/` once |
| [configs/llm.yaml](../configs/llm.yaml) | yes | You: which AI does what |
| `configs/llm.local.yaml` | no | The model picker |
| `.env` | no | You: API keys. See [.env.example](../.env.example) |

Sections of `shorts.yaml`:

| Section | About |
|---|---|
| `download` | Quality, whole video or only the clips, disk limits, cookies |
| `transcribe`, `sentences` | Whisper model, chunk length, how sentences are split |
| `select` | Models, clip length, minimum scores, number of clips, story and mix limits |
| `reframe` | Face tracking, camera cuts, facecam layout, background |
| `captions`, `hook` | Look and position of the captions and the hook banner. `captions.hide_source` crops the video's own captions |
| `pacing` | Which pauses are cut |
| `cold_open` | Start with a flash of the payoff (off by default) |
| `style` | Effects. Normally set by the channel's style |
| `preview`, `export` | Size, quality and frame rate of the two kinds of render |
| `audio` | Loudness, rumble filter |
| `card` | The tweet card background |

API keys in `.env`: `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`. Add spare keys as
`GEMINI_API_KEY_2`, `GEMINI_API_KEY_3` and so on.

## Channel file

`data/channels/<id>.yaml`. Edit it on the Channels page. An example is
[besteditspage.yaml](../configs/channels/besteditspage.yaml).

| Field | What it does |
|---|---|
| `name`, `handle`, `url` | The channel. The handle is shown small on the video when `watermark` is on |
| `niche`, `creators` | Told to the AI when it picks |
| `format` | `moments` or `story` (story also makes mixes) |
| `style` | `clean` or `viral` |
| `video_type` | `gameplay`, `talking`, `podcast` or `other`. Only `gameplay` looks for a facecam box |
| `title_style`, `title_examples` | How titles are written |
| `hashtags` | Used for the uploads |
| `language` | Saved, but not used by the transcription yet |
| `sources` | YouTube channels you clip from. A note for you, nothing reads it yet |
| `settings` | Any section of `shorts.yaml`, only for this channel |

## Web pages

| Address | Page |
|---|---|
| `/` | All projects, new project, new compilation |
| `/jobs/<id>` | One project: progress, console, clips, review, export |
| `/jobs/<id>/clips/<clip>` | Clip editor |
| `/channels`, `/channels/<id>` | Channels |
| `/settings` | Settings and the channel card |
| `/system` | Setup checks, queue, AI status, disk use |
| `/api/docs` | The API, to try out |

## API

Everything below starts with `/api/shorts`. The three status and model routes at the end are the exception.

An error answers with `{"detail": "a readable sentence"}`. `409` means the project is busy or not that far yet.

**Projects**

| Route | What it does |
|---|---|
| `GET /jobs` | All projects |
| `POST /jobs` | New project from a link |
| `PUT /uploads/{name}` | New project from an uploaded file |
| `GET /probe` | Details of a link, before starting |
| `GET /jobs/{job_id}` | One project |
| `DELETE /jobs/{job_id}` | Delete it. `?exports=true` also deletes its exported shorts |
| `POST /jobs/{job_id}/stop` | Stop |
| `POST /jobs/{job_id}/retry` | Retry or resume |
| `POST /jobs/{job_id}/reselect` | Re-pick moments |
| `PUT /jobs/{job_id}/plan` | Change kind of video, what to make or who writes, and write the scripts again |
| `GET /jobs/{job_id}/brief` | What Claude Code reads before writing |
| `PUT /jobs/{job_id}/script` | Scripts from Claude Code. `dry: true` only checks them |
| `POST /jobs/{job_id}/note` | A line from Claude for the activity log |
| `POST /jobs/{job_id}/rerender` | Re-render with the current settings |
| `PUT /jobs/{job_id}/focus` | Change the focus note |
| `GET`, `PUT /jobs/{job_id}/layout` | Facecam layout and background |
| `GET /jobs/{job_id}/log` | Activity log |
| `GET /jobs/{job_id}/transcript` | Transcript |
| `GET /jobs/{job_id}/source` | The full video, while it is kept |

**Clips**

| Route | What it does |
|---|---|
| `GET /jobs/{job_id}/clips` | All clips with scores, reviews and links |
| `PATCH /jobs/{job_id}/clips/{clip_id}` | Change title, hook, description, hashtags |
| `PUT /jobs/{job_id}/clips/{clip_id}/review` | Approve, reject or clear |
| `PUT /jobs/{job_id}/reviews` | The same for several clips |
| `GET /jobs/{job_id}/clips/{clip_id}/video` | Preview |
| `GET /jobs/{job_id}/clips/{clip_id}/thumb` | Still picture |
| `GET /jobs/{job_id}/clips/{clip_id}/final` | HD version |

**Clip editor**

| Route | What it does |
|---|---|
| `GET /jobs/{job_id}/clips/{clip_id}/editor` | What the editor draws |
| `GET`, `POST /jobs/{job_id}/clips/{clip_id}/proxy` | The small 16:9 video. POST prepares it early |
| `PUT /jobs/{job_id}/clips/{clip_id}/framing` | Save the framing |
| `GET`, `PUT /jobs/{job_id}/clips/{clip_id}/trim` | Read or change start and end |
| `GET /jobs/{job_id}/clips/{clip_id}/trim/proxy` | The clip with 5 seconds before and after |

**Export**

| Route | What it does |
|---|---|
| `POST /jobs/{job_id}/export` | Export the approved clips, or the ones you list |
| `POST /jobs/{job_id}/export/stop` | Cancel |
| `GET /jobs/{job_id}/exports.zip` | All exported clips in one file |

**Compilations**

| Route | What it does |
|---|---|
| `POST /compilations` | New compilation |
| `GET /jobs/{job_id}/compilation` | Its theme and moments |
| `PUT /jobs/{job_id}/compilation` | Change the theme, or pick again |
| `GET /jobs/{job_id}/cover` | Picture for its card |

**Channels, settings, system**

| Route | What it does |
|---|---|
| `GET`, `POST /channels` | List, add |
| `PUT`, `DELETE /channels/{channel_id}` | Change, remove |
| `GET /channels-meta` | Styles, formats and templates to choose from |
| `GET`, `PUT /settings` | Settings page |
| `GET`, `PUT /settings/card` | Channel card |
| `PUT /settings/avatar` | Channel card picture |
| `GET /settings/card/preview` | Picture of the card |
| `GET /system` | Setup checks |
| `GET /storage` | Disk use per project |
| `GET /api/status` | Queue, disk, memory, AI route. The web app asks for it all the time |
| `GET`, `PUT /api/ai/shorts` | The model picker |

## Code map

**`src/common/`, shared helpers**

| File | What it does |
|---|---|
| [llm.py](../src/common/llm.py) | The one way to call an AI: routing, retries, fallback, saved answers |
| [llm_providers.py](../src/common/llm_providers.py) | How to talk to Gemini and to OpenAI-style APIs |
| [runner.py](../src/common/runner.py) | The queue |
| [proc.py](../src/common/proc.py) | Run a heavy step in its own process |
| [lock.py](../src/common/lock.py) | One process per project |
| [progress.py](../src/common/progress.py) | Progress messages for the web app and the terminal |
| [ffmpeg.py](../src/common/ffmpeg.py) | ffmpeg and ffprobe helpers |
| [paths.py](../src/common/paths.py), [jsonio.py](../src/common/jsonio.py), [sysinfo.py](../src/common/sysinfo.py) | Folders, JSON files, disk and memory |

**`src/shorts/`, the app**

| File | What it does |
|---|---|
| [pipeline.py](../src/shorts/pipeline.py) | The seven stages and their order |
| [server.py](../src/shorts/server.py) | API, project states, the worker |
| [cli.py](../src/shorts/cli.py) | The `shorts` command |
| [config.py](../src/shorts/config.py) | Every setting, and how the layers are combined |
| [settings.py](../src/shorts/settings.py) | Which settings the Settings page shows |
| [models.py](../src/shorts/models.py) | The data saved between stages |
| [channels.py](../src/shorts/channels.py) | Channels and their templates |
| [editor.py](../src/shorts/editor.py) | Clip editor: preview data, trim, saving |
| [export.py](../src/shorts/export.py) | HD export and the upload text |
| [card.py](../src/shorts/card.py) | Tweet card picture |
| [health.py](../src/shorts/health.py), [joblog.py](../src/shorts/joblog.py), [text.py](../src/shorts/text.py) | Setup checks, project log, grouping words into sentences |

**`src/shorts/stages/`, the pipeline**

| File | What it does |
|---|---|
| [download.py](../src/shorts/stages/download.py) | YouTube or local file |
| [transcribe.py](../src/shorts/stages/transcribe.py) | Whisper |
| [signals.py](../src/shorts/stages/signals.py) | Loudness and reactions |
| [select.py](../src/shorts/stages/select.py) | Moments, and the start of "Find moments" for every format |
| [story.py](../src/shorts/stages/story.py) | Stories, and the video AI that watches them |
| [mix.py](../src/shorts/stages/mix.py) | Mixes |
| [script.py](../src/shorts/stages/script.py) | Moment, story and ranking scripts: shortlist, free writer, checks, Claude's brief |
| [qa.py](../src/shorts/stages/qa.py) | Quality check of finished previews |
| [compile.py](../src/shorts/stages/compile.py) | Compilations: pick from the archive and join |
| [sources.py](../src/shorts/stages/sources.py) | Each clip's own video file |
| [reframe.py](../src/shorts/stages/reframe.py) | Cuts, faces, facecam, text, the video's own captions |
| [framing.py](../src/shorts/stages/framing.py) | Your framing on top of the automatic one |
| [pacing.py](../src/shorts/stages/pacing.py) | Which pauses are cut |
| [captions.py](../src/shorts/stages/captions.py) | Captions, hook banner, notes |
| [fx.py](../src/shorts/stages/fx.py) | When each effect happens |
| [canvas.py](../src/shorts/stages/canvas.py) | Blurred background or tweet card |
| [render.py](../src/shorts/stages/render.py) | Draws and encodes the video |

**The rest**

| Path | What it holds |
|---|---|
| [src/studio/](../src/studio/) | The server that combines the API, the queue and the web app |
| [web/studio/src/kit/](../web/studio/src/kit/) | Shared web parts: buttons, messages, polling, router |
| [web/studio/src/app/](../web/studio/src/app/) | Page frame, Settings, System |
| [web/studio/src/shorts/](../web/studio/src/shorts/) | Projects, clips, channels, clip editor |
| [scripts/](../scripts/), [deploy/](../deploy/) | Server setup and deployment |
| `.claude/skills/` | Extra YouTube helpers for Claude Code. The studio doesn't use them |

## Tests

```bash
.venv/bin/pytest                                          # everything
.venv/bin/pytest tests/shorts/test_story.py               # one file
.venv/bin/pytest --ignore tests/shorts/test_sources.py    # without the slowest file
cd web && npm run build                                   # checks and builds the web app
```

| To check | Files in `tests/shorts/` |
|---|---|
| Finding moments | `test_select`, `test_story`, `test_mix`, `test_focus`, `test_signals`, `test_video_type`, `test_compile` |
| Download and clip files | `test_download_hd`, `test_sources` |
| Framing | `test_reframe`, `test_framing`, `test_layout`, `test_layout_sizes`, `test_live_pip` |
| Captions | `test_captions`, `test_text`, `test_text_avoid`, `test_source_captions`, `test_cold_open` |
| Web API, jobs, editing | `test_studio_api`, `test_studio_cli_jobs`, `test_joblog`, `test_thumbs`, `test_trim_hook` |

How the AI is chosen is tested in `tests/common/test_llm_routing.py`.

## Something is wrong

Look at the project's console first. It says which step failed and why.

| What you see | Likely reason | What to do |
|---|---|---|
| "No AI could pick the moments" | Quota used up, or the models are busy | Retry later, or add another key to `.env` and restart |
| YouTube asks to confirm you're not a bot | YouTube blocks servers | Renew `data/shorts/cookies.txt`, see [DEPLOY.md](DEPLOY.md) |
| The project stops because the video isn't HD | YouTube offered less than 720p | Try again later or with fresh cookies |
| "Not enough disk" | The disk is nearly full | Delete old projects on the System page |
| A step crashed, "often out of memory" | Not enough memory | Close other programs, then Retry |
| A project is "interrupted" | You stopped it, or the server restarted | Resume |
| A code change does nothing | The server still runs the old code | Restart when the queue is empty, then Re-render or Re-pick |
| A changed setting does nothing | The channel or the project sets it too, or the clips are older | See [where a setting comes from](ARCHITECTURE.md#13-where-a-setting-comes-from), then Re-render |
| No mixes | The format isn't `story`, there were fewer than 4 stories, or the clips were picked before mixes existed | Re-pick |
| Two sets of captions | The clips are older than the caption crop | Re-render |
| Captions in the wrong language | Transcription is English only | See [known limits](ARCHITECTURE.md#15-known-limits) |
