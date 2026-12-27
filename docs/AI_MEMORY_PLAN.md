# AI memory plan

Written 6 December 2026. The idea: today every Gemini / NVIDIA call starts from nothing. Nothing we approve,
reject, edit or upload ever flows back into the pipeline. The studio should learn from its own results and from the
channels' YouTube numbers, so the AI gets more personal to each channel over time.

## Why not train our own model (yet)

| Problem | Detail |
|---|---|
| The machine is too small | 2 vCPUs, 7.6 GB RAM, no GPU. Fine-tuning even a 0.5–1B model on CPU takes days and fills the RAM. A local 1–3B model would be slow and would compete with Whisper / ffmpeg in the single worker queue. |
| Not enough data | About 50 approve/reject decisions in `reviews.json` across 5 projects. 27 uploaded Shorts with a median of 5 views: YouTube hasn't really shown them to anyone, so the views are noise, not a signal. Fine-tuning needs thousands of good examples. |
| Small model editing prompts for a big one | Selection already runs on Nemotron 120B. A 1B model rewriting its prompts would mostly make them worse. |
| It isn't the bottleneck | [VIRAL_PLAN.md](VIRAL_PLAN.md) found the main gaps are format (one continuous stretch instead of a story) and niche. A smarter clip picker doesn't fix either. |

Fix the missing memory with **context** (examples and lessons in the prompt) and **data** (outcome records), not
model weights.

## The plan, in order

### 1. Record every outcome (do first: everything else depends on it)

One record per clip, kept per channel:

- **AI side:** what was picked, the scores and reasons, the model, the prompt version.
- **Review:** approved or rejected, plus an optional one-word reason ("no ending", "boring hook").
- **Edits:** title changes, hook text changes, trims, reframing. Each edit shows what the AI got wrong.
- **Upload:** the YouTube video id once the Short is uploaded.
- **Performance (YouTube Analytics API, free):** views, average % viewed, share of viewers who swiped away,
  subscribers gained, pulled at 48 h, 7 days and 28 days after upload.

Retention and swipe-away rate are the real measure of success. The studio doesn't pull them yet.

### 2. Channel memory in the prompts

Put the learning into the prompt instead of the weights. Each prompt for `shorts.select`, `shorts.refine` and
`shorts.story` gets:

- **Good examples:** 3–5 of the channel's best-performing or approved clips (the transcript excerpt plus why it worked).
- **Bad examples:** 2–3 rejected clips with the reason.
- **A lessons list:** a short list of rules per channel, stored next to `data/channels/<id>.yaml`. Examples:
  "the payoff must land before the cut", "skip promo tails", "Speed reactions beat gameplay".

Big models learn well from examples in the prompt. This works today, costs nothing extra, can be read and edited
in the Channels page, and improves after every upload.

### 3. Let the big model write the memory

Once a week, a job sends the channel's outcome records to Gemini and asks it to rewrite that channel's lessons
list. Studio shows the change as a diff, and it is accepted or rejected by hand. Every change can be read and undone.

### 4. Our own small model: a clip ranker

Use a tiny classic model (logistic regression or LightGBM) instead of a language model. Its inputs are numbers the
pipeline already has or can compute:

- LLM score and hook score
- "Most replayed" heat
- length, number of cuts, when the first cut lands
- words per second, loudness, hook length

What it predicts changes as data grows:

- **Stage 1:** will this clip be approved?
- **Stage 2:** once uploads get real views, how well will it retain viewers?

It re-ranks the LLM's candidates. It trains in under a second on CPU, works with a few hundred rows, and is
specific to each channel. Start once there are about 200 labeled clips.

### 5. Learn from the winning channels

Our own 27 Shorts are a weak dataset. Reference channels (deagzzzshorts: median 4.6M views over 1,000+ Shorts)
have thousands of videos that worked. Break their outlier videos down: story structure, hook, action captions,
cut rhythm. Use the best ones as examples in step 2 until our own numbers are big enough to learn from. The
VIRAL_PLAN work already measured 75 of them.

### 6. A/B test prompts

Prompts are already versioned through `llm_cache`. Run two prompt variants per channel and compare the approval
rate, and later the retention. Prompt changes become evidence instead of guesses.

### 7. Fine-tune later, on rented hardware

After 1,000+ labeled clips with real view data:

- **Option A:** LoRA fine-tune a 3–8B model (e.g. Qwen) on a rented cloud GPU. Probably a few dollars for about an hour.
- **Option B:** Gemini's own model tuning.

The tuned model can be served through the `ollama` provider already set up in [configs/llm.yaml](../configs/llm.yaml),
but on a bigger machine: it would be too slow on this one.

## Roadmap

| When | What |
|---|---|
| Now | Step 1 (outcome records + YouTube Analytics pull) and step 2 (channel memory in prompts) |
| In parallel | Format and niche changes from [VIRAL_PLAN.md](VIRAL_PLAN.md): these are what hold views at 5 |
| After the first weeks of data | Step 3 (weekly lessons rewrite) and step 6 (prompt A/B tests) |
| About 200 labeled clips | Step 4 (clip ranker) |
| 1,000+ clips with real views | Step 7 (fine-tune on rented GPU), only if the steps above have stopped improving results |

## Open questions

- YouTube Analytics needs OAuth for each channel's Google account. Where to store the tokens on the AWS instance?
- Keep one memory per channel or share it across channels in the same niche?
- How many examples fit in each prompt before the NVIDIA calls get close to the 180 s time limit?
