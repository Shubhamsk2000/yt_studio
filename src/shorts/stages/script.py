"""Scripts: what every short is made of, for projects with `formats` (the 3 video types x 3 script formats).

  moment   one continuous high-impact scene, 30-60 s
  story    several shots cut into hook -> action -> payoff, 30-60 s; the hook may be a line from later on
  ranking  a countdown from the whole video: "short" (30-60 s, vertical) or "long" (2-4 min, 16:9)

Two steps, so expensive tokens are only spent where judgement matters:

  1. shortlist  a free AI model lists every scene worth a look (shortlist.json)
  2. write      the scripts (script.json), by the free models or by Claude Code (the /make-shorts skill). Both
                write the same JSON against the same rules (configs/script_rules.md), and both go through build():
                bad line numbers, wrong lengths and missing payoffs come back as problems to fix.

A story or a ranking is played from `segments` (mix.py): its own timeline from 0, any order, exact length.
"""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

from common.jsonio import load_json, save_json
from common.paths import CONFIG_DIR
from common.progress import Reporter

from ..config import Config, job_plan, with_job_select
from ..models import Action, Clip, ClipScores, Selection, Sentence, Transcript, VideoMeta
from . import pacing, select as sel_mod, signals

SCRIPT, SHORTLIST = "script.json", "shortlist.json"
RULES = CONFIG_DIR / "script_rules.md"
FORMATS = ("moment", "story", "ranking")
LENGTHS = {"short": (30.0, 60.0), "long": (120.0, 240.0)}
LEAD_S, TAIL_S, LAST_TAIL_S = 0.08, 0.2, 1.0    # air before a part's first word, after its last, after the final one
MAX_QUIET_S = 1.2       # a quiet wordless stretch inside a part is cut down to this
MAX_ACTION_S = 7.0      # a loud one (something happens) is kept up to this long
SCENES_PER_CALL = 3
PARALLEL = 4                        # free AI calls at once
DEFAULT_COUNT = {"moment": 5, "story": 6, "ranking": 1}


class Part(BaseModel):
    """Lines first..last of the transcript (or exact seconds t0..t1, for action without words)."""
    model_config = ConfigDict(extra="ignore")
    first: int | None = None
    last: int | None = None
    t0: float | None = None
    t1: float | None = None
    beat: str = ""          # story: hook, setup, build, payoff, reaction
    label: str = ""         # ranking: what happens, 2-4 words
    hold: bool = False      # keep every second (silent action, a stare)


class Script(BaseModel):
    model_config = ConfigDict(extra="ignore")
    format: str
    title: str
    parts: list[Part]
    hook_text: str = ""
    key: int | None = None          # line where the payoff lands
    why: str = ""
    description: str = ""
    hashtags: list[str] = []
    score: float = 7.0

    @field_validator("hook_text", "title", "why", "description", mode="before")
    @classmethod
    def _text(cls, v):
        return " ".join(str(v or "").split())


class ScriptFile(BaseModel):
    author: str = ""                # "claude" | "free AI"
    model: str | None = None
    plan: str = ""                  # plan_key() these scripts were written for
    clips: list[Script] = []
    problems: list[str] = []        # why scripts were dropped


class Scene(BaseModel):
    first: int
    last: int
    what: str
    payoff: str = ""
    kind: str = "story"
    score: float = 5.0
    label: str = ""


class Shortlist(BaseModel):
    model: str | None = None
    key: str = ""
    scenes: list[Scene] = []


def rules() -> str:
    return RULES.read_text().strip() if RULES.exists() else ""


def plan_key(job_dir: Path) -> str:
    p = job_plan(job_dir)
    f = sel_mod.load_focus(job_dir)
    raw = json.dumps([p.video_type, sorted(p.formats), p.ranking_length, p.writer, p.take,
                      [f.text, f.mode] if f else None])
    return hashlib.sha1(raw.encode()).hexdigest()[:10]


# ---------------------------------------------------------------- script -> clip (pure)

def build(s: Script, ss: list[Sentence], meta: VideoMeta, cfg: Config, *, ranking_length: str = "short",
          audio=None) -> tuple[Clip | None, list[str]]:
    """One script -> (clip, problems). A clip with problems is None: the writer gets them back to fix.
    audio(a, b) -> loudness of source seconds a..b relative to speech (1 = as loud), or None."""
    name = f"\"{s.title[:50]}\""
    if s.format not in FORMATS:
        return None, [f"{name}: unknown format {s.format!r}"]
    by_id = {x.id: i for i, x in enumerate(ss)}
    problems: list[str] = []
    spans: list[tuple[Part, list[tuple[float, float]]]] = []
    for n, p in enumerate(s.parts, 1):
        sp, why = _part_spans(p, ss, by_id, meta.duration, n == len(s.parts), audio)
        if why:
            problems.append(f"{name}, part {n}: {why}")
        else:
            spans.append((p, sp))
    if problems or not spans:
        return None, problems or [f"{name}: no parts"]
    if s.format == "moment":            # one continuous scene: in order, nothing twice
        spans.sort(key=lambda x: x[1][0][0])
    spans = _no_repeats(spans, tease=s.format != "moment")
    long = s.format == "ranking" and ranking_length == "long"
    lo, hi = LENGTHS["long" if long else "short"]
    total = sum(b - a for _, sp in spans for a, b in sp)
    each = " (parts: " + ", ".join(f"{sum(b - a for a, b in sp):.0f}" for _, sp in spans) + " s)"
    if total > hi:
        problems.append(f"{name} is {total:.0f} s; it must be {lo:.0f}-{hi:.0f} s: cut {total - hi + 2:.0f} s of the "
                        "weakest lines" + each)
    if total < lo:
        problems.append(f"{name} is only {total:.0f} s; it must be {lo:.0f}-{hi:.0f} s: add {lo - total + 2:.0f} s that "
                        "belong to it (more build-up or the reaction), or drop it" + each)
    if s.format == "ranking":
        want = (3, 7) if not long else (5, 12)
        n_items = _items(spans)[-1]
        if not want[0] <= n_items <= want[1]:
            problems.append(f"{name}: a {ranking_length} ranking needs {want[0]}-{want[1]} items, it has {n_items}")
        if any(not p.label.strip() for p, _ in spans):
            problems.append(f"{name}: every ranking item needs a label")
    if s.format == "story" and len(spans) < 3:
        problems.append(f"{name}: a story needs at least hook, build and payoff parts")
    if s.format == "moment" and _gap(spans) > 20:
        problems.append(f"{name}: a moment is one continuous scene; these parts are far apart, make it a story")
    if len(s.hook_text) > 48:
        problems.append(f"{name}: hook_text is {len(s.hook_text)} characters, at most 48")
    if problems:
        return None, problems
    return _clip(s, spans, ss, meta, cfg, long), []


def fit(s: Script, ss: list[Sentence], meta: VideoMeta, *, ranking_length: str = "short", audio=None) -> Script:
    """A too short script from a free model, made longer with the lines right next to its parts (the models can't add
    up seconds). The shortest part grows first: a line of build-up, then a line of reaction, in turn. The hook stays."""
    by_id = {x.id: i for i, x in enumerate(ss)}
    parts = [p.model_copy() for p in s.parts]
    if s.format not in FORMATS or not parts or any(p.first not in by_id or (p.last or p.first) not in by_id for p in parts):
        return s
    for k, p in enumerate(parts):
        p.last = p.first if p.last is None else p.last
        if " " in p.beat.strip():       # a sentence instead of a word
            p.beat = "" if s.format == "ranking" else "hook" if k == 0 else "payoff" if k == len(parts) - 1 else "build"
    if any(by_id[p.last] < by_id[p.first] for p in parts):
        return s

    def sec(p: Part) -> float:
        return sum(b - a for a, b in _part_spans(p, ss, by_id, meta.duration, p is parts[-1], audio)[0])

    long = s.format == "ranking" and ranking_length == "long"
    lo = LENGTHS["long" if long else "short"][0]
    grow = [p for k, p in enumerate(parts) if s.format != "story" or k or len(parts) == 1]
    stuck, turn = set(), {}
    while sum(map(sec, parts)) < lo * 1.2 and len(stuck) < len(grow):
        p = min((p for p in grow if id(p) not in stuck), key=sec)
        turn[id(p)] = turn.get(id(p), 0) + 1
        for back in ((True, False) if turn[id(p)] % 2 else (False, True)):
            i = by_id[p.first] - 1 if back else by_id[p.last] + 1
            if not 0 <= i < len(ss):
                continue
            gap = ss[i + 1].start - ss[i].end if back else ss[i].start - ss[i - 1].end
            taken = any(by_id[q.first] <= i <= by_id[q.last] for q in grow if q is not p)
            if gap > 4 or taken or ss[i].end - ss[i].start > 12:
                continue
            p.first, p.last = (ss[i].id, p.last) if back else (p.first, ss[i].id)
            break
        else:
            stuck.add(id(p))
    return s.model_copy(update={"parts": parts})


def _part_spans(p: Part, ss, by_id, duration: float, is_last: bool, audio) -> tuple[list[tuple[float, float]], str]:
    if p.t0 is not None and p.t1 is not None:
        if not 0 <= p.t0 < p.t1 <= (duration or 1e9) + 0.5 or p.t1 - p.t0 > 90:
            return [], f"bad seconds {p.t0}-{p.t1}"
        return [(p.t0, p.t1)], ""
    first, last = p.first, p.last if p.last is not None else p.first
    if first not in by_id or last not in by_id:
        return [], f"line {first if first not in by_id else last} does not exist"
    ia, ib = by_id[first], by_id[last]
    if ib < ia:
        return [], f"lines {first}-{last} are the wrong way round"
    prev_end = ss[ia - 1].end if ia else 0.0
    nxt = ss[ib + 1].start if ib + 1 < len(ss) else duration or ss[ib].end + 5
    a = min(ss[ia].start, max(prev_end, ss[ia].start - LEAD_S))
    tail = LAST_TAIL_S if is_last else TAIL_S
    b = max(ss[ib].end, min(ss[ib].end + tail, nxt - 0.05))
    if p.hold:
        return [(a, b)], ""
    words = [w for x in ss[ia:ib + 1] for w in x.words]
    out, t = [], a
    for w, n in zip(words, words[1:]):
        gap = n.start - w.end
        if gap <= MAX_QUIET_S:
            continue            # short pauses: pacing decides
        level = audio(w.end, n.start) if audio else None
        keep = MAX_ACTION_S if level is not None and level >= 0.8 else MAX_QUIET_S
        if gap <= keep + 0.3:
            continue
        out.append((t, w.end + keep * 0.7))   # most of it right after the words: that is where the reaction is
        t = n.start - keep * 0.3
    out.append((t, b))
    return [(x, y) for x, y in out if y - x > 0.05], ""


def _no_repeats(spans, tease: bool = True):
    """The hook teased up front may be shown again at its place; any other footage plays once."""
    out, used = [], []
    for k, (p, sp) in enumerate(spans):
        fresh = []
        for a, b in sp:
            for u, v in used:
                if u <= a < v:
                    a = v
                if u < b <= v:
                    b = u
            if b - a > 0.15:
                fresh.append((a, b))
        if fresh:
            out.append((p, fresh))
            if not (tease and k == 0 and p.beat.lower().startswith("hook")):
                used += fresh
    return out


def _items(spans) -> list[int]:
    """Which item of a ranking each part belongs to (1, 1, 2...): neighbours with the same label are one item."""
    out, k, last = [], 0, None
    for p, _ in spans:
        label = _plain(p.label).lower()
        k += label != last
        last = label
        out.append(k)
    return out


def _gap(spans) -> float:
    flat = sorted(x for _, sp in spans for x in sp)
    return max((c - b for (_, b), (c, _) in zip(flat, flat[1:])), default=0.0)


def _clip(s: Script, spans, ss: list[Sentence], meta: VideoMeta, cfg: Config, long: bool) -> Clip:
    segments, pieces, beats, chapters, cuts, t = [], [], [], [], [], 0.0
    item = _items(spans)
    n = item[-1]
    prev_end = None
    for k, (p, sp) in enumerate(spans):
        beat = p.beat.lower().strip() or ("item" if s.format == "ranking" else "scene")
        new_item = s.format == "ranking" and (k == 0 or item[k] != item[k - 1])
        if new_item:
            chapters.append(Action(t=round(t, 3), text=f"{n + 1 - item[k]}|{_plain(p.label)}"))
        jump = prev_end is not None and (sp[0][0] < prev_end or sp[0][0] - prev_end > 45)
        if k and (new_item if s.format == "ranking" else jump):
            cuts.append(round(t, 3))        # the viewer moves in time
        for a, b in sp:
            segments.append([round(a, 3), round(b, 3)])
            pieces.append([round(t, 3), round(t + b - a, 3)])
            beats.append(beat)
            t += b - a
        prev_end = sp[-1][1]
    parts = [{"start": round(sp[0][0], 2), "end": round(sp[-1][1], 2), "beat": p.beat or "",
              "label": (f"#{n + 1 - item[k]} {_plain(p.label)}" if s.format == "ranking" else _plain(p.label))}
             for k, (p, sp) in enumerate(spans)]
    text = " ".join(x.text for a, b in segments for x in ss if a <= (x.start + x.end) / 2 <= b)
    key_t = None
    line = next((x for x in ss if x.id == s.key), None) if s.key is not None else None
    if line is not None:
        at = 0.0
        for a, b in segments:
            if a <= line.end <= b + 0.3:
                key_t = round(at + min(line.end, b) - a, 3)     # the last time it plays (after a teaser)
            at += b - a
    v = max(0.0, min(10.0, s.score))
    ident = json.dumps([s.format, long, segments, [c.text for c in chapters]])
    tags = [h if h.startswith("#") else f"#{h}" for h in s.hashtags if h.strip()] or list(cfg.channel.hashtags)
    if long:
        tags = [h for h in tags if h.lower() != "#shorts"]
    return Clip(
        id=hashlib.sha1(ident.encode()).hexdigest()[:8], rank=0, start=0.0, end=round(t, 3), start_sentence=0,
        end_sentence=10 ** 9, title=s.title[:100], hook=text[:160], reason=s.why, why=s.why,
        scores=ClipScores(hook=v, standalone=v, payoff=v, energy=v), score=round(v, 1), text=text,
        hook_text=s.hook_text, show_hook=bool(s.hook_text), description=s.description, hashtags=tags[:6],
        mode="mix", segments=segments, pieces=pieces, beats=beats, chapters=chapters, cuts=cuts, key_t=key_t,
        format=s.format, landscape=long, parts=parts)


def _plain(x: str) -> str:
    return " ".join(str(x or "").replace("|", " ").replace("#", " ").split())[:28].strip()


# ---------------------------------------------------------------- the writer: free AI

SYSTEM = ("You are the head editor of a YouTube Shorts clip channel. You know why people swipe away: slow openings, "
          "no context, no payoff. You only use what is really in the transcript and never invent what happened.")

SCENES_PROMPT = """Video: "{title}"{by}
{about}{channel}Part {part} of {parts} of the transcript. Each line: id text. "@m:ss" = time. "!" after an id = shouted,
"~3" = 3 seconds of loud noise without words right after it (a crash, screams, laughter: often the real payoff).
{focus}
{lines}

List the {n} best scenes of this part for short videos, best first. A scene = one event with a start and an end:
a problem or goal, what happens, how it ends. Prefer, in this order: a reversal (they were wrong, the opposite happens),
a fail, a confrontation, a surprising fact or claim that is then explained, a big emotion. Skip greetings, thanks,
sponsors, small talk and explanations of rules.
- first, last: line ids, from where the situation is set up to the end of the reaction
- what: one sentence: who wants what, and what goes wrong or surprises
- payoff: quote the line where it lands
- kind: "moment" if 30-60 s of it work uncut, "story" if it needs cutting, "gag" if it is only a few seconds long
- label: 2-4 words naming what happens ("STEALS KID'S BIKE")
- score 0-10: would a stranger who doesn't know these people watch to the end? 5 = average, 9 = rare
"""

_I, _S, _N = {"type": "INTEGER"}, {"type": "STRING"}, {"type": "NUMBER"}
SCENES_SCHEMA = {"type": "OBJECT", "properties": {"scenes": {"type": "ARRAY", "items": {
    "type": "OBJECT", "properties": {"first": _I, "last": _I, "what": _S, "payoff": _S, "kind": _S, "label": _S,
                                     "score": _N},
    "required": ["first", "last", "what", "payoff", "kind", "label", "score"]}}}, "required": ["scenes"]}

WRITE_PROMPT = """Video: "{title}"{by}
{about}{channel}{focus}
{rules}

Write {want}.

The scenes to choose from. Each line: id (seconds it lasts) text.

{scenes}

Answer with "clips": a list of scripts. Each has: format, title, hook_text, parts [{{first, last, beat, label}}] in
PLAYING order, key (the line id where the payoff lands), why (one sentence: why a stranger watches to the end),
description (one sentence), score 0-10. Add up the seconds of your lines: the total must be within the limits.
{again}"""

WRITE_SCHEMA = {"type": "OBJECT", "properties": {"clips": {"type": "ARRAY", "items": {
    "type": "OBJECT", "properties": {
        "format": _S, "title": _S, "hook_text": _S, "key": _I, "why": _S, "description": _S, "score": _N,
        "parts": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "first": _I, "last": _I, "beat": _S, "label": _S}, "required": ["first", "last", "beat", "label"]}}},
    "required": ["format", "title", "hook_text", "parts", "key", "why", "description", "score"]}}},
    "required": ["clips"]}


RANKING_PROMPT = """Video: "{title}"
{focus}
Scenes from this video, with a score:
{scenes}

Make one countdown ("Top {n} ...") for YouTube Shorts from these scenes.
- One clear theme that at least {n} of them fit: fails, times he got humbled, funniest reactions, craziest moments...
- items: exactly {n} scenes in PLAYING order: the second best first, the best one LAST. No two alike. Only scenes a stranger
  understands in 8 seconds.
- label: 2-4 words saying what happens, never giving away a surprise ("STEALS KID'S BIKE")
- title: 4-9 words, at most 50 characters. hook_text: the theme in 3-6 words, on screen above the list
  ("Times Korea HUMBLED Speed").
- why: one sentence. description: one sentence. Only say what is really in the scenes.
"""
RANKING_SCHEMA = {"type": "OBJECT", "properties": {
    "title": _S, "hook_text": _S, "why": _S, "description": _S,
    "items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"scene": _I, "label": _S},
                                         "required": ["scene", "label"]}}},
    "required": ["title", "hook_text", "why", "description", "items"]}


def _ask(prompt, schema, cfg: Config, job_dir: Path, report: Reporter, task: str, refresh=False):
    from common.llm import generate_json

    sc = cfg.select
    return generate_json(prompt, schema, models=[sc.model, *sc.fallback_models], cache_dir=job_dir / sel_mod.CACHE_DIR,
                         system=SYSTEM, refresh=refresh, temperature=sc.temperature, timeout_s=sc.timeout_s,
                         max_retries=sc.max_retries, min_interval_s=sc.min_interval_s, task=task,
                         on_status=lambda m: report(None, m))


def compact(ss: list[Sentence], marks=None) -> str:
    """The transcript in as few tokens as possible: id, loudness marks, text; a time stamp every ~30 s."""
    out, last = [], -99.0
    for s in ss:
        if s.start - last >= 30:
            out.append(f"@{int(s.start) // 60}:{int(s.start) % 60:02d}")
            last = s.start
        m = marks.get(s.id) if marks else None
        flag = ("!" if m and m.loud else "") + (f"~{m.burst_after_s:.0f}" if m and m.burst_after_s >= 1 else "")
        out.append(f"{s.id}{flag} {s.text}")
    return "\n".join(out)


def shortlist(job_dir: Path, t: Transcript, meta: VideoMeta, cfg: Config, report: Reporter, marks=None,
              info=None) -> Shortlist:
    path = job_dir / SHORTLIST
    focus = sel_mod.load_focus(job_dir)
    key = hashlib.sha1(json.dumps([SCENES_PROMPT, len(t.sentences), focus.text if focus else "", cfg.select.video_kind]
                                  ).encode()).hexdigest()[:10]
    if path.exists() and (old := load_json(Shortlist, path)).key == key and old.scenes:
        return old
    by, about = sel_mod._context(meta, info, cfg.select)
    windows = sel_mod.make_windows(t.sentences, cfg.select.window_min * 60, cfg.select.overlap_min * 60)
    raw, model = [], None
    ids = {s.id for s in t.sentences}

    def ask(i: int):
        return _ask(SCENES_PROMPT.format(
            title=meta.title, by=by, about=about, channel=_channel(cfg), part=i + 1, parts=len(windows),
            focus=_focus(focus), lines=compact(windows[i], marks), n=10), SCENES_SCHEMA, cfg, job_dir, report,
            "shorts.select")

    # free models take 1-5 min per part: ask for several at once
    with ThreadPoolExecutor(PARALLEL) as pool:
        jobs = [pool.submit(ask, i) for i in range(len(windows))]
        try:
            report(0.0, f"Free AI: listing scenes in {len(windows)} parts…")
            for n, _ in enumerate(as_completed(jobs), 1):
                report(n / len(windows), f"Free AI: listed the scenes of {n}/{len(windows)} parts")
            answers = [j.result() for j in jobs]
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    for data, model in answers:
        for x in data.get("scenes") or []:
            try:
                sc = Scene.model_validate(x)
            except ValueError:
                continue
            if sc.first in ids and sc.last in ids and sc.first <= sc.last:
                raw.append(sc)
    at = {s.id: s for s in t.sentences}
    scenes: list[Scene] = []
    for sc in sorted(raw, key=lambda x: -x.score):
        a, b = at[sc.first].start, at[sc.last].end
        if b - a > 720 or any(min(b, at[k.last].end) - max(a, at[k.first].start) > 0.5 * min(
                b - a, at[k.last].end - at[k.first].start) for k in scenes):
            continue
        scenes.append(sc)
    out = Shortlist(model=model, key=key, scenes=scenes[:30])
    save_json(out, path)
    return out


def scene_block(k: int, sc: Scene, t: Transcript, seconds: bool = True) -> str:
    lines = [s for s in t.sentences if sc.first <= s.id <= sc.last]
    head = f"### S{k} @{sel_mod._mmss(lines[0].start)} ({lines[-1].end - lines[0].start:.0f} s, {sc.kind}, {sc.score:g}) {sc.what}"
    return head + "\n" + "\n".join(f"{s.id} ({s.end - s.start:.1f}) {s.text}" if seconds else f"{s.id} {s.text}"
                                   for s in lines)


def _channel(cfg: Config) -> str:
    ch = cfg.channel
    return f"The shorts are for a channel about: {ch.niche}\n" if ch.niche else ""


def _focus(f) -> str:
    if not f or not f.active:
        return ""
    return f"The creator asked for: \"{f.text.strip()}\". " + ("Use ONLY that.\n" if f.mode == "only" else "Prefer that.\n")


def write_free(job_dir: Path, t: Transcript, meta: VideoMeta, cfg: Config, sl: Shortlist, report: Reporter,
               audio=None, info=None) -> ScriptFile:
    """The free models write the scripts, a few scenes per call; scripts with problems go back once."""
    from common.llm import LLMError

    plan = job_plan(job_dir)
    by, about = sel_mod._context(meta, info, cfg.select)
    focus = _focus(sel_mod.load_focus(job_dir))
    todo: list[tuple[str, list[Scene]]] = []
    cut = [f for f in plan.formats if f != "ranking"]
    if cut:
        pool = [s for s in sl.scenes if s.kind != "gag"][:16]
        for k in range(0, len(pool), SCENES_PER_CALL):
            group = pool[k:k + SCENES_PER_CALL]
            todo.append((f"at most one script per scene, only for scenes that really work, format {' or '.join(cut)} "
                         "(whichever suits the scene)", group))
    if "ranking" in plan.formats:
        todo.append(("ranking", sl.scenes[:24]))

    def write(want: str, group: list[Scene]) -> tuple[list[Script], list[str], str | None]:
        if want == "ranking":
            return write_ranking(group, t, meta, cfg, plan.ranking_length, audio, focus,
                                 lambda p, sc: _ask(p, sc, cfg, job_dir, report, "shorts.script"))
        good, bad, again, model = [], [], "", None
        blocks = "\n\n".join(scene_block(k, s, t) for k, s in enumerate(group, 1))
        for attempt in range(2):
            prompt = WRITE_PROMPT.format(title=meta.title, by=by, about=about, channel=_channel(cfg), focus=focus,
                                         rules=rules(), want=want, scenes=blocks, again=again)
            try:
                data, model = _ask(prompt, WRITE_SCHEMA, cfg, job_dir, report, "shorts.script")
            except LLMError as e:
                return good, bad or [str(e)[:200]], model
            bad = []
            for x in data.get("clips") or []:
                try:
                    s = fit(Script.model_validate(x), t.sentences, meta, ranking_length=plan.ranking_length, audio=audio)
                except ValueError:
                    continue
                c, why = build(s, t.sentences, meta, cfg, ranking_length=plan.ranking_length, audio=audio)
                if c is None:
                    bad += why
                else:
                    good.append(s)
            if not bad:
                break
            again = "\nYour last answer had these problems. Send ONLY the fixed versions of these scripts:\n- " + "\n- ".join(bad)
        return good, bad, model

    good: list[Script] = []
    problems: list[str] = []
    model = None
    report(0.0, f"Free AI: writing scripts in {len(todo)} parts…")
    with ThreadPoolExecutor(PARALLEL) as pool:
        jobs = [pool.submit(write, *x) for x in todo]
        try:
            for n, _ in enumerate(as_completed(jobs), 1):
                report(n / len(todo), f"Free AI: wrote {n}/{len(todo)} parts")
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        for g, p, m in (j.result() for j in jobs):
            good += [x for x in g if not any(k.title == x.title for k in good)]
            problems += p
            model = m or model
    if not good:
        raise LLMError("no script worked out: " + "; ".join(problems[:3]))
    return ScriptFile(author="free AI", model=model, clips=good, problems=problems)


# ---------------------------------------------------------------- the stage

def write_ranking(scenes: list[Scene], t: Transcript, meta: VideoMeta, cfg: Config, length: str, audio, focus: str, ask
                  ) -> tuple[list[Script], list[str], str | None]:
    """The model picks the theme, the scenes and their order from the shortlist; the code cuts every item around the
    line where it lands (models can't fit five scenes into 60 seconds)."""
    from common.llm import LLMError

    n, each = (5, 9.0) if length == "short" else (9, 17.0)
    n = min(n, len(scenes))
    if n < 3:
        return [], ["not enough scenes for a ranking"], None
    listing = "\n".join(f"{k}. [{x.score:g}] {x.label}: {x.what} Lands on: \"{x.payoff[:100]}\"" for k, x in enumerate(scenes, 1))
    try:
        data, model = ask(RANKING_PROMPT.format(title=meta.title, focus=focus, scenes=listing, n=n), RANKING_SCHEMA)
    except LLMError as e:
        return [], [str(e)[:200]], None
    parts, seen = [], set()
    for x in data.get("items") or []:
        k = x.get("scene")
        if not isinstance(k, int) or not 1 <= k <= len(scenes) or k in seen:
            continue
        seen.add(k)
        a, b = item_lines(scenes[k - 1], t.sentences, each)
        if not any(p.first <= b and a <= p.last for p in parts):
            parts.append(Part(first=a, last=b, label=" ".join(str(x.get("label") or scenes[k - 1].label).split()[:5])))
    parts = parts[-n:]
    s = Script(format="ranking", title=data.get("title") or "", hook_text=str(data.get("hook_text") or "")[:48],
               parts=parts or [Part()], why=data.get("why") or "", description=data.get("description") or "")
    s = fit(s, t.sentences, meta, ranking_length=length, audio=audio)
    c, why = build(s, t.sentences, meta, cfg, ranking_length=length, audio=audio)
    while c is None and len(s.parts) > 4 and "cut" in " ".join(why):    # too long: without its weakest item
        s = s.model_copy(update={"parts": s.parts[1:]})
        c, why = build(s, t.sentences, meta, cfg, ranking_length=length, audio=audio)
    return ([s], [], model) if c else ([], why, model)


def item_lines(sc: Scene, ss: list[Sentence], seconds: float) -> tuple[int, int]:
    """The lines of a scene that make one ranking item: up to and just past the line where it lands."""
    from difflib import SequenceMatcher

    lines = [x for x in ss if sc.first <= x.id <= sc.last]
    say = _plain(sc.payoff).lower()
    k = max(range(len(lines)), key=lambda i: (SequenceMatcher(None, _plain(lines[i].text).lower(), say).ratio(), i)) \
        if say else len(lines) - 1
    a = b = k
    if k + 1 < len(lines) and lines[k + 1].end - lines[k].end < seconds * 0.3:
        b = k + 1                                       # the reaction
    while a > 0 and lines[b].end - lines[a - 1].start <= seconds:
        a -= 1
    return lines[a].id, lines[b].id


def loudness_fn(job_dir: Path, t: Transcript, cfg: Config, report: Reporter):
    """(audio(a, b) relative to speech, sentence marks)"""
    sig, marks = sel_mod._audio(job_dir, t, cfg.select, False, report)
    if sig is None:
        return None, None

    def level(a: float, b: float) -> float:
        i, j = int(a / sig.bin_s), max(int(a / sig.bin_s) + 1, int(b / sig.bin_s))
        db = sig.loudness[i:j]
        return 10 ** ((sum(db) / len(db) - sig.speech_db) / 20) if db else 0.0
    return level, marks


def make_selection(job_dir: Path, sf: ScriptFile, t: Transcript, meta: VideoMeta, cfg: Config, audio=None
                   ) -> tuple[Selection, list[str]]:
    """Scripts -> selection.json content: best first within each format, no near-duplicates."""
    plan = job_plan(job_dir)
    clips, problems = [], []
    for s in sf.clips:
        c, why = build(s, t.sentences, meta, cfg, ranking_length=plan.ranking_length, audio=audio)
        if c is None:
            problems += why
            continue
        if s.format != "ranking" and any(k.format != "ranking" and _shared(c, k) > 0.4 for k in clips):
            problems.append(f"\"{s.title[:50]}\" uses the same footage as a better script")
            continue
        clips.append(c)
    clips.sort(key=lambda c: (FORMATS.index(c.format), -c.score))
    for r, c in enumerate(clips, 1):
        c.rank = r
    return Selection(source="claude" if sf.author == "claude" else "gemini", model=sf.model, clips=clips,
                     candidates=len(sf.clips), author=sf.author, focus=sel_mod.load_focus(job_dir),
                     note=None if clips else "No script worked out; press Make again, or let Claude Code write them"), problems


def _shared(x: Clip, y: Clip) -> float:
    both = sum(max(0.0, min(b, d) - max(a, c)) for a, b in x.segments for c, d in y.segments)
    return both / max(0.1, min(x.duration, y.duration))


def run(job_dir: Path, meta: VideoMeta, cfg: Config, *, report: Reporter) -> tuple[Selection | None, str]:
    """-> (selection, summary); selection None = waiting for Claude Code to write the scripts."""
    cfg = with_job_select(cfg, job_dir)
    plan, key = job_plan(job_dir), plan_key(job_dir)
    t = load_json(Transcript, job_dir / "transcript.json")
    out = job_dir / sel_mod.OUT
    path = job_dir / SCRIPT
    sf = load_json(ScriptFile, path) if path.exists() else None
    if sf and sf.plan == key and sf.clips and out.exists():
        sel = load_json(Selection, out)
        return sel, describe(sel)
    from .download import load_info

    info = load_info(job_dir, meta, cfg)
    audio, marks = loudness_fn(job_dir, t, cfg, report)
    if not (sf and sf.plan == key and sf.clips):
        try:
            sl = shortlist(job_dir, t, meta, cfg, report, marks, info)
        except Exception as e:  # noqa: BLE001  (Claude can read the transcript itself)
            if plan.writer != "claude":
                raise
            report(None, f"Shortlist unavailable ({str(e)[:160]}); Claude reads the transcript instead")
            sl = Shortlist()
        if plan.writer == "claude":
            out.unlink(missing_ok=True)
            return None, f"{len(sl.scenes)} scenes shortlisted · waiting for Claude Code to write the scripts"
        sf = write_free(job_dir, t, meta, cfg, sl, report, audio, info)
        sf.plan = key
        save_json(sf, path)
    sel, problems = make_selection(job_dir, sf, t, meta, cfg, audio)
    for p in (sf.problems + problems)[:8]:
        report(None, f"Script skipped: {p}")
    save_json(sel, out)
    return sel, describe(sel)


def describe(sel: Selection) -> str:
    n = {f: sum(c.format == f for c in sel.clips) for f in FORMATS}
    who = "Claude Code" if sel.author == "claude" else sel.model or "free AI"
    return (", ".join(f"{v} {f if v == 1 else {'moment': 'moments', 'story': 'stories', 'ranking': 'rankings'}[f]}"
                      for f, v in n.items() if v) or "No scripts") + f" · written by {who}"


def apply(job_dir: Path, meta: VideoMeta, cfg: Config, data: dict, *, dry: bool = False) -> dict:
    """Scripts from Claude Code: validated and (unless dry) saved. {clips: [...], problems: [...]}.
    Nothing is saved while there are problems, so a bad line number can't silently drop a script."""
    cfg = with_job_select(cfg, job_dir)
    t = load_json(Transcript, job_dir / "transcript.json")
    sf, bad = ScriptFile(author="claude", plan=plan_key(job_dir)), []
    for k, x in enumerate(data.get("clips") or [], 1):
        try:
            sf.clips.append(Script.model_validate(x))
        except ValueError as e:
            bad.append(f"clip {k}: {str(e)[:200]}")
    audio, _ = loudness_fn(job_dir, t, cfg, lambda *a, **k: None)
    sel, problems = make_selection(job_dir, sf, t, meta, cfg, audio)
    problems = bad + problems
    if not sel.clips and not problems:
        problems = ["no clips in the script"]
    if not dry and not problems:
        save_json(sf, job_dir / SCRIPT)
        save_json(sel, job_dir / sel_mod.OUT)
    return {"saved": not dry and not problems, "problems": problems,
            "clips": [{"rank": c.rank, "id": c.id, "format": c.format, "title": c.title, "seconds": round(c.duration, 1),
                       "text": c.text[:200]} for c in sel.clips]}


def brief(job_dir: Path, meta: VideoMeta, cfg: Config, *, full_tokens: int = 16000, scenes: int = 18) -> str:
    """Everything Claude needs to write the scripts, as short as possible: the whole transcript when it is small,
    else only the shortlisted scenes."""
    cfg = with_job_select(cfg, job_dir)
    plan = job_plan(job_dir)
    t = load_json(Transcript, job_dir / "transcript.json")
    _, marks = loudness_fn(job_dir, t, cfg, lambda *a, **k: None)
    sl = load_json(Shortlist, job_dir / SHORTLIST) if (job_dir / SHORTLIST).exists() else Shortlist()
    f = sel_mod.load_focus(job_dir)
    head = [f"VIDEO {meta.title} · {meta.duration / 60:.0f} min · type {plan.video_type}",
            f"MAKE {', '.join(plan.formats)}" + (f" (ranking: {plan.ranking_length})" if "ranking" in plan.formats else ""),
            f"FOCUS {f.text}" if f and f.active else "", "", rules(), "",
            "Marks: ! = shouted, ~3 = 3 s of loud noise without words after the line.", ""]
    whole = compact(t.sentences, marks)
    if len(whole) / 4 <= full_tokens or not sl.scenes:
        body = ["SCENES THE FREE AI LIKED (a hint, not a limit)",
                *[f"{s.first}-{s.last} {s.score:g} {s.what}" for s in sl.scenes[:scenes]], "", "TRANSCRIPT", whole]
    else:
        body = []
        for k, s in enumerate(sl.scenes[:scenes], 1):
            lines = [x for x in t.sentences if s.first <= x.id <= s.last]
            body += [f"### S{k} {s.score:g} {s.what}", compact(lines, marks), ""]
    return "\n".join([x for x in head if x is not None] + body)
