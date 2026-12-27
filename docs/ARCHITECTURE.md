# How YT Studio works

YT Studio turns one long video into several vertical YouTube Shorts. You give it a link, it finds the good moments,
edits them, and you approve and export the results.

This page explains the flow, with diagrams. For lists (commands, API, settings, files) see
[REFERENCE.md](REFERENCE.md). For setup see the [README](../README.md).

To see the diagrams in VS Code, open this file and press `Ctrl+Shift+V` (`Cmd+Shift+V` on a Mac). GitHub shows them too.

**Contents**

1. [The whole flow](#1-the-whole-flow)
2. [The parts of the system](#2-the-parts-of-the-system)
3. [Download](#3-download)
4. [Transcribe](#4-transcribe)
5. [Find moments](#5-find-moments)
6. [Clip video](#6-clip-video)
7. [Reframe to 9:16](#7-reframe-to-916)
8. [Pacing and captions](#8-pacing-and-captions)
9. [Render and export](#9-render-and-export)
10. [Jobs, the queue and stopping](#10-jobs-the-queue-and-stopping)
11. [What each button redoes](#11-what-each-button-redoes)
12. [How the AI is called](#12-how-the-ai-is-called)
13. [Where a setting comes from](#13-where-a-setting-comes-from)
14. [Changing the code](#14-changing-the-code)
15. [Known limits](#15-known-limits)
16. [Compilations](#16-compilations)

## Words used here

| Word | Meaning |
|---|---|
| Project, job | One source video and everything made from it. The code says "job", the web app says "project" |
| Clip | One short |
| Moment | A clip made from one continuous stretch of the video |
| Story | A clip made from many short pieces of one incident: hook, build-up, payoff, reaction |
| Mix | A clip made from 4-6 different incidents of one video, numbered on screen |
| Compilation | A project of its own: one short made from the clips of many videos |
| Channel | The YouTube channel the shorts are for. It decides the format and the style |
| Stage | One of the seven steps of the pipeline |

## 1. The whole flow

For a video, the seven stages always run in this order ([pipeline.py](../src/shorts/pipeline.py)). Each one saves its result to disk
and skips work that is already done, so a stopped job continues where it was.

```mermaid
flowchart TD
    user(["You: paste a link or upload a file,<br/>choose a channel, optional focus note"]) --> job["Project created<br/>job.json, layout.json, focus.json"]
    job --> queue[["Queue: one task at a time"]]

    queue --> s1
    subgraph auto ["Automatic pipeline"]
        s1["1 Download<br/>yt-dlp"] --> s2["2 Transcribe<br/>Whisper, on this machine"]
        s2 --> s3{"3 Find moments<br/>channel format?"}
        s3 -->|moments| m1["AI picks continuous stretches,<br/>then an editor pass compares them"]
        s3 -->|story| st1["AI lists incidents,<br/>then condenses the best ones<br/>into many short pieces"]
        st1 --> mx["4 or more stories:<br/>AI also builds up to 2 mixes"]
        m1 --> s4["4 Clip video<br/>a small video file for each clip"]
        mx --> s4
        s4 --> w["Stories only: a video AI watches the cut and<br/>places action notes, key moment, replay"]
        s4 -->|moments| s5
        w --> s5["5 Reframe to 9:16<br/>camera cuts, faces, facecam, on-screen text"]
        s5 --> s6["6 Pacing and captions<br/>cut pauses, time the words, plan the effects"]
        s6 --> s7["7 Render previews<br/>540 x 960, fast"]
    end

    s7 --> review{"You review<br/>each preview"}
    review -->|edit text, framing or trim| edit["Clip editor"]
    edit -->|only that clip is rendered again| s7
    review -->|reject| no(["Not exported"])
    review -->|approve| ex["Export HD<br/>1080 x 1920, higher quality, exact loudness"]
    ex --> files["exports/title-id/<br/>NN-title.mp4 + NN-title.txt"]
    files --> up(["You upload it to YouTube"])

    classDef you fill:#fde68a,stroke:#b45309,color:#1f2937
    classDef ai fill:#ddd6fe,stroke:#6d28d9,color:#1f2937
    classDef out fill:#bbf7d0,stroke:#15803d,color:#1f2937
    class user,review,edit,no,up you
    class m1,st1,mx,w ai
    class files,ex,s7 out
```

Projects made with **"What to make"** (moment, story, ranking) replace step 3 with scripts
([script.py](../src/shorts/stages/script.py)); the channel format above is for older projects.

```mermaid
flowchart LR
    t["Transcript"] --> l["Free AI lists the best scenes<br/>shortlist.json"] --> w{"Who writes?"}
    w -->|free AI| f["Scripts"]
    w -->|Claude Code| p["Project waits<br/>/make-shorts id"] --> b["Reads the brief,<br/>writes the scripts"]
    f --> v["Same check for both:<br/>real lines, 30-60 s or 2-4 min"]
    b --> v
    v --> s["script.json, selection.json"] --> r["Clip video, reframe,<br/>captions, render"] --> q["Quality check<br/>qa.json"]
```

A script is a list of parts (transcript lines). `build()` turns it into a clip on its own timeline, so the length is
known before anything is rendered. A script with problems is refused with the reason and nothing is saved.

Yellow is you, purple calls an online AI, green is a finished video. Everything else runs on this machine.

Uploading to YouTube is done by hand. The studio does not upload.

[Compilations](#16-compilations) start differently: they use videos you already processed.

What each stage reads and writes, inside `data/shorts/workspace/<id>/`:

| Stage | Reads | Writes | Code |
|---|---|---|---|
| 1 Download | the link or file | `source.*` or `source_audio.*`, `meta.json`, `info.json` | [download.py](../src/shorts/stages/download.py) |
| 2 Transcribe | the download | `audio.wav`, `transcript.json` | [transcribe.py](../src/shorts/stages/transcribe.py) |
| 3 Find moments | `transcript.json`, `info.json`, `audio.wav`, `focus.json` | `signals.json`, `selection.json`, `llm_cache/` | [select.py](../src/shorts/stages/select.py), [story.py](../src/shorts/stages/story.py), [mix.py](../src/shorts/stages/mix.py) |
| 4 Clip video | `selection.json`, the download or YouTube | `sources/<clip>.mkv`, `sources/index.json` | [sources.py](../src/shorts/stages/sources.py) |
| 5 Reframe | `sources/<clip>.mkv` | `reframe/<clip>.json` | [reframe.py](../src/shorts/stages/reframe.py) |
| 6 Captions | transcript, reframe plan, `audio.wav` | `edits/<clip>.json`, `captions/<clip>.ass` | [captions.py](../src/shorts/stages/captions.py), [pacing.py](../src/shorts/stages/pacing.py), [fx.py](../src/shorts/stages/fx.py) |
| 7 Render | everything above | `clips/<clip>-<hash>.mp4` | [render.py](../src/shorts/stages/render.py) |

## 2. The parts of the system

```mermaid
flowchart LR
    subgraph browser ["Your browser"]
        ui["React web app<br/>web/studio"]
    end
    subgraph machine ["The server"]
        subgraph proc ["studio serve (one Python process)"]
            api["FastAPI<br/>/api and the web app's files"]
            store["JobStore<br/>state of every project"]
            runner["SerialRunner<br/>one background thread"]
            pipe["Pipeline stages"]
        end
        whisper["Whisper<br/>separate process, frees its memory after"]
        ff["ffmpeg / ffprobe<br/>separate processes"]
        cli["shorts command line<br/>separate process"]
        disk[("data/shorts<br/>data/channels<br/>configs")]
    end
    yt["YouTube"]
    ai["Gemini, NVIDIA, Groq,<br/>OpenRouter, Ollama"]

    ui <-->|"HTTP, SSH tunnel"| api
    api --> store
    api -->|add a task| runner
    runner --> pipe
    pipe --> whisper
    pipe --> ff
    pipe -->|progress| store
    store <--> disk
    pipe <--> disk
    cli <-->|"same files, per-project lock"| disk
    pipe <-->|"yt-dlp"| yt
    pipe <-->|"transcript text, small clip videos"| ai
```

- **The server is one process.** The web API and the pipeline live in the same Python process. Only Whisper and ffmpeg
  run as separate processes. This matters when you change code: see [section 14](#14-changing-the-code).
- **One task at a time.** The work needs a lot of CPU and memory, so [runner.py](../src/common/runner.py) runs pipelines
  and HD exports one after another. Everything else waits in the queue.
- **There is no database.** Everything is a file: JSON for data, YAML for settings, plus the media. `job.json` holds a
  project's state.
- **The web app asks for updates** every few seconds. Nothing is pushed to it.
- **There is no login.** The server listens on `127.0.0.1` only, and you reach it through an SSH tunnel. Never open its
  port to the internet.
- **What leaves the machine:** requests to YouTube, and to the AI providers the transcript, the video's title and
  channel, your channel's description and your focus note. For stories, a small low-quality video of each cut also goes to
  Gemini.

## 3. Download

```mermaid
flowchart TD
    a["Link or file"] --> b{"Already downloaded?"}
    b -->|yes| z["Reuse it"]
    b -->|no| c{"Link or local file?"}
    c -->|local file| d["Hard-link or copy it into the project"]
    c -->|link| e{"At least 720p offered?"}
    e -->|no| x(["Stop: never makes blurry shorts"])
    e -->|yes| f{"Whole video 6 GB or less,<br/>and it fits on the disk?"}
    f -->|yes| g["full mode:<br/>download the whole video"]
    f -->|no| h{"Do the audio and the clips fit?"}
    h -->|yes| i["clips mode:<br/>download only the audio now,<br/>the clips' video in stage 4"]
    h -->|no| y(["Stop: not enough disk"])
```

These are the defaults, set in the `download:` section of `configs/shorts.yaml`. *Clips* mode is what makes very long
streams possible (up to 36 hours). The source is taken at up to 1440p.

This stage also saves YouTube's extra information in `info.json`: description, chapters and the "Most replayed" graph.

YouTube often blocks servers, so a server needs `data/shorts/cookies.txt`. See [DEPLOY.md](DEPLOY.md).

## 4. Transcribe

1. ffmpeg makes `audio.wav` (mono, 16 kHz).
2. Whisper (`large-v3-turbo`, on the CPU) writes every word with its start and end time. The video's title and channel
   are given as hints so names are spelled right.
3. Words are grouped into sentences of at most 20 words. Every sentence gets an **id**.

Audio longer than 45 minutes is done in 30-minute chunks. Each chunk is saved, so a stopped job doesn't start over.

The sentence ids matter for everything after this. **The AI answers with sentence ids, never with times.** Times always
come from Whisper, so a cut can't land in the middle of a word because the AI guessed wrong.

## 5. Find moments

First, [signals.py](../src/shorts/stages/signals.py) measures the loudness of the whole video. It marks very loud lines,
and loud noise right after a line (a scream, a crash, laughter). The AI sees these marks and the "Most replayed" level next
to each transcript line. It does not see the picture at this point.

The transcript goes to the AI in windows of about 20 minutes that overlap a little. Then the channel's **format** decides:

```mermaid
flowchart TD
    t["Transcript, loudness marks,<br/>Most replayed, focus note"] --> f{"Channel format"}

    subgraph moments ["Moments: one continuous stretch"]
        a1["AI call per window: propose moments with scores"] --> a2["Our checks: length 15-50 s, payoff inside,<br/>no filler at the start, no plugs at the end,<br/>no duplicates"]
        a2 --> a3["Editor pass, one AI call:<br/>compare all, better hooks, titles, hashtags"]
        a3 --> a4["Checks again, plus minimum hook<br/>and stands-alone scores"]
    end

    subgraph story ["Story: many pieces of one incident"]
        b1["AI call per window: list every incident"] --> b2["Rank them, drop near-duplicates"]
        b2 --> b3["AI call per 4 incidents: cut each one<br/>down to 8-16 pieces of 1-4 s"]
        b3 --> b4["Cut the silent footage inside the pieces"]
        b4 --> b5{"Too slow or too short?"}
        b5 -->|"yes, one retry"| b6["Send it back with what is wrong,<br/>keep the better version"]
        b5 -->|no| b7["Drop stories that repeat a better one"]
        b6 --> b7
        b7 --> b8{"4 stories or more?"}
        b8 -->|yes| b9["One AI call: the best bit of each story,<br/>combined into up to 2 mixes"]
    end

    f -->|moments| a1
    f -->|story| b1
    a4 --> out["selection.json<br/>clips ranked by score, at most 25 plus the mixes"]
    b8 -->|no| out
    b9 --> out
```

**When a story counts as too slow.** One piece runs longer than 6 seconds without a cut, or there are fewer than 6 pieces
in a short of 18 seconds or more. The numbers are at the top of [story.py](../src/shorts/stages/story.py).

**How the score works.** The AI scores each clip 0-10 on four things: hook 35%, stands alone 25%, payoff 25%, energy 15%.
Then:

- Moments get a bonus for parts viewers replayed a lot, and a small one for a clean loop.
- For stories, 30% of the score comes from how good the incident itself was.

**A story never invents events.** Its pieces come from one incident and stay in their original order. A mix shows separate
moments, numbered, so it doesn't suggest that one led to the next.

**If every AI fails,** the stage stops with the reason and you can retry. It doesn't quietly fall back to poor picks,
unless you turn on `select.offline_fallback`.

### How a mix differs from other clips

Every other clip is a time range in the source video. A mix has its own timeline that starts at 0. Its `segments` list says
which source ranges play, in order. Stage 4 joins them into one file, and from then on it is treated like any other clip.
The exception is that a mix can't be trimmed.

## 6. Clip video

Every clip gets its own small file, `sources/<clip>.mkv`. All later steps read that file, never the full video.

| Situation | How the file is made |
|---|---|
| The full video is on disk | Cut out without re-encoding, so nothing is lost |
| Only the audio is on disk | Just that part is downloaded from YouTube, plus 3 seconds on each side |
| A mix | Its pieces are joined, reusing the story files when they cover them |

Downloaded parts never start exactly where asked. So the studio finds the clip's sound inside the downloaded file and
measures the real position. That keeps the captions in sync. The offset is stored in `sources/index.json`.

Once every clip has its file, the full YouTube download is deleted to save space. Files you uploaded are never deleted.

**Stories are then watched by a video AI.** Gemini gets a tiny version of the cut (240p, 1 frame per second) and says what
really happens on screen: where the action notes go, which moment is the key one, and whether to replay it. If that fails,
the notes from the transcript are kept.

## 7. Reframe to 9:16

[reframe.py](../src/shorts/stages/reframe.py) goes through each clip once at low resolution and notes:

- **camera cuts**, from how much the picture changes. The joins inside a mix always count as cuts.
- **faces**, about 6 times per second
- **a facecam box**, a rectangle whose edges stay still while the rest moves (gameplay videos only)
- **text in the picture**, once per second

Each shot, from one camera cut to the next, gets one layout. That way the framing never flickers inside a shot.

```mermaid
flowchart TD
    s["One shot"] --> k{"Set by you<br/>in the clip editor?"}
    k -->|yes| man["manual: your window and keyframes"]
    k -->|no| cam{"Facecam box found?"}
    cam -->|yes| sp["split: cam on top, game below,<br/>or the cam in a corner"]
    cam -->|no| nf{"No face in most of the shot?"}
    nf -->|yes| g{"Do other shots of this clip<br/>have a facecam?"}
    g -->|"yes: this is just the game"| fit
    g -->|no| cen["center: crop the middle"]
    nf -->|no| wide{"Faces too far apart for 9:16<br/>in enough of the shot?"}
    wide -->|yes| fit["fit: whole picture<br/>over a blurred copy"]
    wide -->|no| tr["track: follow the face, smoothly,<br/>or stay still if it barely moves"]
```

The automatic result (`reframe/`) and your own changes (`framing/`) are separate files. "Reset" in the editor just removes
your changes.

## 8. Pacing and captions

[captions.py](../src/shorts/stages/captions.py) decides what is kept and what is drawn on top. It does this for each clip:

```mermaid
flowchart TD
    a["Words of this clip"] --> b["Cut the quiet pauses between words"]
    b --> c["Stories and mixes: keep only the pieces"]
    c --> d["Move the words onto the new, shorter timeline"]
    d --> e["Plan the effects: slow zoom, soft cuts,<br/>action notes, replay"]
    r["Reframe plan with the text<br/>found in the picture"] --> f{"The video has its own captions<br/>along the bottom?"}
    f -->|yes| g["Crop that strip away,<br/>at most the bottom 22%"]
    f -->|no| h["Keep the full picture"]
    e --> i["Place our captions: clear of text in the<br/>picture, the facecam and the action notes"]
    g --> i
    h --> i
    i --> j["captions/clip.ass<br/>captions, hook banner, notes"]
    i --> k["edits/clip.json<br/>kept parts, effects, crop"]
```

- **Pauses:** a pause between 0.55 and 3 seconds is shortened to 0.2 seconds, but only if it is quiet. Laughs and
  crashes stay.
- **Captions:** one or two words at a time, and the word being spoken is highlighted.
- **The video's own captions:** they are part of the YouTube picture and can't be switched off, so the strip is cropped.
  Text counts as captions when it sits low, is there often, and keeps changing. A logo that stays the same is left
  alone. The switch is `captions.hide_source`.
- **Effects** come from the channel's style. `viral` turns them on, `clean` leaves them all off.

| Effect (`viral`) | When it happens |
|---|---|
| Slow zoom | In and out through every scene, never a jump |
| Quick push-in | On the key moment and on each action note |
| Soft cut | At every cut to another scene the old picture melts into the new one (0.13 s; 0.07 s where only a pause was removed), and the sound of both overlaps (`stages/smooth.py`) |
| Slow-motion replay | At the end, if the video AI chose one |
| Stronger colours, channel handle | The whole time |

## 9. Render and export

[render.py](../src/shorts/stages/render.py) draws every frame. The preview and the HD export use the same code, so what you
approve is what you get.

```mermaid
flowchart LR
    src["sources/clip.mkv"] --> dec["ffmpeg<br/>decode the kept parts"]
    dec --> lay["Lay out each frame<br/>crop, track, split, fit, blur"]
    lay --> fx["Slow zoom, soft cuts, replay"]
    fx --> enc["ffmpeg<br/>colours, sharpen, burn in captions, encode"]
    src --> aud["Sound: cut pauses, remove rumble,<br/>add effects, set the loudness"]
    aud --> enc
    enc --> out["clip-hash.mp4"]
```

| | Preview | HD export |
|---|---|---|
| Size | 540 x 960 | 1080 x 1920 |
| Quality (CRF, lower is better) | 28 | 18 |
| Frame rate | up to 30 | same as the source |
| Loudness | one pass | measured first, then set exactly |
| Folder | `clips/` | `final/`, then `data/shorts/exports/<title>-<id>/` |

**The file name is the cache.** It contains a short hash of everything that affects the picture: time range, settings,
framing, captions, edits. If anything changes, the name changes and only that clip is rendered again.

Next to each exported `.mp4` there is a `.txt` with the title, description and hashtags, ready to paste into YouTube.

## 10. Jobs, the queue and stopping

```mermaid
stateDiagram-v2
    [*] --> queued: new project
    queued --> running: its turn
    running --> done: all stages finished
    running --> failed: a stage failed
    running --> interrupted: Stop, or the server restarted
    queued --> interrupted: Stop, or the server restarted
    failed --> queued: Retry
    interrupted --> queued: Resume
    done --> queued: Re-pick, Re-render, or an edit
```

- **Stop** takes effect at the stage's next progress update, so it can take a moment.
- **A restart stops the running job and empties the queue.** Those projects show as interrupted. They don't start again by
  themselves: press Resume. Finished stages are kept.
- **HD exports** have their own state inside the project and use the same queue. An export cut off by a restart has to be
  started again.
- **A lock file** (`.lock`) stops the command line and the web app from working on one project at the same time.
- **Every project has a log,** `log.jsonl`, shown in the project's console. The same lines are in
  `journalctl -u studio`.

This is what happens between pressing the button and seeing a clip:

```mermaid
sequenceDiagram
    actor You
    participant Web as Web app
    participant API as Server API
    participant Q as Queue thread
    participant Disk
    You->>Web: New project
    Web->>API: POST /api/shorts/jobs
    API->>Disk: job.json, layout.json, focus.json
    API->>Q: add a pipeline task
    API-->>Web: project, status queued
    loop each of the 7 stages
        Q->>Disk: result already there? reuse it
        Q->>Disk: write the result, progress, log
    end
    loop every few seconds
        Web->>API: how far is it?
        API-->>Web: stage, percent, time left
    end
    Web->>API: GET clips
    API-->>Web: clips with their preview links
    You->>Web: Approve, Export HD
    Web->>API: POST /export
    API->>Q: add an export task
```

## 11. What each button redoes

| You do | Moments | Clip video | Reframe | Captions | Render | Note |
|---|---|---|---|---|---|---|
| **Re-pick moments** | yes | new clips | new clips | yes | what changed | Replaces the clips and your edits to them. The transcript is reused |
| **Re-render** | – | if missing | if settings changed | yes | what changed | Same clips, current settings |
| Change the focus note | yes | new clips | new clips | yes | what changed | The same as Re-pick |
| Change the layout | – | – | only to or from "track" | yes | what changed | |
| Edit the hook text | – | – | – | that clip | that clip | |
| Edit the title, description, hashtags | – | – | – | if the hook shows the title | if the hook shows the title | |
| Save in the clip editor | – | – | – | that clip | that clip | |
| Trim a clip | – | if it needs more | that clip | yes | that clip | Not for mixes |
| Approve, reject | – | – | – | – | – | Only saved in `reviews.json` |

**Which one do I need?** For different or new kinds of clips (faster stories, mixes): **Re-pick**. To make the same clips
look different (captions, crop, effects, layout): **Re-render**.

**Re-pick can give the same clips.** AI answers are saved in `llm_cache/`. If the question and the model haven't changed,
the saved answer is used. A new focus note, another model or changed prompts give new answers.

## 12. How the AI is called

Every AI call goes through one function, `generate_json` in [llm.py](../src/common/llm.py). How to talk to each provider
is in [llm_providers.py](../src/common/llm_providers.py).

```mermaid
flowchart TD
    a["A stage asks: task name, prompt,<br/>shape of the answer"] --> b{"Is the task listed<br/>in llm.yaml?"}
    b -->|yes| c["That provider"]
    b -->|"no, and it sends video"| d["media: Gemini"]
    b -->|"no, text only"| e["default: Gemini"]
    c --> f{"Saved answer from this model?"}
    d --> f
    e --> f
    f -->|yes| ok["Use it, no call"]
    f -->|no| g["Ask the next model in line"]
    g --> h{"Result"}
    h -->|"valid JSON"| save["Save it in llm_cache"] --> ok2["Answer"]
    h -->|"busy or a network error"| w["Wait and try again"] --> g
    h -->|"quota used up, model retired,<br/>key refused, or still busy"| n{"Anything left to try?"}
    n -->|"next key, next model,<br/>next provider"| g
    n -->|no| bad(["The stage fails<br/>with the reason"])
```

A model that ran out of quota is skipped for an hour, an overloaded one for 10 minutes. This is remembered only until the
server restarts.

| Task | Used for | Where it goes now |
|---|---|---|
| `shorts.select` | Moments: propose clips | NVIDIA |
| `shorts.refine` | Moments: editor pass | NVIDIA |
| `shorts.script` | Moment, story and ranking scripts (when the free AI writes) | Groq |
| `shorts.story` | Stories: incidents, condensing, mixes | Gemini (`default`) |
| `shorts.watch` | Stories: watch the cut | Gemini (`media`), the only one that takes video |
| `shorts.compile` | Compilations: shortlist, then cut | Gemini (`default`) |

Calls per video, roughly: moments need one per 20 minutes of video plus one. Stories need one per 20 minutes, one or two
per 4 incidents, one for the mixes, and one for each story that is watched. A compilation needs two.

## 13. Where a setting comes from

Later layers win:

```mermaid
flowchart LR
    a["1 Built-in defaults<br/>src/shorts/config.py"] --> b["2 configs/shorts.yaml"]
    b --> c["3 configs/shorts.local.yaml<br/>the Settings page"]
    c --> d["4 The channel<br/>data/channels/id.yaml"]
    d --> e["5 The project<br/>layout.json"]
```

So if a change on the Settings page does nothing for a project, its channel probably sets the same thing. For example, Best
Edits sets its own loudness.

- A key that isn't in `config.py` is rejected, so a typo in the YAML is reported instead of ignored.
- Settings are read again for every job. No restart is needed.
- AI routing is separate: `configs/llm.yaml`, then `configs/llm.local.yaml` (the model picker).

## 14. Changing the code

**After changing Python code, restart the server.** The pipeline runs inside the server process, so it keeps using the code
it started with, for new jobs too.

| You changed | What to do |
|---|---|
| Python code in `src/` | `sudo systemctl restart studio` when the queue is empty |
| `.env` (keys) | Restart |
| `configs/*.yaml`, channels, Settings | Nothing. Used by the next job |
| The web app in `web/` | `cd web && npm run build`, then reload the page |

Results that already exist don't change by themselves. After the restart, use Re-render or Re-pick on the projects you want
updated.

**Where to make a change**

| To change | Look at |
|---|---|
| What the AI looks for | The prompts at the top of [select.py](../src/shorts/stages/select.py), [story.py](../src/shorts/stages/story.py), [mix.py](../src/shorts/stages/mix.py) |
| How compilations are made | [compile.py](../src/shorts/stages/compile.py) |
| How fast stories cut | The constants at the top of [story.py](../src/shorts/stages/story.py) |
| Effects and their timing | `StyleCfg` in [config.py](../src/shorts/config.py), then [fx.py](../src/shorts/stages/fx.py) |
| How captions look | `captions:` in [shorts.yaml](../configs/shorts.yaml), then [captions.py](../src/shorts/stages/captions.py) |
| Framing | [reframe.py](../src/shorts/stages/reframe.py) decides, [render.py](../src/shorts/stages/render.py) draws |
| Add a setting | `config.py`. To show it on the Settings page, also [settings.py](../src/shorts/settings.py) |
| Add an AI provider | [llm.yaml](../configs/llm.yaml). A new kind of API needs a class in `llm_providers.py` |
| Add a channel | The Channels page, no code |
| Add a stage | A module in `stages/` and a line in `STAGES` and `run()` in [pipeline.py](../src/shorts/pipeline.py) |

**Rules that keep it working**

- Every stage can run twice. It checks what is on disk and does only what is missing.
- The AI returns sentence ids, never times. Check everything it returns before using it.
- Only `sources.resolve()` decides which video file a clip is read from.
- If something new changes the picture, it must be part of the preview's hash (`clip_file` in `render.py`). Otherwise old
  previews are kept.
- Don't load big files or models inside the server process. Use a separate process, as Whisper does.

## 15. Known limits

- **Transcription is English only.** The Channels page offers Hindi and automatic detection, but `transcribe.py` always
  tells Whisper the speech is English. The channel's language isn't used yet, so Hindi channels won't work properly.
- **The model picker only affects the "moments" format.** Story channels use the `default` route in `llm.yaml`.
- **Moments are chosen from words and loudness, not from the picture.** Something funny that nobody reacts to is missed.
- **Cropping the video's own captions** makes the picture a little tighter, and viewers lose translations of foreign speech.
- **A mix can't be trimmed.**
- **Nothing is learned from results.** Approvals and YouTube views don't improve the next picks yet. The plan is in
  [AI_MEMORY_PLAN.md](AI_MEMORY_PLAN.md).
- **The free AI tiers have daily limits.** When they run out, picking stops until the next day or until another key is
  added.

## 16. Compilations

A compilation is one short on a theme you type, such as "top 5 times Speed got humbled". It is built from clips the studio
already found in **all** your videos. A mix, in contrast, stays inside one video and is made automatically.

```mermaid
flowchart TD
    a(["You: theme, channel,<br/>format, how many moments"]) --> b["The archive: clips of every project<br/>without rejected clips, mixes<br/>and other compilations"]
    b --> c["1 Pick moments<br/>AI shortlists up to 10 that fit the theme"]
    c --> d["AI keeps one tight stretch of each<br/>and puts them in order"]
    d --> e{"At least 2 usable moments,<br/>long enough together?"}
    e -->|no| x(["Stop, with the reason"])
    e -->|yes| f["2 Join moments<br/>cut from each project's clip files,<br/>same size, frame rate and loudness"]
    f --> g["source.mp4 with its own<br/>transcript and one clip"]
    g --> h["3-6 Clip video, reframe, captions, render<br/>the same code as for a video"]
    h --> i{"You review"}
    i -->|Pick again| c
    i -->|approve| j["Export HD"]
```

- **Formats:** a *countdown* is numbered on screen and ends on the best moment. A *montage* has no numbers.
- **Approved clips** and clips from the same channel come first.
- The request and the chosen moments are saved in `compilation.json`.
- If a project's clip file is gone, that part is downloaded again. If the whole project was deleted, its moments can't be used.
- Deciding and joining is in [compile.py](../src/shorts/stages/compile.py), the stage order is `COMPILATION_STAGES` in
  [pipeline.py](../src/shorts/pipeline.py).
