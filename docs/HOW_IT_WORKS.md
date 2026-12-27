# How it works and what you do

The short version: **the Studio does the same steps for every video. You only choose who writes the script: the free
AI or Claude Code.**

## Where everything runs

```mermaid
flowchart LR
    subgraph laptop ["Your laptop: only shows the windows"]
        browser["Browser<br/>localhost:8000"]
        window["Claude window<br/>(VS Code or the Claude app)"]
    end
    subgraph aws ["AWS server: all the work happens here"]
        studio["YT Studio<br/>always on, starts by itself"]
        claude["Claude Code<br/>only when you open it"]
        claude -->|"scripts and<br/>code changes"| studio
    end
    browser -->|"port 8000<br/>through SSH"| studio
    window -->|SSH| claude

    classDef claudeBox fill:#ddd6fe,stroke:#6d28d9,color:#1f2937
    classDef studioBox fill:#ccfbf1,stroke:#0f766e,color:#1f2937
    class window,claude claudeBox
    class browser,studio studioBox
```

The Studio and Claude Code are two separate programs on the same server. The Studio cannot start Claude: when it needs
Claude's scripts it waits until you start them.

## What happens to a video

```mermaid
flowchart TD
    you(["You paste a link and<br/>choose who writes the script"]) --> dl["Download and transcript"]
    dl -->|Free AI| f1["Free AI picks the scenes"]
    f1 --> f2["Free AI writes the scripts"]
    dl -->|Claude Code| c1["Free AI lists the best scenes"]
    c1 --> wait["Project shows<br/>Waiting for Claude"]
    wait --> cmd(["You run /make-shorts<br/>in Claude Code"])
    cmd --> c2["Claude writes the scripts"]
    f2 --> render["Studio crops, adds captions,<br/>renders and checks quality"]
    c2 --> render
    render --> review(["You watch, approve<br/>and export in HD"])
    review --> upload(["You upload to YouTube<br/>and add music there"])

    classDef youBox fill:#fde68a,stroke:#b45309,color:#1f2937
    classDef claudeBox fill:#ddd6fe,stroke:#6d28d9,color:#1f2937
    classDef studioBox fill:#ccfbf1,stroke:#0f766e,color:#1f2937
    class you,cmd,review,upload youBox
    class c2 claudeBox
    class dl,f1,f2,c1,wait,render studioBox
```

Yellow = you. Green = the Studio and the free AI. Purple = Claude, the only part that uses your Claude tokens.

### Who picks the scenes?

| Video | With Free AI | With Claude Code |
|---|---|---|
| Shorter transcript (up to about 12,000 words) | Free AI | **Claude**: it reads the whole transcript, the free AI's list is only a hint |
| Longer transcript (a 3 hour podcast) | Free AI | Free AI makes a list of up to 18 scenes, **Claude** chooses from it |

## Do I need Claude open?

| What you want | Claude open? |
|---|---|
| Open the Studio, watch, edit or export shorts | No |
| Make shorts with free AI scripts | No |
| Make shorts with Claude scripts | **Yes** |
| Change the app or fix a bug | **Yes** |

## What you do

**Every time**

1. Start the AWS server if it is off. The Studio starts by itself.
2. Connect with VS Code and forward port 8000 (or run `scripts/tunnel.sh 8000` on your laptop).
3. Open <http://localhost:8000>.

**Make shorts with the free AI** (everyday videos)

1. Paste the link. Choose the kind of video, what to make, and **Free AI**.
2. Wait. You can close the laptop: the server keeps working.

**Make shorts with Claude** (videos that matter)

1. Paste the link and choose **Claude Code**.
2. Wait until the project shows **Waiting for Claude**.
3. Open a **new** Claude Code chat on the server, in the `yt_studio` folder, and type:

   ```text
   /make-shorts
   ```

   It does every project that is waiting. For one project use `/make-shorts <project id>`.
4. Keep Claude open until it says it is done. Its notes show on the project page.

Without the browser: `/make-shorts <YouTube link>` does all of it from the start.

**Before you upload**

1. Watch each short with sound. Press **Approve** on the good ones, then **Export approved**.
2. Upload, and add music in YouTube. The Studio adds no music and no sound effects.
3. Keep a short under 1 minute if its music or footage could get a copyright claim: YouTube blocks longer Shorts
   that have an active claim.

## Where Claude tokens go

| Uses Claude tokens | Uses none |
|---|---|
| Reading the transcript or the scene list | Download and transcript |
| Writing the scripts | Listing the scenes (free AI) |
| Looking at pictures of the result | Cropping, captions, rendering, quality check |
| Building and fixing the app in a chat | Editing and exporting in the Studio |

To save tokens, start a new chat for each video and use the free AI for videos that matter less.

## Changing the app

Tell Claude Code what you want. It edits the code on the server; there is no separate test copy.

| Changed | To make it live |
|---|---|
| Python code (`src/`) | `sudo systemctl restart studio` |
| Screens (`web/studio/src/`) | `cd web && npm run build`, then refresh the browser |

Restart only when nothing is running. An interrupted project shows "Paused": press **Continue**.

## If something is wrong

| You see | Do this |
|---|---|
| The page does not open | Check that the server is on and port 8000 is forwarded, then `systemctl status studio` |
| "Waiting for Claude" does not move | Run `/make-shorts` in Claude Code, or press **Use free AI instead** on its page |
| Finding scenes is slow | The free AI is busy. It retries by itself, so give it time |
| The original video's captions show | Press **Make again**. Captions that are part of the picture can only be cropped out |

More detail: [ARCHITECTURE.md](ARCHITECTURE.md) (every step), [REFERENCE.md](REFERENCE.md) (commands and settings),
[DEPLOY.md](DEPLOY.md) (AWS).
