# Viral edits plan

Measured on 6 December 2026: 75 Shorts downloaded from 6 channels and measured one by one (length, number of
cuts, when the first cut lands, words per second, loudness), plus frame strips (one frame every 2 s) to see the
editing style. Channel numbers come from each channel's full Shorts list.

## The channels

| Channel | Subs | Shorts | Median views | Uploads per day | What it makes |
|---|---|---|---|---|---|
| deagzzzshorts | 7.05M | 1,003 | 4,600,000 | ~1.7 | iShowSpeed stories, condensed or stitched from several events |
| Live Speedy | n/a | 2,088 | 127,000 | many | iShowSpeed moments |
| Speedy Boykins | 2.83M | 222 | 347,000 | lower | iShowSpeed moments, short and punchy |
| infis_editz | 93K | 125 | 59,000 | ~1.2 (since Aug 2026) | MrBeast-universe stories, sad/wholesome arcs |
| CzzSpeedWorld | 9.5K | 162 | 6,400 | ~1.8 (since Sep 2026) | iShowSpeed meme edits with music |
| **BestEditsPage (yours)** | 9 | 27 | **5** | ~0.15 | GTA 6 stream clips, MrBeast clips, anime edits |

## What was measured (median per channel)

| Channel | Length | Seconds per shot | First cut at | Shorts with 0–1 cuts | Loudness |
|---|---|---|---|---|---|
| deagzzzshorts | 52 s | 1.9 | 2.7 s | 0% | −9.5 LUFS |
| infis_editz | 31 s | 1.6 | 2.0 s | 0% | −11.2 |
| Speedy Boykins | 30 s | 2.2 | 2.9 s | 22% | −14.7 |
| CzzSpeedWorld | 23 s | 4.0 | 3.7 s | 14% | −9.8 |
| **Yours** | 32 s | **7.8** | 4.2 s | **46%** | −14.1 |

Almost half of your Shorts are one unbroken shot: the studio cuts out pauses, but it never cuts between shots.

## What the frames show

**deagzzzshorts** (e.g. "iShowSpeed Finally Fought Back", 353M views; "We made the right person famous", 231M):

- **A story, not a clip.** The WWE one is built from several different events (Royal Rumble, WrestleMania 2025)
  into one arc: Speed gets hurt, comes back, wins ("he's unstoppable now"). The Waffle House one squeezes a long
  visit into 59 s with 39 cuts: arrives, food, "chat this was $12.50", *tips $1,000*, staff photo, "*kindest
  streamer*". Each has a setup, a turn and a payoff.
- **Action captions** in asterisks that say what is happening on screen: `*instant replay*`, `*spins around*`,
  `*tips $1,000*`, `*mocking*`. Speech captions are mixed in, coloured by meaning (red danger, green win, glow).
- **Effects at the beats:** slow-motion "instant replay", black-and-white flash, green or magenta colour flash,
  zoom with motion blur, heavy contrast grade. Small watermark. Always full-screen 9:16, never a blurred band.

**infis_editz** ("Mateo Deserved So Much Better 💔", 4.8M): a split-screen reaction. MrBeast's face on top
(smiling, then crying), the story below, action captions (`*ignored*`, `*not responding*`, `*rest in peace*`),
ends on 💔. The emotion arc is the product. "Hottest Chip Ever" (32M): 23 cuts in 31 s, coloured word captions,
red flash frames.

**Yours** ("Speed Throws NPC Off Bridge", 137 views): a clean cam-over-gameplay layout and good word captions, but
38 s with no cut at all, and a white box hook that reads like a label. "Day 90 Final Weight Loss Reveal": the
weigh-in payoff happens, then the clip carries on into an unrelated helicopter scene, so it has no ending.

**CzzSpeedWorld** is the control group: 162 Shorts, about 1.8 a day, music, cuts every 4 s, and only 6,400 median
views. Effects and posting often are not enough without a story.

## Honest diagnosis, in order of weight

1. **The format, not the polish.** Top channels make condensed stories or themed compilations. The studio makes
   "one continuous stretch with the pauses removed". That's the biggest gap, and better captions won't close it.
2. **No niche.** Your 27 Shorts are GTA 6, MrBeast and anime. Each big channel is one person or one universe, so
   YouTube knows exactly who to show it to. Yours gets tested on random viewers and stops at a few views.
3. **Volume.** The channels that grew post 1–2 a day for months. 27 Shorts over 6 months is not enough samples
   for the algorithm, or for you to learn what works.
4. **Saturated sources.** Speed's GTA 6 stream and MrBeast's new uploads are clipped by thousands of channels the
   same day. Being early or having a different angle (a story across events) matters more than the clip.
5. **Titles describe instead of promise.** Theirs: "The ENDING is crazy 💀🔥", "Mateo Deserved So Much Better 💔",
   "iShowSpeed Cares About His Fans 💖". Yours: "Lucia going to gym in GTA 6". An emotion or a payoff promise wins.
6. **Hits are a lottery on top of the work.** Even deagzzz's own recent uploads range from 243K to 14M. A realistic
   target is infis-level (tens of thousands median) after 2–3 months of daily posting, not 100M hits.
7. **Rights.** These channels use footage they don't own. They get Content ID claims, and YouTube can refuse
   monetization as "reused content". Revenue from this niche is unreliable. Licensed sources (Whop / Content
   Rewards campaigns, creators who allow clipping) are the safe money route.

## What full automation can and can't do

It can find moments, condense them into a story, cut every 1.5–2 s, add action captions, effects, music and a title.
It can't fully replace taste: which story to tell, which song is trending this week (trending songs are usually added
in the YouTube app, and uploading copyrighted music gets claimed), and whether the joke lands. Aim for a studio that
makes 80% of the short and a 5–10 minute human pass per short, not a button that uploads by itself.

## The pipeline to build

### 1. Story engine (largest impact)

- **Visual track** (future_improvements #9): what happens on screen at each moment, so action captions and story
  beats have something to work from.
- **Condensed story mode** (#8): one incident of 3–20 minutes condensed into 30–55 s, built from 15–40 pieces in
  order: hook (payoff or premise in the first 1–2 s), stakes, 2–3 key moments, payoff, reaction. Cuts land on
  sentence ends or camera cuts. The editor pass rejects shorts without a clear ending.
- **Compilation mode** (your archive and ranking idea, used here): an index of every moment from every processed
  video, tagged with person, emotion (wholesome, funny, hype, sad, conflict) and event. You type a theme ("Speed vs
  pro athletes", "most wholesome fan moments", "top 5 times Speed got humbled") and the AI builds the sequence.
  This also gives an angle the same-day clippers don't have.

### 2. Edit style pack

- Action captions in asterisks from the visual track, speech captions coloured by meaning, glow, 1–3 words.
- Beat effects: punch-in zoom on reactions, slow-motion replay of the key moment, colour or black-and-white flash,
  whip/zoom transition with motion blur, a stronger contrast grade.
- Layouts: full-screen 9:16 by default (no blurred band), split-screen reaction (face on top, event below).
- Sound: royalty-free music bed by emotion, ducked under speech (added in YouTube when uploading; no generated sound effects)
  on cuts and beats; loudness around −10 LUFS like the top channels.
- Pace target, checked automatically on every export: a shot at most every 2.5 s, first change before 2 s,
  no shot longer than 5 s unless it's the payoff.

### 3. Packaging

Titles written as an emotion or payoff promise plus 1–2 emojis, one pattern per channel. 3–5 hashtags, the person's
name first. The editor pass scores the title against the reference titles above.

### 4. Feedback loop

- Keep the 75 reference Shorts and their measurements as a benchmark: the studio's exports are measured the same way
  and shown next to the references in Studio.
- Pull your own Shorts' views and "viewed vs swiped away" from the YouTube Analytics API (future_improvements #7),
  and feed the winners back into the picker as examples.

### 5. Money: Whop campaigns

The campaign box from the earlier plan: paste the rules, download the materials, generate shorts that follow them,
pass/fail check before export. Same engine, licensed footage, paid per view.

## Channel plan (no code)

1. Pick one niche. iShowSpeed has the biggest audience of edit channels; the MrBeast universe (infis) is also proven.
   Stop mixing GTA clips and anime edits on the same channel.
2. Post 2 a day for 30 days. Judge after 60 Shorts, not after 5.
3. Use stories across events rather than racing everyone to clip today's stream.

## Build order

| Step | What | Effort |
|---|---|---|
| 0 | Pilot: 5 condensed-story Shorts from one Speed video, made with the new style by a script, posted and compared | Small |
| 1 | Visual track + condensed story mode | Medium–large |
| 2 | Edit style pack (action captions, beat effects, full-screen default, no added sound) + pace check | Medium |
| 3 | Titles and packaging in the editor pass | Small |
| 4 | Moment archive + compilation mode (themes, rankings) | Medium |
| 5 | Analytics feedback loop | Medium |
| 6 | Whop campaign box | Medium |

The pilot comes first so we learn from real views before building everything.

## Status (6 December 2026)

Built: channel profiles (`configs/channels/`), story mode (incidents → condensed stories → a video model watches
each cut), the viral style (action notes, zoom cuts, punch-ins, flashes, instant replay, grade,
watermark) and a channel picker / filter in Studio. Measured on the first pilot renders (5 MrBeast stories):
1.7–2.1 s per shot and about −11 LUFS, the same as deagzzzshorts and infis_editz (yours were 7.8 s).
Next: post the pilot, read the numbers after 48 hours, then moment archive + compilations and the analytics loop.

Update (13 December 2026): compilation mode is built (step 4, first part). The archive is every project's picks,
so no extra indexing pass is needed; you type a theme and get one countdown or montage Short. Still to do from
step 4: tags per moment (person, emotion, event) for themes the picks don't cover.
