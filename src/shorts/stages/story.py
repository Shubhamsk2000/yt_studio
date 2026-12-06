"""Story shorts (select.mode "story"): each short is one whole incident condensed into 22-55 s.

The big edit channels don't post "a stretch of a video": they tell one complete mini story (setup, build-up,
payoff, reaction) cut from minutes of footage, often 20-40 cuts in under a minute. Three passes:

  1. incidents  every self-contained incident in the transcript (text model, one call per ~20 min window)
  2. condense   the best incidents, each cut down to its pieces in order: sentence ranges labelled hook / build /
                payoff / reaction, plus the title, on-screen hook and action notes (text model, a few per call)
  3. watch      (optional, after the clip videos exist) a video model watches the condensed cut and places the
                action notes on what really happens on screen, picks the key moment and the replay (watch())

Pieces are whole sentences in their original order, from one incident: nothing is stitched to suggest
something that didn't happen. Pacing (pauses cut) still runs inside the pieces.
"""
from __future__ import annotations

import hashlib
import subprocess
import tempfile
from pathlib import Path

from ..config import Config, SelectCfg
from ..models import Action, Clip, ClipScores, Selection, Sentence, Transcript, VideoInfo, VideoMeta
from common.progress import Reporter
from . import select as sel_mod

BEATS = ("hook", "build", "payoff", "reaction")
PIECE_LEAD_S = 0.08      # air before a piece's first word
PIECE_TAIL_S = 0.15      # ...and after its last
REACTION_TAIL_S = 1.2    # the last piece keeps this much after the last word (the reaction lands)
MERGE_GAP_S = 0.35       # pieces closer than this are joined (no cut that small)
STORIES_PER_CALL = 4

SYSTEM = """You are the head editor of a viral YouTube Shorts edit channel with millions of subscribers. \
You turn long videos into complete mini stories under a minute: a hook in the first second, a fast build-up, \
a clear payoff and the reaction. You know that a short with no ending or no context fails, and that the \
funniest moments are fails, savage replies, chaos, pranks and genuine surprise."""

INCIDENT_PROMPT = """Video: "{title}"{by}
{about}{channel}This is part {part} of {parts} of the transcript ({span}). Each line is: [id] (mm:ss) text{notes}

{lines}
{focus}
List EVERY self-contained incident in this part that could be told as a complete mini story: something
happens, it builds up, and it pays off (a fail, a prank, a savage reply, chaos, a challenge won or lost, a
wholesome surprise, someone losing it). An incident can be 20 seconds or up to {max_min:.0f} minutes long.
Skip rules being explained, sponsors, intros and outros. Include weaker ones too, the scores rank them.

For each incident:
- start_id: the line where the incident starts (its setup), end_id: the line after its reaction is over
- title: what happens, in a few words
- summary: one sentence a stranger would understand
- funny_score 0-10: how funny / entertaining it is for {audience} (5 = mildly, 8 = very, 10 = the best
  moment of the video)
- story_score 0-10: how clear the setup and the payoff are without the rest of the video
"""

INCIDENT_SCHEMA = {
    "type": "OBJECT",
    "properties": {"incidents": {"type": "ARRAY", "items": {
        "type": "OBJECT",
        "properties": {
            "start_id": {"type": "INTEGER"}, "end_id": {"type": "INTEGER"}, "title": {"type": "STRING"},
            "summary": {"type": "STRING"}, "funny_score": {"type": "INTEGER"}, "story_score": {"type": "INTEGER"},
        },
        "required": ["start_id", "end_id", "title", "summary", "funny_score", "story_score"],
    }}},
    "required": ["incidents"],
}

STORY_PROMPT = """Video: "{title}"{by}
{about}{channel}Below are {n} incidents from this video. Each line is: [id] (mm:ss, seconds long) text

{blocks}

Condense EACH incident into one complete short of {min_s:.0f}-{max_s:.0f} seconds (sum of the seconds of the
lines you keep). Pick the lines to keep as pieces, in their original order:
- hook: the 1-2 lines that make a stranger stop scrolling: the premise, the stakes, or the craziest line.
  The first piece must make sense on its own (no "he/that/this" pointing at earlier context).
- build: only the lines that move the story forward. Drop logistics, repeats, walking around, filler.
- payoff: the line(s) where it lands: the result, the punchline, the twist.
- reaction: the reaction right after the payoff (laughing, screaming, "no way"). End there, never on a plug.
Pieces are line ranges [first_id, last_id] from that incident only, in order, not overlapping. Use 3-9 pieces.

Also write for each short:
- title: {title_style}
  Examples of titles this channel uses: {title_examples}
- hook_text: on-screen text for the first 2 seconds, max 6 words, or "" if the first line already says it
- actions: 0-5 on-screen notes of what HAPPENS (not what is said), each 1-4 words in asterisks, like
  "*TIPS $1,000*", "*FALLS IN*", "*WALKS AWAY*", "*HE WASN'T READY*". after_id = the line they show after.
  Only things you are sure happen from the words; a video model checks them later.
- key_id: the line where the key moment (the payoff) lands
- emotion: one of funny, chaos, savage, wholesome, hype, shock, sad
- scores 0-10: hook (first 2 s), standalone (understandable cold), payoff (does it land), energy
- description: one sentence for the upload, no hashtags
- skip: true if this incident can't make a good short (no payoff, needs too much context)
"""

STORY_SCHEMA = {
    "type": "OBJECT",
    "properties": {"stories": {"type": "ARRAY", "items": {
        "type": "OBJECT",
        "properties": {
            "incident": {"type": "STRING"},
            "skip": {"type": "BOOLEAN"},
            "pieces": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "first_id": {"type": "INTEGER"}, "last_id": {"type": "INTEGER"}, "beat": {"type": "STRING"}},
                "required": ["first_id", "last_id", "beat"]}},
            "title": {"type": "STRING"},
            "hook_text": {"type": "STRING"},
            "actions": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "after_id": {"type": "INTEGER"}, "text": {"type": "STRING"}}, "required": ["after_id", "text"]}},
            "key_id": {"type": "INTEGER"},
            "emotion": {"type": "STRING"},
            "hook_score": {"type": "INTEGER"},
            "standalone_score": {"type": "INTEGER"},
            "payoff_score": {"type": "INTEGER"},
            "energy_score": {"type": "INTEGER"},
            "description": {"type": "STRING"},
        },
        "required": ["incident", "skip", "pieces", "title", "key_id", "emotion", "hook_score",
                     "standalone_score", "payoff_score", "energy_score"],
    }}},
    "required": ["stories"],
}


# ---------------------------------------------------------------- pass 1 + 2

def select_stories(t: Transcript, meta: VideoMeta, cfg: Config, cache_dir: Path, report: Reporter,
                   refresh: bool = False, info: VideoInfo | None = None, marks=None, focus=None) -> Selection:
    from common.llm import generate_json

    sc = cfg.select
    ss = t.sentences
    heat = sel_mod.heat_fn(info, sc)
    by, about = sel_mod._context(meta, info, sc)
    channel = _channel_note(cfg)
    audience = f"the audience of a channel about: {cfg.channel.niche}" if cfg.channel.niche else "a Shorts audience"
    windows = sel_mod.make_windows(ss, sc.window_min * 60, sc.overlap_min * 60)
    raw: list[dict] = []
    model = None
    calls = 0
    for i, win in enumerate(windows):
        span = f"{sel_mod._mmss(win[0].start)}–{sel_mod._mmss(win[-1].end)}"
        report(i / (len(windows) + 1) * 0.5, f"Finding incidents in {span} ({i + 1}/{len(windows)})…")
        prompt = INCIDENT_PROMPT.format(
            title=meta.title, by=by, about=about, channel=channel, part=i + 1, parts=len(windows), span=span,
            notes=sel_mod._notes(heat, marks), lines="\n".join(sel_mod._line(s, heat, marks) for s in win),
            max_min=sc.story_max_incident_min, audience=audience,
            focus=(f"\nThe creator asked for: \"{focus.text.strip()}\". Score incidents about that higher"
                   f"{' and list only those' if focus.mode == 'only' else ''}.\n") if focus and focus.active else "")
        data, model = generate_json(
            prompt, INCIDENT_SCHEMA, models=[sc.model, *sc.fallback_models], cache_dir=cache_dir, system=SYSTEM,
            refresh=refresh, temperature=sc.temperature, timeout_s=sc.timeout_s, max_retries=sc.max_retries,
            min_interval_s=sc.min_interval_s, task="shorts.story", on_status=lambda m: report(None, m))
        calls += 1
        raw.extend(data.get("incidents") or [])
    incidents = rank_incidents(raw, ss, sc)
    report(0.5, f"{len(incidents)} incidents found; condensing the best {min(len(incidents), sc.max_clips + 4)}…")
    incidents = incidents[:sc.max_clips + 4]

    clips: list[Clip] = []
    rejected: dict[str, int] = {}
    groups = [incidents[k:k + STORIES_PER_CALL] for k in range(0, len(incidents), STORIES_PER_CALL)]
    for g, group in enumerate(groups):
        report(0.5 + 0.5 * g / max(len(groups), 1), f"Condensing stories {g * STORIES_PER_CALL + 1}–"
                                                     f"{g * STORIES_PER_CALL + len(group)} of {len(incidents)}…")
        blocks = [incident_block(inc, ss, f"I{g * STORIES_PER_CALL + k + 1}") for k, inc in enumerate(group)]
        prompt = STORY_PROMPT.format(
            title=meta.title, by=by, about=about, channel=channel, n=len(group), blocks="\n\n".join(blocks),
            min_s=sc.story_min_s, max_s=sc.story_max_s,
            title_style=cfg.channel.title_style or "short and catchy, max 60 characters, no hashtags",
            title_examples="; ".join(f'"{x}"' for x in cfg.channel.title_examples[:8]) or "(none)")
        data, model = generate_json(
            prompt, STORY_SCHEMA, models=[sc.model, *sc.fallback_models], cache_dir=cache_dir, system=SYSTEM,
            refresh=refresh, temperature=sc.temperature, timeout_s=sc.timeout_s, max_retries=sc.max_retries,
            min_interval_s=sc.min_interval_s, task="shorts.story", on_status=lambda m: report(None, m))
        calls += 1
        names = {f"I{g * STORIES_PER_CALL + k + 1}": inc for k, inc in enumerate(group)}
        answers = data.get("stories") or []
        for k, st in enumerate(answers):
            inc = match_incident(st.get("incident"), names, k if len(answers) == len(group) else None)
            c, why = build_story(st, inc, ss, meta.duration, cfg)
            if c is None:
                rejected[why] = rejected.get(why, 0) + 1
            else:
                clips.append(c)
    clips = dedupe(sorted(clips, key=lambda c: -c.score))[:sc.max_clips]
    for r, c in enumerate(clips, 1):
        c.rank = r
    return Selection(source="gemini", model=model, calls=calls, candidates=len(raw), rejected=rejected,
                             clips=clips, note=None if clips else "No incident made a complete story")


def _channel_note(cfg: Config) -> str:
    ch = cfg.channel
    if not ch.niche:
        return ""
    who = f" People it covers: {', '.join(ch.creators)}." if ch.creators else ""
    return f"These shorts are for a channel about: {ch.niche}.{who}\n"


def rank_incidents(raw: list[dict], ss: list[Sentence], sc: SelectCfg) -> list[dict]:
    """Valid incidents, best first, without near-duplicates (windows overlap, so one incident can come twice)."""
    by_id = {s.id: i for i, s in enumerate(ss)}
    out = []
    for r in raw:
        a, b = sel_mod._int(r.get("start_id")), sel_mod._int(r.get("end_id"))
        if a not in by_id or b not in by_id or by_id[b] < by_id[a]:
            continue
        ia, ib = by_id[a], by_id[b]
        if ss[ib].end - ss[ia].start > sc.story_max_incident_min * 60:
            ib = max(ia, max(j for j in range(ia, ib + 1)
                             if ss[j].end - ss[ia].start <= sc.story_max_incident_min * 60))
        if ss[ib].end - ss[ia].start < 8:
            continue
        score = 0.6 * sel_mod._clamp(r.get("funny_score")) + 0.4 * sel_mod._clamp(r.get("story_score"))
        out.append({**r, "ia": ia, "ib": ib, "score": round(score, 2)})
    out.sort(key=lambda r: -r["score"])
    kept: list[dict] = []
    for r in out:
        a0, a1 = ss[r["ia"]].start, ss[r["ib"]].end
        if any(min(a1, ss[k["ib"]].end) - max(a0, ss[k["ia"]].start) > 0.5 * min(a1 - a0, ss[k["ib"]].end - ss[k["ia"]].start)
               for k in kept):
            continue
        kept.append(r)
    return kept


def match_incident(label, names: dict[str, dict], position: int | None = None) -> dict | None:
    """The incident a story answer is about. Models answer "I5", "I5: title" or just the title: the code
    anywhere in the label, else the title, else the answer's position (when there is one answer per incident)."""
    import re

    text = str(label or "").strip()
    m = re.search(r"\bI(\d+)\b", text)
    if m and f"I{m.group(1)}" in names:
        return names[f"I{m.group(1)}"]
    low = text.lower()
    for inc in names.values():
        t = str(inc.get("title") or "").lower().strip()
        if t and (t in low or low.startswith(t[:30])):
            return inc
    if position is not None and 0 <= position < len(names):
        return list(names.values())[position]
    return None


def incident_block(inc: dict, ss: list[Sentence], name: str) -> str:
    lines = [f"[{s.id}] ({sel_mod._mmss(s.start)}, {s.end - s.start:.1f}s) {s.text}" for s in ss[inc["ia"]:inc["ib"] + 1]]
    return f"### {name}: {inc.get('title', '')} — {inc.get('summary', '')}\n" + "\n".join(lines)


def build_story(st: dict, inc: dict | None, ss: list[Sentence], duration: float, cfg: Config
                ) -> tuple[Clip | None, str]:
    """One story answer -> a Clip, or (None, why it was rejected)."""
    sc = cfg.select
    if inc is None:
        return None, "unknown incident"
    if st.get("skip"):
        return None, "no complete story"
    by_id = {s.id: i for i, s in enumerate(ss)}
    lo, hi = inc["ia"], inc["ib"]
    spans: list[tuple[int, int, str]] = []
    for p in st.get("pieces") or []:
        a, b = sel_mod._int(p.get("first_id")), sel_mod._int(p.get("last_id"))
        if a not in by_id or b not in by_id:
            continue
        ia, ib = sorted((by_id[a], by_id[b]))
        ia, ib = max(ia, lo), min(ib, hi)
        if ib < ia:
            continue
        beat = str(p.get("beat") or "build").lower().strip()
        spans.append((ia, ib, beat if beat in BEATS else "build"))
    spans.sort()
    clean: list[tuple[int, int, str]] = []
    for ia, ib, beat in spans:  # no overlaps: a later piece starts after the previous one
        if clean and ia <= clean[-1][1]:
            ia = clean[-1][1] + 1
        if ia <= ib:
            clean.append((ia, ib, beat))
    if not clean:
        return None, "no pieces"
    pieces = pieces_from_spans(clean, ss, duration)
    if sc.trim_lead_fillers:  # open on the first real word ("So, okay, he jumps" -> "he jumps")
        k = sel_mod.lead_trim(ss[clean[0][0]])
        if k:
            a, b, beat = pieces[0]
            pieces[0] = (max(a, ss[clean[0][0]].words[k].start - PIECE_LEAD_S), b, beat)
    total = sum(b - a for a, b, _ in pieces)
    while total > sc.story_max_s and len(pieces) > 2:  # too long: drop build-up pieces from the middle
        k = max((k for k in range(1, len(pieces) - 1) if pieces[k][2] == "build"),
                key=lambda k: pieces[k][1] - pieces[k][0], default=None)
        if k is None:
            break
        pieces.pop(k)
        total = sum(b - a for a, b, _ in pieces)
    if total > sc.story_max_s * 1.15:
        return None, "too long"
    if total < sc.story_min_s * 0.5:  # short gags are fine (10-15 s Shorts do great), fragments are not
        return None, "too short"

    first, last = clean[0][0], clean[-1][1]
    key = sel_mod._int(st.get("key_id"))
    key_i = by_id.get(key) if key is not None else None
    key_t = ss[key_i].end if key_i is not None and any(ia <= key_i <= ib for ia, ib, _ in clean) else None
    actions = []
    for a in st.get("actions") or []:
        j = by_id.get(sel_mod._int(a.get("after_id")))
        txt = action_text(a.get("text"))
        if j is not None and txt and any(ia <= j <= ib for ia, ib, _ in clean):
            actions.append(Action(t=round(ss[j].end, 3), text=txt))
    scores = ClipScores(hook=sel_mod._clamp(st.get("hook_score")), standalone=sel_mod._clamp(st.get("standalone_score")),
                        payoff=sel_mod._clamp(st.get("payoff_score")), energy=sel_mod._clamp(st.get("energy_score")))
    score = round(0.7 * scores.overall() + 0.3 * inc["score"], 1)
    start, end = pieces[0][0], pieces[-1][1]
    text = " ".join(s.text for ia, ib, _ in clean for s in ss[ia:ib + 1])
    title = str(st.get("title") or inc.get("title") or "").strip()[:100]
    hook_text = str(st.get("hook_text") or "").strip()
    tags = [h for h in cfg.channel.hashtags if h.startswith("#")]
    c = Clip(
        id=story_id(pieces), rank=0, start=round(start, 3), end=round(end, 3),
        start_sentence=ss[first].id, end_sentence=ss[last].id, title=title,
        hook=ss[clean[0][0]].text, reason=str(inc.get("summary") or ""), scores=scores, score=score, text=text,
        hook_text=hook_text, show_hook=bool(hook_text), description=str(st.get("description") or "").strip(),
        hashtags=tags, payoff_sentence=ss[key_i].id if key_t is not None else None,
        mode="story", pieces=[[round(a, 3), round(b, 3)] for a, b, _ in pieces], beats=[b for *_, b in pieces],
        actions=actions, key_t=round(key_t, 3) if key_t is not None else None,
        emotion=str(st.get("emotion") or "").lower().strip(),
    )
    return c, ""


def pieces_from_spans(spans: list[tuple[int, int, str]], ss: list[Sentence], duration: float
                      ) -> list[tuple[float, float, str]]:
    """Sentence ranges -> time ranges with a little air, the last one keeping the reaction; near ones joined."""
    out: list[tuple[float, float, str]] = []
    for k, (ia, ib, beat) in enumerate(spans):
        a = max(0.0, ss[ia].start - PIECE_LEAD_S)
        nxt = ss[ib + 1].start if ib + 1 < len(ss) else duration
        tail = REACTION_TAIL_S if k == len(spans) - 1 else PIECE_TAIL_S
        b = min(duration, ss[ib].end + tail, max(ss[ib].end, nxt - 0.05))
        if out and a - out[-1][1] < MERGE_GAP_S:
            pa, _, pbeat = out[-1]
            out[-1] = (pa, max(b, out[-1][1]), pbeat if pbeat == beat else (pbeat if beat == "build" else beat))
        else:
            out.append((a, b, beat))
    return out


def action_text(x) -> str:
    t = " ".join(str(x or "").replace("*", " ").split()).strip().upper()
    if not t or len(t) > 28:
        return ""
    return f"*{t}*"


def story_id(pieces) -> str:
    key = ";".join(f"{a:.2f}-{b:.2f}" for a, b, *_ in pieces)
    return hashlib.sha1(key.encode()).hexdigest()[:8]


def dedupe(clips: list[Clip]) -> list[Clip]:
    """Best first in; drops a story that shares more than a third of its kept time with a better one."""
    kept: list[Clip] = []
    for c in clips:
        mine = sum(b - a for a, b in c.pieces)
        if any(_shared(c, k) > mine / 3 for k in kept):
            continue
        kept.append(c)
    return kept


def _shared(x: Clip, y: Clip) -> float:
    return sum(max(0.0, min(b, d) - max(a, c)) for a, b in x.pieces for c, d in y.pieces)


# ---------------------------------------------------------------- pass 3: watch

WATCH_PROMPT = """This is a condensed short ({dur:.0f} s) cut from a video{by}. Title: "{title}".
What is said (seconds from the start of THIS short):
{lines}

Watch it and answer:
- actions: 0-6 on-screen notes of what visibly HAPPENS that the words don't say (a fall, a slap, someone
  walking off, a face, money being handed over), each 1-4 words in asterisks like "*FALLS IN*", "*TIPS $1,000*",
  "*HE WASN'T READY*", with t = the second in THIS short when it happens. Fewer is better than wrong.
- key_t: the second in THIS short where the key moment / payoff happens on screen
- replay: true if that moment is visual enough to replay in slow motion (a fall, a hit, a reaction face)
- funny_score 0-10 and complete: true if a stranger understands the story and it has an ending
"""

WATCH_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "actions": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "t": {"type": "NUMBER"}, "text": {"type": "STRING"}}, "required": ["t", "text"]}},
        "key_t": {"type": "NUMBER"},
        "replay": {"type": "BOOLEAN"},
        "funny_score": {"type": "INTEGER"},
        "complete": {"type": "BOOLEAN"},
    },
    "required": ["actions", "key_t", "replay", "funny_score", "complete"],
}


def watch(job_dir: Path, meta: VideoMeta, cfg: Config, report: Reporter, refresh: bool = False) -> str:
    """Let a video model watch every story's cut (a small proxy of just the kept pieces) and place the
    action notes, the key moment and the replay on what really happens. Saves selection.json."""
    from common.llm import LLMError, generate_json
    from ..models import Selection, load_json, save_json
    from . import sources

    sc = cfg.select
    path = job_dir / sel_mod.OUT
    sel = load_json(Selection, path)
    todo = [c for c in sel.clips if c.mode == "story" and c.pieces and (refresh or not c.watched)]
    if not todo or not sc.story_watch:
        return ""
    t = load_json(Transcript, job_dir / "transcript.json")
    by = ""
    done = failed = 0
    for i, c in enumerate(todo):
        report(i / len(todo), f"Watching story {i + 1}/{len(todo)}: {c.title[:40]}…")
        try:
            src, lc = sources.resolve(job_dir, meta, c, cfg)
            shift = lc.start - c.start  # source time -> time in that file
            data = proxy(src, [(a + shift, b + shift) for a, b in c.pieces], sc.story_watch_height, sc.story_watch_fps)
            lines = "\n".join(f"({_edited(s.start, c):.1f}s) {s.text}" for s in t.sentences
                              if any(a <= s.start < b for a, b in c.pieces))
            dur = sum(b - a for a, b in c.pieces)
            ans, _ = generate_json(
                [WATCH_PROMPT.format(dur=dur, by=by, title=c.title, lines=lines), ("video/mp4", data)], WATCH_SCHEMA,
                models=[sc.model, *sc.fallback_models], cache_dir=job_dir / sel_mod.CACHE_DIR, refresh=refresh,
                temperature=0.2, timeout_s=sc.timeout_s, max_retries=sc.max_retries, min_interval_s=sc.min_interval_s,
                task="shorts.watch", on_status=lambda m: report(None, m))
        except (LLMError, OSError, subprocess.SubprocessError, ValueError) as e:
            failed += 1
            report(None, f"Couldn't watch \"{c.title[:40]}\" ({str(e)[:160]}); keeping the notes from the transcript")
            continue
        apply_watch(c, ans, cfg.style.replay_max_s)
        done += 1
        save_json(sel, path)
    if failed and not done:
        return f"video model unavailable: action notes from the transcript"
    return f"{done} stor{'y' if done == 1 else 'ies'} watched" + (f", {failed} not" if failed else "")


def apply_watch(c: Clip, ans: dict, max_s: float = 2.2) -> None:
    dur = sum(b - a for a, b in c.pieces)
    acts = []
    for a in ans.get("actions") or []:
        try:
            tt = float(a.get("t"))
        except (TypeError, ValueError):
            continue
        txt = action_text(a.get("text"))
        if txt and 0 <= tt <= dur:
            acts.append(Action(t=round(_source(tt, c), 3), text=txt))
    if acts:
        c.actions = sorted(acts, key=lambda a: a.t)[:6]
    try:
        k = float(ans.get("key_t"))
        if 0 <= k <= dur:
            c.key_t = round(_source(k, c), 3)
    except (TypeError, ValueError):
        pass
    if ans.get("replay") and c.key_t is not None:
        c.replay = replay_window(c, max_s)
    else:
        c.replay = []
    before = c.scores.overall()
    fs = sel_mod._clamp(ans.get("funny_score"))
    c.scores = c.scores.model_copy(update={"energy": round((c.scores.energy + fs) / 2, 1)})
    if ans.get("complete") is False:  # the video model saw no ending: rank it lower, the human decides
        c.scores = c.scores.model_copy(update={"payoff": min(c.scores.payoff, 4.0)})
    c.score = round(c.score + 0.7 * (c.scores.overall() - before), 1)
    c.watched = True


def replay_window(c: Clip, max_s: float = 2.2) -> list[float]:
    """Source seconds around the key moment, inside the piece that holds it."""
    k = c.key_t
    for a, b in c.pieces:
        if a <= k <= b + 0.01:
            ra, rb = max(a, k - max_s * 0.6), min(b, k + max_s * 0.4)
            return [round(ra, 3), round(rb, 3)] if rb - ra >= 0.6 else []
    return []


def _edited(t: float, c: Clip) -> float:
    """Source time -> seconds into the condensed cut."""
    acc = 0.0
    for a, b in c.pieces:
        if t < a:
            return acc
        if t <= b:
            return acc + t - a
        acc += b - a
    return acc


def _source(e: float, c: Clip) -> float:
    acc = 0.0
    for a, b in c.pieces:
        if e <= acc + (b - a):
            return a + (e - acc)
        acc += b - a
    return c.pieces[-1][1]


def proxy(src: Path, pieces: list[tuple[float, float]], height: int, fps: float) -> bytes:
    """A small mp4 of just these pieces (in order) for a video model: low height, low fps, mono audio."""
    from common import ffmpeg

    lo, hi = pieces[0][0], pieces[-1][1]
    shifted = "+".join(f"between(t,{a - lo:.3f},{b - lo:.3f})" for a, b in pieces)
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "p.mp4"
        cmd = [ffmpeg.require("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{lo:.3f}",
               "-t", f"{hi - lo:.3f}", "-i", str(src),
               "-vf", f"select='{shifted}',setpts=N/FRAME_RATE/TB,fps={fps},scale=-2:{height}",
               "-af", f"aselect='{shifted}',asetpts=N/SR/TB", "-ac", "1", "-ar", "16000", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", "32", "-c:a", "aac", "-b:a", "32k", str(out)]
        subprocess.run(cmd, check=True, timeout=600)
        return out.read_bytes()
