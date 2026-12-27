"""Compilation projects: one Short made of the best moments of many processed videos ("Speed's funniest fails").

The archive is every project's picks (selection.json): each one was already found, scored and titled by the AI and
has its own video file. A compilation project downloads nothing itself:

  1. select    shortlist: the AI reads one line per archived pick and keeps the ones that fit the theme; cut: it
               reads those picks' transcript lines and keeps one tight stretch of each (setup, punchline, reaction),
               in play order (a countdown ends on the best one), plus the title and the on-screen hook
               -> compilation.json
  2. assemble  every stretch is cut from its project's clip video (fetched again if it's gone), evened out (size,
               frame rate, loudness) and joined into source.mp4, with the stretches' transcript lines on that
               timeline -> meta.json, transcript.json, audio.wav, selection.json (one story clip, a chapter per moment)

Then the usual stages run on it (sources, reframe, captions, render), so review, export and the editor work as for
any project. The "#5 ... #1" labels are the clip's chapters (drawn with the captions).
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from ..config import LAYOUT_FILE, LAYOUT_KEYS, Config, load_job_options, with_job_layout, with_job_select
from ..models import (Action, Clip, ClipScores, Selection, Sentence, Transcript, VideoMeta, Word, load_json,
                      save_json)
from common import ffmpeg
from common.lock import job_lock
from common.progress import Reporter
from . import select as sel_mod
from . import sources

FILE = "compilation.json"
SOURCE = "source.mp4"
PARTS_DIR = "parts"
MAX_CANDIDATES = 300      # archive lines the shortlist pass reads (best first)
SHORTLIST = 10            # picks the cut pass reads in full
PAD_S = 0.25              # video kept on each side of a stretch (the render only plays the stretch itself)
LEAD_S = 0.08             # air before a stretch's first word
TAIL_S = 0.6              # ...and after its last (the reaction)
MOMENT_MIN_S, MOMENT_MAX_S = 2.5, 16.0  # one moment's length (longer: lines are dropped around its payoff)
TOTAL_MIN_S, TOTAL_MAX_S = 30.0, 58.0
LOUDNESS = "loudnorm=I=-16:TP=-1.5:LRA=11"  # moments from different videos play at one level (render sets the final)

Format = Literal["auto", "countdown", "montage"]


class CompileError(RuntimeError):
    pass


class CompRequest(BaseModel):
    theme: str
    format: Format = "auto"
    moments: int | None = None   # how many (None = the AI decides, 4-6)
    take: int = 0                # "Pick again" counts up: a fresh answer instead of the cached one


class CompMoment(BaseModel):
    job: str                     # the project it comes from
    clip: str                    # the pick in that project it was cut from
    video: str                   # that project's video title
    pieces: list[list[float]]    # source seconds in that video, in order
    first_sentence: int
    last_sentence: int
    key_t: float | None = None   # where the payoff lands (source seconds)
    label: str = ""              # "#3" in a countdown
    why: str = ""
    text: str = ""


class CompPlan(BaseModel):
    key: str                     # the request it answers (a changed theme picks again)
    title: str
    hook_text: str = ""
    description: str = ""
    format: str = "montage"
    emotion: str = ""
    moments: list[CompMoment]
    model: str | None = None
    calls: int = 0
    candidates: int = 0          # archive picks it chose from
    videos: int = 0              # ...out of this many projects


class Compilation(BaseModel):
    request: CompRequest
    plan: CompPlan | None = None


def path(job_dir: Path) -> Path:
    return job_dir / FILE


def is_compilation(job_dir: Path) -> bool:
    return path(job_dir).exists()


def load(job_dir: Path) -> Compilation:
    return load_json(Compilation, path(job_dir))


def save(job_dir: Path, comp: Compilation) -> None:
    save_json(comp, path(job_dir))


def request_key(r: CompRequest) -> str:
    raw = json.dumps([" ".join(r.theme.split()).lower(), r.format, r.moments, r.take])
    return hashlib.sha1(raw.encode()).hexdigest()[:10]


def new_id(theme: str, salt: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", theme.lower()).strip("-")[:32].strip("-") or "mix"
    return f"comp-{slug}-{hashlib.sha1((theme + salt).encode()).hexdigest()[:6]}"


def forget_outputs(job_dir: Path) -> None:
    """Everything made from the current plan (a new pick rebuilds it)."""
    for name in (SOURCE, "meta.json", "transcript.json", "audio.wav", sel_mod.OUT):
        (job_dir / name).unlink(missing_ok=True)
    shutil.rmtree(job_dir / PARTS_DIR, ignore_errors=True)


# ---------------------------------------------------------------- the archive

@dataclass
class Candidate:
    key: str                     # "C12": how the AI refers to it
    job: str
    dir: Path
    clip: Clip
    video: str
    review: str | None
    same_channel: bool


def archive(ws: Path, channel: str | None, exclude: str = "") -> tuple[list[Candidate], int]:
    """Every usable pick of every finished project (not compilations), best first. Returns (candidates, projects)."""
    from ..export import load_reviews

    out: list[Candidate] = []
    projects = 0
    for d in sorted(ws.iterdir()) if ws.exists() else []:
        if not d.is_dir() or d.name == exclude or is_compilation(d):
            continue
        sp, tp, mp = d / sel_mod.OUT, d / "transcript.json", d / "meta.json"
        if not (sp.exists() and tp.exists() and mp.exists()):
            continue
        try:
            sel = load_json(Selection, sp)
            meta = load_json(VideoMeta, mp)
        except Exception:  # noqa: BLE001  (a half-written project: skip it)
            continue
        reviews = load_reviews(d)
        same = bool(channel) and load_job_options(d).get("channel") == channel
        n = 0
        for c in sel.clips:
            if reviews.get(c.id) == "rejected":
                continue
            if c.segments:  # a mix: its times aren't the video's, and its moments are in the archive as stories
                continue
            out.append(Candidate("", d.name, d, c, meta.title, reviews.get(c.id), same))
            n += 1
        projects += n > 0

    def rank(x: Candidate) -> float:
        return x.clip.score + (1.0 if x.review == "approved" else 0) + (0.5 if x.same_channel else 0)

    out.sort(key=lambda x: -rank(x))
    out = out[:MAX_CANDIDATES]
    for i, x in enumerate(out, 1):
        x.key = f"C{i}"
    return out, projects


def _snippet(text: str, n: int = 160) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def candidate_line(x: Candidate) -> str:
    c = x.clip
    tags = [f"{c.duration:.0f}s", f"score {c.score:g}"]
    if c.emotion:
        tags.append(c.emotion)
    if c.heat is not None:
        tags.append(f"replayed {c.heat:.2f}")
    if x.review == "approved":
        tags.append("approved by the creator")
    return f'[{x.key}] "{c.title}" ({", ".join(tags)}; video: "{x.video[:70]}") {c.reason} | says: "{_snippet(c.text)}"'


# ---------------------------------------------------------------- 1. select

SYSTEM = """You are the head editor of a viral YouTube Shorts compilation channel. You build fast compilations \
("Top 5 times...", "Funniest...") from moments of the biggest creators: every moment lands in a few seconds \
without context, and the best one comes last."""

SHORTLIST_PROMPT = """We are making ONE YouTube Short: a compilation of "{theme}".
{channel}Below are {n} moments already cut from {videos} videos. Each line is:
[id] "title" (length, score, emotion, how much viewers replayed it; video) what happens | what is said

{lines}

Pick up to {k} moments that fit "{theme}" best and would be strongest in a fast compilation: they must really match
the theme, be funny / surprising / impressive, and land in a few seconds without the rest of the video. Prefer
variety (different videos and situations). Pick fewer if only a few match; none if nothing matches."""

SHORTLIST_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "picks": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "id": {"type": "STRING"}, "why": {"type": "STRING"}}, "required": ["id", "why"]}},
        "note": {"type": "STRING"},
    },
    "required": ["picks"],
}

CUT_PROMPT = """We are making ONE YouTube Short: a compilation of "{theme}".
{channel}These moments fit. Each is "### id: title (video)" and its transcript lines: [line id] (at: seconds from
the moment's start) text. Silences between lines play too, so a stretch lasts from its first line's start to its
last line's end.

{blocks}

Build the compilation, {min_s:.0f}-{max_s:.0f} seconds in total:
- choose {count} of these moments{format_rule}
- from each keep ONE tight stretch of 4-14 seconds, [first_id, last_id] from that moment's own lines: the setup
  line(s), the punchline / fail / reaction, and stop right after the reaction. The first line must make sense to a
  stranger (no "he/that/this" pointing at something unseen).
- key_id: the line where that moment's payoff lands
- moments: in the order they play
- format: "countdown" (a ranking shown as #N ... #1: weakest first, the best moment LAST) or "montage" (one fast
  flow: a strong moment first, the strongest last)
- title: {title_style}
  Examples of titles this channel uses: {title_examples}
- hook_text: on-screen text for the first 2 seconds, max 6 words, no emojis: says what this compilation is
- emotion: one of funny, chaos, savage, wholesome, hype, shock, sad
- description: one sentence for the upload, no hashtags"""

CUT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "format": {"type": "STRING"},
        "title": {"type": "STRING"},
        "hook_text": {"type": "STRING"},
        "emotion": {"type": "STRING"},
        "description": {"type": "STRING"},
        "moments": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "id": {"type": "STRING"}, "first_id": {"type": "INTEGER"}, "last_id": {"type": "INTEGER"},
            "key_id": {"type": "INTEGER"}, "why": {"type": "STRING"}},
            "required": ["id", "first_id", "last_id", "key_id"]}},
    },
    "required": ["format", "title", "hook_text", "moments"],
}


def _channel_note(cfg: Config) -> str:
    ch = cfg.channel
    if not ch.niche:
        return ""
    who = f" People it covers: {', '.join(ch.creators)}." if ch.creators else ""
    return f"It is for a channel about: {ch.niche}.{who}\n"


def _ask(prompt: str, schema: dict, cfg: Config, job_dir: Path, report: Reporter, take: int):
    from common.llm import generate_json

    sc = cfg.select
    return generate_json(
        prompt + (f"\n\n(Take {take + 1}: make a different selection from earlier takes.)" if take else ""),
        schema, models=[sc.model, *sc.fallback_models], cache_dir=job_dir / sel_mod.CACHE_DIR, system=SYSTEM,
        temperature=min(0.9, sc.temperature + 0.25 * take), timeout_s=sc.timeout_s, max_retries=sc.max_retries,
        min_interval_s=sc.min_interval_s, task="shorts.compile", on_status=lambda m: report(None, m))


def run_select(job_dir: Path, cfg: Config, *, report: Reporter | None = None, force: bool = False) -> str:
    report = report or (lambda fraction=None, message=None: None)
    cfg = with_job_select(cfg, job_dir)
    comp = load(job_dir)
    req = comp.request
    key = request_key(req)
    if comp.plan and comp.plan.key == key and not force:
        return describe(comp.plan, cached=True)
    forget_outputs(job_dir)

    report(0.0, "Reading the archive…")
    cands, videos = archive(cfg.workspace(), cfg.channel.id or None, exclude=job_dir.name)
    if not cands:
        raise CompileError("The archive is empty: make shorts from a few videos first, then build a compilation "
                           "from their moments")
    by_key = {x.key: x for x in cands}
    report(0.1, f"Shortlisting from {len(cands)} moments in {videos} videos…")
    prompt = SHORTLIST_PROMPT.format(theme=req.theme, channel=_channel_note(cfg), n=len(cands), videos=videos,
                                     lines="\n".join(candidate_line(x) for x in cands), k=SHORTLIST)
    data, model = _ask(prompt, SHORTLIST_SCHEMA, cfg, job_dir, report, req.take)
    short = []
    for p in data.get("picks") or []:
        x = by_key.get(_key(p.get("id")))
        if x is not None and x not in short:
            short.append(x)
    if not short:
        note = str(data.get("note") or "").strip()
        raise CompileError(f'No moment in the archive fits "{req.theme}"' + (f" ({note[:200]})" if note else "")
                           + ". Process videos with such moments first, or try a broader theme")
    short = short[:SHORTLIST]

    report(0.5, f"Cutting the best of {len(short)} moments…")
    transcripts: dict[str, Transcript] = {}
    blocks = []
    for x in short:
        t = transcripts.setdefault(x.job, load_json(Transcript, x.dir / "transcript.json"))
        blocks.append(moment_block(x, t))
    count = f"exactly {req.moments}" if req.moments else "4-6"
    rule = {"countdown": ' and make it a "countdown"', "montage": ' and make it a "montage"'}.get(req.format, "")
    prompt = CUT_PROMPT.format(
        theme=req.theme, channel=_channel_note(cfg), blocks="\n\n".join(blocks), min_s=TOTAL_MIN_S,
        max_s=TOTAL_MAX_S, count=count, format_rule=rule,
        title_style=cfg.channel.title_style or "short and catchy, max 60 characters, no hashtags",
        title_examples="; ".join(f'"{t}"' for t in cfg.channel.title_examples[:8]) or "(none)")
    data, model = _ask(prompt, CUT_SCHEMA, cfg, job_dir, report, req.take)
    fmt = req.format if req.format != "auto" else str(data.get("format") or "").lower().strip()
    fmt = fmt if fmt in ("countdown", "montage") else "montage"
    moments = build_moments(data.get("moments") or [], {x.key: x for x in short}, transcripts)
    moments = fit_total(moments, fmt)
    if len(moments) < 2 or total_s(moments) < TOTAL_MIN_S * 0.5:
        raise CompileError(f'Only {len(moments)} usable moment{"s" * (len(moments) != 1)} fit "{req.theme}" '
                           f"({total_s(moments):.0f} s): not enough for a compilation. Process more videos with "
                           "such moments, or try a broader theme")
    if fmt == "countdown":
        for i, m in enumerate(moments):
            m.label = f"#{len(moments) - i}"
    comp.plan = CompPlan(
        key=key, title=str(data.get("title") or req.theme).strip()[:100],
        hook_text=_plain(str(data.get("hook_text") or "")), description=str(data.get("description") or "").strip(),
        format=fmt, emotion=str(data.get("emotion") or "").lower().strip(), moments=moments, model=model, calls=2,
        candidates=len(cands), videos=videos)
    save(job_dir, comp)
    return describe(comp.plan)


def describe(plan: CompPlan, cached: bool = False) -> str:
    srcs = len({m.job for m in plan.moments})
    return (f"{len(plan.moments)} moments from {srcs} video{'s' * (srcs != 1)} · {total_s(plan.moments):.0f} s · "
            f"{plan.format} · from {plan.candidates} in the archive" + (" · cached" if cached else ""))


def _key(v) -> str:
    m = re.search(r"C\d+", str(v or ""))
    return m.group(0) if m else ""


def _plain(s: str) -> str:
    """On-screen text without emojis (the caption font has none)."""
    return " ".join(re.sub(r"[^\w\s'’!?.,:&$%#@-]", " ", s).split())[:60]


def lines_of(x: Candidate, t: Transcript) -> list[Sentence]:
    """The transcript lines a pick plays: inside its pieces (story) or its range (moment)."""
    spans = x.clip.pieces or [[x.clip.start, x.clip.end]]
    return [s for s in t.sentences if any(a - 0.2 <= (s.start + s.end) / 2 <= b for a, b in spans)]


def moment_block(x: Candidate, t: Transcript) -> str:
    ls = lines_of(x, t)
    rows = [f"[{s.id}] (at {s.start - ls[0].start:.1f}s) {s.text}" for s in ls]
    return f'### {x.key}: {x.clip.title} (video: "{x.video[:70]}")\n' + "\n".join(rows)


def build_moments(answers: list[dict], short: dict[str, Candidate], transcripts: dict[str, Transcript]
                  ) -> list[CompMoment]:
    """The cut answer -> validated moments in play order (bad lines, overlaps and odd lengths dropped)."""
    out: list[CompMoment] = []
    used: list[tuple[str, float, float]] = []
    for ans in answers:
        x = short.get(_key(ans.get("id")))
        if x is None:
            continue
        t = transcripts[x.job]
        allowed = lines_of(x, t)
        ids = [s.id for s in allowed]
        a_id, b_id = sel_mod._int(ans.get("first_id")), sel_mod._int(ans.get("last_id"))
        if a_id not in ids or b_id not in ids:
            continue
        ia, ib = sorted((ids.index(a_id), ids.index(b_id)))
        key = sel_mod._int(ans.get("key_id"))
        ki = next((i for i in range(ia, ib + 1) if allowed[i].id == key), ib)
        while True:
            pieces = _stretch(allowed[ia], allowed[ib], t, x.clip)
            if sum(q - p for p, q in pieces) <= MOMENT_MAX_S or ia == ib:
                break
            # too long: lose an end line, keeping the payoff; the one that saves more (dead air goes first)
            drop_a = allowed[ia + 1].start - allowed[ia].start if ia < ki else -1.0
            drop_b = allowed[ib].end - allowed[ib - 1].end if ib > ki else -1.0
            if max(drop_a, drop_b) < 0:
                break
            if drop_a >= drop_b:
                ia += 1
            else:
                ib -= 1
        first, last = allowed[ia], allowed[ib]
        a, b = pieces[0][0] if pieces else 0, pieces[-1][1] if pieces else 0
        dur = sum(q - p for p, q in pieces)
        if not pieces or not MOMENT_MIN_S <= dur <= MOMENT_MAX_S * 1.25:
            continue
        if any(j == x.job and min(b, e) - max(a, s) > 0.5 for j, s, e in used):
            continue
        used.append((x.job, a, b))
        ks = next((s for s in allowed[ia:ib + 1] if s.id == key), None)
        out.append(CompMoment(
            job=x.job, clip=x.clip.id, video=x.video, pieces=[[round(p, 3), round(q, 3)] for p, q in pieces],
            first_sentence=first.id, last_sentence=last.id, key_t=round(ks.end, 3) if ks else None,
            why=str(ans.get("why") or "").strip()[:200],
            text=" ".join(s.text for s in allowed[ia:ib + 1])))
    return out


def _stretch(first: Sentence, last: Sentence, t: Transcript, c: Clip) -> list[tuple[float, float]]:
    """Source seconds of the lines first..last: a little air before, the reaction after (up to the next line)."""
    a = first.start - LEAD_S
    if k := sel_mod.lead_trim(first):  # open on the first real word
        a = first.words[k].start - LEAD_S
    nxt = next((s.start for s in t.sentences if s.start > last.end - 0.01), None)
    b = last.end + TAIL_S if nxt is None else min(last.end + TAIL_S, max(last.end + 0.15, nxt - 0.05))
    return _within(a, b, c)


def _within(a: float, b: float, c: Clip) -> list[tuple[float, float]]:
    """[a, b] limited to what the pick's video file holds: its pieces (story) or its range plus a little air."""
    if c.pieces:
        out = []
        for k, (p, q) in enumerate(c.pieces):  # only the story's last piece has room after it (its reaction)
            lo, hi = max(a, p), min(b, q + (TAIL_S if k == len(c.pieces) - 1 else 0.0))
            if hi - lo > 0.3:
                out.append((lo, hi))
        return out
    lo, hi = max(a, c.start - 1.0), min(b, c.end + 1.0)
    return [(lo, hi)] if hi > lo else []


def total_s(moments: list[CompMoment]) -> float:
    return sum(q - p for m in moments for p, q in m.pieces)


def fit_total(moments: list[CompMoment], fmt: str) -> list[CompMoment]:
    """Too long for a Short: drop moments (a countdown loses its weakest, the first; a montage the longest middle
    one) until it fits."""
    moments = list(moments)
    while total_s(moments) > TOTAL_MAX_S and len(moments) > 2:
        if fmt == "countdown":
            moments.pop(0)
        else:
            k = max(range(1, len(moments) - 1), key=lambda i: total_s([moments[i]]))
            moments.pop(k)
    return moments


# ---------------------------------------------------------------- 2. assemble

def run_assemble(job_dir: Path, cfg: Config, *, report: Reporter | None = None) -> str:
    report = report or (lambda fraction=None, message=None: None)
    comp = load(job_dir)
    plan = comp.plan
    if plan is None:
        raise CompileError("No moments picked yet")
    if all((job_dir / f).exists() for f in (SOURCE, "meta.json", "transcript.json", "audio.wav", sel_mod.OUT)):
        return f"{len(plan.moments)} moments · cached"
    ws = cfg.workspace()
    metas = {m.job: load_json(VideoMeta, ws / m.job / "meta.json") for m in plan.moments}
    match_layout(job_dir, [ws / j for j in metas], cfg)
    height = 1080 if any(v.height >= 1080 for v in metas.values()) else max(v.height for v in metas.values())
    height -= height % 2
    width = round(height * 16 / 9 / 2) * 2
    fps = 60 if all(v.fps >= 50 for v in metas.values()) else 30

    parts = job_dir / PARTS_DIR
    parts.mkdir(exist_ok=True)
    files: list[Path] = []
    sentences: list[Sentence] = []
    chapters: list[Action] = []
    pieces: list[list[float]] = []
    beats: list[str] = []
    key_t = None
    base = 0.0
    language = "en"
    n = sum(len(m.pieces) for m in plan.moments)
    for i, m in enumerate(plan.moments):
        d = ws / m.job
        report(i / len(plan.moments), f"Moment {i + 1}/{len(plan.moments)}: {m.video[:50]}")
        src, shift, cover = _source_file(d, metas[m.job], m, cfg, report)
        t = load_json(Transcript, d / "transcript.json")
        language = t.language or language
        beat = "hook" if i == 0 else "payoff" if i == len(plan.moments) - 1 else "build"
        for k, (a, b) in enumerate(m.pieces):
            s0 = max(a - PAD_S, cover[0])               # source seconds where this part starts...
            s1 = min(b + PAD_S, cover[1])
            length = round((s1 - s0) * fps) / fps       # ...a whole number of frames long
            if length < 0.5:
                raise CompileError(f"The video of a moment from \"{m.video[:60]}\" is missing")
            out = parts / f"{len(files):02d}.mp4"
            _cut(src, s0 + shift, length, out, width, height, fps)
            files.append(out)
            if k == 0:
                chapters.append(Action(t=round(base + a - s0, 3), text=m.label))
            if m.key_t is not None and a <= m.key_t <= b + 0.01:
                key_t = round(base + min(m.key_t, b) - s0, 3)
            pieces.append([round(base + a - s0, 3), round(base + b - s0, 3)])
            beats.append(beat)
            sentences += _lines(t, a, b, base - s0, len(sentences))
            base = round(base + length, 6)
            report((i + (k + 1) / len(m.pieces)) / len(plan.moments) * 0.9, None)

    report(0.92, "Joining the moments…")
    listing = parts / "list.txt"
    listing.write_text("".join(f"file '{f.name}'\n" for f in files))
    tmp = job_dir / (SOURCE + ".tmp.mp4")
    ffmpeg.run(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(tmp)])
    tmp.replace(job_dir / SOURCE)
    shutil.rmtree(parts, ignore_errors=True)
    ffmpeg.extract_audio(job_dir / SOURCE, job_dir / "audio.wav")
    total = ffmpeg.duration(job_dir / SOURCE)

    meta = VideoMeta(id=job_dir.name, title=plan.title, duration=round(total, 3), width=width, height=height,
                     fps=float(fps), vcodec="h264", file=SOURCE, mode="full")
    save_json(meta, job_dir / "meta.json")
    save_json(Transcript(language=language, model="compilation", duration=round(total, 3), sentences=sentences),
              job_dir / "transcript.json")
    save_json(Selection(source="gemini", model=plan.model, calls=plan.calls, candidates=plan.candidates,
                        clips=[compilation_clip(plan, pieces, beats, chapters, key_t, sentences, cfg)]),
              job_dir / sel_mod.OUT)
    report(1.0, None)
    return f"{len(plan.moments)} moments joined · {total:.0f} s · {height}p{fps}"


def match_layout(job_dir: Path, srcs: list[Path], cfg: Config) -> None:
    """Moments that all come from videos with one layout (e.g. gameplay with the facecam on top) keep it; a mix
    follows faces ("track"), so a graphic in one video is never taken for another video's facecam."""
    looks = []
    for d in srcs:
        rc = with_job_layout(cfg, d).reframe.model_dump(mode="json")
        looks.append(({k: rc[k] for k in LAYOUT_KEYS}, load_job_options(d).get("video_type")))
    opts = load_job_options(job_dir)
    for k in (*LAYOUT_KEYS, "video_type"):
        opts.pop(k, None)
    if all(x == looks[0] for x in looks):
        opts.update(looks[0][0])
        if looks[0][1]:
            opts["video_type"] = looks[0][1]
    else:
        opts["screen_layout"] = "track"
    (job_dir / LAYOUT_FILE).write_text(json.dumps(opts, indent=1))


def _source_file(d: Path, meta: VideoMeta, m: CompMoment, cfg: Config, report: Reporter
                 ) -> tuple[Path, float, tuple[float, float]]:
    """The video file holding a moment: its pick's own clip file (fetched again into that project if it's gone).
    Returns (file, source->file time shift, source seconds the file covers)."""
    sel = load_json(Selection, d / sel_mod.OUT) if (d / sel_mod.OUT).exists() else Selection(source="", clips=[])
    c = next((x for x in sel.clips if x.id == m.clip), None)
    a, b = m.pieces[0][0], m.pieces[-1][1]
    if c is None or c.start - cfg.download.clip_pad_s > a or c.end + cfg.download.clip_pad_s < b:
        # the pick was re-picked away since: a clip of just this moment (that project's next run tidies it up)
        c = Clip(id="cmp" + hashlib.sha1(f"{a:.2f}-{b:.2f}".encode()).hexdigest()[:5], rank=0, start=a, end=b,
                 start_sentence=m.first_sentence, end_sentence=m.last_sentence, title="", hook="", reason="",
                 scores=ClipScores(hook=0, standalone=0, payoff=0, energy=0), score=0, text="")
    with job_lock(d):
        src, lc = sources.resolve(d, meta, c, cfg, report)
    shift = lc.start - c.start
    e = sources.load_index(d).clips.get(c.id)
    if e and src.name == e.file:
        cover = (e.offset, e.offset + e.duration)
    else:  # the full download
        cover = (0.0, meta.duration)
    return src, shift, cover


def _cut(src: Path, at: float, length: float, dst: Path, w: int, h: int, fps: int) -> None:
    """One part, re-encoded to the compilation's size, frame rate and loudness, exactly `length` seconds long."""
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
          f"setsar=1,fps={fps},format=yuv420p")
    af = f"{LOUDNESS},aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad"
    ffmpeg.run(["-ss", f"{max(0.0, at):.3f}", "-i", str(src), "-t", f"{length:.4f}", "-map", "0:v:0", "-map", "0:a:0",
                "-vf", vf, "-af", af, "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-g", str(fps),
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-video_track_timescale", "90000", str(dst)])


def _lines(t: Transcript, a: float, b: float, offset: float, first_id: int) -> list[Sentence]:
    """The words spoken inside [a, b] (source seconds), moved to the compilation's timeline (+offset)."""
    out = []
    for s in t.sentences:
        if s.end < a or s.start > b:
            continue
        ws = [Word(text=w.text, start=round(w.start + offset, 3), end=round(w.end + offset, 3), prob=w.prob)
              for w in s.words if a <= (w.start + w.end) / 2 <= b]
        if not ws:
            continue
        text = s.text if len(ws) == len(s.words) else " ".join(w.text for w in ws)
        out.append(Sentence(id=first_id + len(out), start=ws[0].start, end=ws[-1].end, text=text, words=ws))
    return out


def compilation_clip(plan: CompPlan, pieces: list[list[float]], beats: list[str], chapters: list[Action],
                     key_t: float | None, sentences: list[Sentence], cfg: Config) -> Clip:
    from .story import story_id

    srcs = len({m.job for m in plan.moments})
    tags = [h for h in cfg.channel.hashtags if h.startswith("#")]
    return Clip(
        id=story_id(pieces), rank=1, start=pieces[0][0], end=pieces[-1][1],
        start_sentence=sentences[0].id if sentences else 0, end_sentence=sentences[-1].id if sentences else 0,
        title=plan.title, hook=sentences[0].text if sentences else "",
        reason=f"{len(plan.moments)} moments from {srcs} video{'s' * (srcs != 1)}: " +
               "; ".join(m.video[:40] for m in plan.moments),
        scores=ClipScores(hook=7, standalone=7, payoff=7, energy=7), score=7.0,
        text=" ".join(s.text for s in sentences), hook_text=plan.hook_text, show_hook=bool(plan.hook_text),
        description=plan.description, hashtags=tags, mode="story", pieces=pieces, beats=beats, key_t=key_t,
        emotion=plan.emotion, chapters=chapters,
    )
