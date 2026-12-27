"""Mix shorts: one short made of the best moments from all over the video ("Speed's 5 craziest moments in Japan").

A story short stays inside one incident, so the place and the people rarely change. A mix takes 4-6 different
incidents, a few seconds of each, and counts them on screen (#1, #2, ...).

Timeline. Every other clip is a range of the source video. A mix is not: it has its own timeline that starts at 0
and plays `segments` ([source start, source end], in playing order) back to back. Its video file is those segments
joined (build_video), so framing, rendering, export and the editor treat it like any clip. Only what is looked up in
the source by time has to be moved onto that timeline first: the transcript (view) and the loudness (clip_audio).

The moments come from the stories already condensed (story.py), so a mix costs one extra text call per video.
Moments are numbered and named: nothing suggests that one led to the next.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from ..config import Config
from ..models import Action, Clip, ClipScores, Sentence, Transcript, VideoMeta, Word
from common import ffmpeg
from common.progress import Reporter

MIN_MOMENTS = 4
MAX_MOMENTS = 6
TARGET_MOMENTS = 5
MOMENT_MIN_S = 2.0
MOMENT_MAX_S = 10.0
MIN_S, MAX_S = 18.0, 55.0
MAX_SHARED = 0.5         # two mixes may share at most this part of their moments
LABEL_CHARS = 26
LAND_S = 0.6             # kept after a moment's last word, when nobody speaks
FETCH_GAP_S = 60.0       # segments closer than this are downloaded together

PROMPT = """Video: "{title}"{by}
{about}{channel}Below are {n} moments from different parts of this video (M1 to M{n}). Each line is: [id] (seconds long) text

{blocks}

STEP 1, "bits": for EVERY moment M1 to M{n}, exactly one entry: the single funniest or craziest bit of it that works
WITHOUT its build-up.
- first_id and last_id: 1-4 lines next to each other in that moment's list, together {mmin}-{mmax} seconds. Not the whole
  moment.
- label: what happens in that bit, 2-4 words, max 20 characters ("HUGS A CRYING FAN"). Only what the lines really show.
- score 0-10: how hard it hits a stranger who sees only this bit.

STEP 2, "mixes": exactly {count} "mix" shorts. Each plays {lo}-{hi} DIFFERENT bits back to back, numbered on screen.
- The first mix is the best of the whole video ("Speed's 5 craziest moments in Japan").
- Any other mix has its own theme that is really true of every bit in it ("Every time Speed got humbled").
- moments: the codes in playing order, {lo}-{hi} different ones, like ["M4", "M9", "M1", "M7", "M2"]. The first stops
  the scroll within a second, the best one comes last. Neighbours differ in place, people or energy.
- title: {title_style}
  Examples of titles this channel uses: {title_examples}
  It is about the whole mix, not about one bit of it. Never promise something the bits don't show.
- hook_text: the theme on screen for the first seconds, max 6 words
- emotion: one of funny, chaos, savage, wholesome, hype, shock, sad
- scores 0-10: hook (first 2 s), standalone (understandable cold), payoff (is the last bit the best), energy
- description: one sentence for the upload, no hashtags
"""

_S, _I = {"type": "STRING"}, {"type": "INTEGER"}
SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "bits": {"type": "ARRAY", "items": {
            "type": "OBJECT",
            "properties": {"moment": _S, "first_id": _I, "last_id": _I, "label": _S, "score": _I},
            "required": ["moment", "first_id", "last_id", "label", "score"]}},
        "mixes": {"type": "ARRAY", "items": {
            "type": "OBJECT",
            "properties": {
                "theme": _S, "moments": {"type": "ARRAY", "items": _S}, "title": _S, "hook_text": _S, "emotion": _S,
                "description": _S, "hook_score": _I, "standalone_score": _I, "payoff_score": _I, "energy_score": _I},
            "required": ["theme", "moments", "title", "hook_text", "hook_score", "standalone_score", "payoff_score",
                         "energy_score"]}},
    },
    "required": ["bits", "mixes"],
}


# ---------------------------------------------------------------- picking

def select_mixes(stories: list[Clip], ss: list[Sentence], meta: VideoMeta, cfg: Config, ask, by: str = "",
                 about: str = "", channel: str = "") -> list[Clip]:
    """Mixes made of these stories' lines. ask(prompt, schema) -> the model's answer."""
    count = cfg.select.mix_max
    if count <= 0 or len(stories) < MIN_MOMENTS:
        return []
    moments = {f"M{k}": kept_lines(c, ss) for k, c in enumerate(stories, 1)}
    blocks = [f"### {n}: {c.title} — {c.reason}\n"
              + "\n".join(f"[{s.id}] ({s.end - s.start:.1f}s) {s.text}" for s in moments[n])
              for n, c in zip(moments, stories)]
    data = ask(PROMPT.format(
        title=meta.title, by=by, about=about, channel=channel, n=len(stories), blocks="\n\n".join(blocks), count=count,
        lo=MIN_MOMENTS, hi=MAX_MOMENTS, mmin=4, mmax=8,
        title_style=cfg.channel.title_style or "short and catchy, max 60 characters, no hashtags",
        title_examples="; ".join(f'"{x}"' for x in cfg.channel.title_examples[:8]) or "(none)"), SCHEMA)
    bits = usable_bits(data.get("bits") or [], moments, ss, meta.duration)
    out: list[Clip] = []
    for k, m in enumerate(data.get("mixes") or []):
        c = build_mix(m, bits, cfg, fill=k == 0)
        if c is not None and not any(shared(c, x) > MAX_SHARED for x in out):
            out.append(c)
    return out[:count]


def kept_lines(c: Clip, ss: list[Sentence]) -> list[Sentence]:
    return [s for s in ss if any(a <= (s.start + s.end) / 2 <= b or a - 0.1 <= s.start < b for a, b in c.pieces)]


@dataclass
class Bit:
    """The few seconds of one moment that go into a mix."""
    label: str
    spans: list[tuple[float, float]]   # source seconds
    text: str
    score: float

    @property
    def seconds(self) -> float:
        return sum(b - a for a, b in self.spans)


def _code(x) -> str:
    m = re.search(r"M\d+", str(x or "").upper())
    return m.group(0) if m else ""


def usable_bits(raw: list[dict], moments: dict[str, list[Sentence]], ss: list[Sentence],
                duration: float) -> dict[str, Bit]:
    from . import select as sel_mod, story

    out: dict[str, Bit] = {}
    for x in raw:
        a, b = sel_mod._int(x.get("first_id")), sel_mod._int(x.get("last_id"))
        if a is None or b is None:
            continue
        a, b = min(a, b), max(a, b)
        # models name a moment by its code, its title or a mix of both: its lines say which one it is
        name = max(moments, key=lambda n: sum(a <= s.id <= b for s in moments[n]))
        if name in out:
            continue
        lines = [s for s in moments[name] if a <= s.id <= b]
        while len(lines) > 1 and sum(map(story.spoken_s, lines)) > MOMENT_MAX_S:
            lines = lines[1:]                                       # too long: the end is where it lands
        if not lines:
            continue
        bit = Bit(_label(x.get("label")), _spans(lines, ss, duration), " ".join(s.text for s in lines),
                  sel_mod._clamp(x.get("score")))
        if MOMENT_MIN_S <= bit.seconds <= MOMENT_MAX_S * 1.3:
            out[name] = bit
    return out


def build_mix(m: dict, bits: dict[str, Bit], cfg: Config, fill: bool = False) -> Clip | None:
    """One answer -> a Clip on its own timeline, or None when too little of it is usable. fill: this is the "best of
    the video" mix, so when the model named too few moments the best remaining ones may join (in front: the last
    one stays the finale). A themed mix is never filled: the theme might not be true of them."""
    from . import select as sel_mod

    names: list[str] = []
    for x in m.get("moments") or []:
        if (n := _code(x)) in bits and n not in names:
            names.append(n)
    if fill and len(names) < TARGET_MOMENTS:
        rest = sorted((n for n in bits if n not in names), key=lambda n: -bits[n].score)
        at = max(0, len(names) - 1)
        names[at:at] = rest[:TARGET_MOMENTS - len(names)]
    names = names[-MAX_MOMENTS:]
    while len(names) > MIN_MOMENTS and sum(bits[n].seconds for n in names) > MAX_S:
        names.pop(len(names) // 2)                                  # never the opening or the finale
    picked = [(bits[n].label, bits[n].spans, bits[n].text) for n in names]
    total = sum(_len(sp) for _, sp, _ in picked)
    if len(picked) < MIN_MOMENTS or not MIN_S <= total <= MAX_S * 1.1:
        return None

    segments, pieces, beats, actions, t = [], [], [], [], 0.0
    for k, (label, spans, _) in enumerate(picked, 1):
        actions.append(Action(t=round(t + 0.05, 3), text=f"#{k} {label}".strip()))
        for a, b in spans:
            segments.append([round(a, 3), round(b, 3)])
            pieces.append([round(t, 3), round(t + b - a, 3)])
            beats.append(f"moment {k}")                             # a new beat = flash + whoosh
            t += b - a
    n = len(picked)
    title = mix_title(m, n)
    scores = ClipScores(**{k: sel_mod._clamp(m.get(f"{k}_score")) for k in ("hook", "standalone", "payoff", "energy")})
    key = ";".join(f"{a:.2f}-{b:.2f}" for a, b in segments)
    hook = str(m.get("hook_text") or m.get("theme") or "").strip()
    return Clip(
        id=hashlib.sha1(f"mix:{key}".encode()).hexdigest()[:8], rank=0, start=0.0, end=round(t, 3),
        start_sentence=0, end_sentence=10 ** 9, title=title, hook=picked[0][2],
        reason=f"{n} moments: " + ", ".join(lb.capitalize() for lb, *_ in picked if lb),
        scores=scores, score=scores.overall(), text=" ".join(x for *_, x in picked), hook_text=hook,
        show_hook=bool(hook), description=str(m.get("description") or "").strip(),
        hashtags=[h for h in cfg.channel.hashtags if h.startswith("#")], mode="mix", segments=segments, pieces=pieces,
        beats=beats, actions=actions, emotion=str(m.get("emotion") or "").lower().strip())


def mix_title(m: dict, n: int) -> str:
    """The title, with its count of moments corrected ("5 craziest moments" when 4 were usable)."""
    title = str(m.get("title") or m.get("theme") or "").strip()[:100]
    return re.sub(r"(?<![\d$€£#.,])\d{1,2}(?=\s+(?:\w+\s+){0,3}(?:moments?|times|things|reasons|fails)\b)", str(n), title,
                  count=1, flags=re.I)


def _spans(lines: list[Sentence], ss: list[Sentence], duration: float) -> list[tuple[float, float]]:
    from . import story
    starts = {s.id: nxt.start for s, nxt in zip(ss, ss[1:])}
    ends = {nxt.id: s.end for s, nxt in zip(ss, ss[1:])}
    out: list[tuple[float, float, str]] = []
    for k, s in enumerate(lines):  # a little air, but never into the words before or after
        a = min(s.start, max(0.0, s.start - story.PIECE_LEAD_S, ends.get(s.id, 0.0)))
        tail = LAND_S if k == len(lines) - 1 else story.PIECE_TAIL_S
        b = max(s.end, min(duration or 1e9, s.end + tail, starts.get(s.id, 1e9) - 0.05))
        if out and a - out[-1][1] < story.MERGE_GAP_S:
            out[-1] = (out[-1][0], max(b, out[-1][1]), "")
        else:
            out.append((a, b, ""))
    return [(a, b) for a, b, _ in story.cut_holds(out, [w for s in lines for w in s.words])]


def _len(spans) -> float:
    return sum(b - a for a, b in spans)


def _label(x) -> str:
    """Whole words only, up to LABEL_CHARS."""
    out = ""
    for w in str(x or "").replace("*", " ").replace("#", " ").upper().split():
        if len(out) + len(w) + 1 > LABEL_CHARS:
            break
        out = f"{out} {w}".strip()
    return out


def shared(x: Clip, y: Clip) -> float:
    """Part of the shorter mix's footage that is also in the other one."""
    both = sum(max(0.0, min(b, d) - max(a, c)) for a, b in x.segments for c, d in y.segments)
    return both / max(0.1, min(x.duration, y.duration))


# ---------------------------------------------------------------- the mix's own timeline

def view(t: Transcript, c: Clip) -> Transcript:
    """The transcript on the clip's timeline: unchanged for a normal clip, the segments' words for a mix."""
    if not c.segments:
        return t
    out: list[Sentence] = []
    at = 0.0
    for a, b in c.segments:
        for s in t.sentences:
            if s.end <= a or s.start >= b:
                continue
            ws = [Word(text=w.text, start=max(0.0, w.start - a) + at, end=min(b, w.end) - a + at, prob=w.prob)
                  for w in s.words if a <= (w.start + w.end) / 2 <= b]
            if ws:
                out.append(Sentence(id=len(out), start=ws[0].start, end=ws[-1].end,
                                    text=" ".join(w.text.strip() for w in ws), words=ws))
        at += b - a
    return t.model_copy(update={"sentences": out})


def clip_audio(job_dir: Path, c: Clip):
    """The clip's loudness (pacing.ClipAudio), on its own timeline."""
    import numpy as np
    from .pacing import ClipAudio

    wav = job_dir / "audio.wav"
    if not c.segments:
        return ClipAudio(wav, c.start, c.duration)
    parts = [ClipAudio(wav, a, b - a) for a, b in c.segments]
    whole = parts[0]
    whole.x = np.concatenate([p.x for p in parts])
    return whole


def join_frames(c: Clip, fps: float) -> set[int]:
    """Frames where the next segment starts: always a camera cut, however alike the pictures are."""
    out, at = set(), 0.0
    for a, b in c.segments[:-1]:
        at += b - a
        out.add(round(at * fps))
    return out


# ---------------------------------------------------------------- its video file

def build_video(job_dir: Path, meta: VideoMeta, cfg: Config, c: Clip, idx, full: Path | None, fetcher,
                report: Reporter):
    """Join the segments into sources/<id>.mkv. Footage comes from the full download, else from the clip files
    already here (the stories the moments came from), else it is downloaded."""
    from . import sources as src_mod

    sdir = src_mod.sources_dir(job_dir)
    temp: list[Path] = []
    inputs: list[tuple[Path, float]] = []   # (file, where the segment starts in it)
    have = [(sdir / e.file, e.offset, e.offset + e.duration) for k, e in idx.clips.items()
            if e.how != "mix" and k != c.id and (e.aligned or e.how == "cut") and (sdir / e.file).exists()]
    try:
        for k, (a, b) in enumerate(c.segments):
            if full:
                inputs.append((full, a))
                continue
            hit = next(((p, lo) for p, lo, hi in have if lo <= a and b <= hi), None)
            if hit is None:
                end = b                       # the same moment's next segments come along
                for a2, b2 in c.segments[k + 1:]:
                    if not 0 <= a2 - end < FETCH_GAP_S:
                        break
                    end = b2
                pad = cfg.download.clip_pad_s
                # 2 s wider than needed: long enough to be recognised by its sound
                part = Clip(**{**c.model_dump(), "id": f"{c.id}_{k}", "segments": [], "pieces": [], "beats": [],
                               "start": max(0.0, a - 2), "end": end + 2})
                report(None, f"Downloading a moment of \"{c.title[:40]}\"…")
                e = fetcher.fetch(job_dir, part, max(0.0, a - 2 - pad), end + 2 + pad, idx)
                temp.append(sdir / e.file)
                have.append((sdir / e.file, e.offset, e.offset + e.duration))
                hit = (sdir / e.file, e.offset)
                if a < e.offset or end > e.offset + e.duration:
                    raise src_mod.SourceError(f"Couldn't fetch the video of one moment of \"{c.title}\"")
            inputs.append((hit[0], a - hit[1]))
        dst = sdir / f"{c.id}.mkv"
        tmp = dst.with_name(dst.stem + ".tmp.mkv")
        # one segment at a time (all of them in one ffmpeg took over 1 GB of memory), then joined without re-encoding
        grid = frame_grid(c, meta.fps)
        lst = sdir / f"{c.id}.tmp.txt"
        temp.append(lst)
        rows = []
        for k, ((p, start), (f0, f1)) in enumerate(zip(inputs, grid)):
            seg = sdir / f"{c.id}.{k}.tmp.mkv"
            temp.append(seg)
            ffmpeg.run([*segment_args(p, start, f0, f1, meta), str(seg)])
            rows.append(f"file '{seg.name}'\nduration {(f1 - f0) / meta.fps:.6f}\n")
        lst.write_text("".join(rows))
        ffmpeg.run(["-f", "concat", "-safe", "0", "-i", str(lst), "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", str(tmp)])
        dur = ffmpeg.duration(tmp)
        if abs(dur - c.duration) > 0.25:
            tmp.unlink(missing_ok=True)
            raise src_mod.SourceError(f"The joined video of \"{c.title}\" is {dur:.1f} s, expected {c.duration:.1f} s")
        tmp.replace(dst)
        return src_mod.SourceEntry(file=dst.name, offset=0.0, duration=round(max(dur, c.duration), 4), how="mix")
    finally:
        for p in temp:
            p.unlink(missing_ok=True)


def frame_grid(c: Clip, fps: float) -> list[tuple[int, int]]:
    """First and end frame of each segment in the joined video. Sound is cut on the same grid, so sound and picture
    can't drift apart over many joins."""
    out, at = [], 0.0
    for a, b in c.segments:
        out.append((round(at * fps), round((at + b - a) * fps)))
        at += b - a
    return out


def segment_args(src: Path, start: float, f0: int, f1: int, meta: VideoMeta) -> list[str]:
    fps, n = meta.fps, f1 - f0
    samples = round(f1 / fps * 48000) - round(f0 / fps * 48000)
    return ["-ss", f"{max(0.0, start):.3f}", "-t", f"{n / fps + 0.5:.3f}", "-i", str(src), "-filter_complex",
            f"[0:v:0]setpts=PTS-STARTPTS,fps={fps},scale={meta.width}:{meta.height},setsar=1,format=yuv420p,"
            f"tpad=stop=-1:stop_mode=clone,trim=end_frame={n},settb=1/90000,setpts=N/{fps}/TB[v];"
            f"[0:a:0]aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo,apad,atrim=end_sample={samples},"
            "asetpts=N/SR/TB[a]",
            "-map", "[v]", "-map", "[a]", "-fps_mode", "passthrough", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "16", "-bf", "0", "-g", str(max(1, round(fps))),
            "-c:a", "flac"]   # not aac: its 21 ms lead-in would shift the picture by a frame
