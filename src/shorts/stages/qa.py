"""Quality check of every finished preview -> qa.json. Looks at the rendered video itself, the way a viewer sees it:

  length     outside the format's limits                          -> fail
  captions   the source's own captions still show under ours      -> fail
  face_cut   a big face is cut by the edge much of the time       -> warn
  empty      black or nearly plain picture for more than a second -> warn
  blurry     most of the picture is motion blur                   -> warn
  slow_start nobody speaks in the first second                    -> warn
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

from common import ffmpeg
from common.progress import Reporter

from ..config import Config, with_job_layout
from ..models import Clip, Selection, Transcript, load_json
from . import mix, pacing, render, script
from .select import OUT as SELECTION

FILE = "qa.json"
VERSION = 1
FPS = 2.0
FAILS = ("length", "captions")


def finished_s(job_dir: Path, c: Clip) -> float:
    """Real length of the finished short: pauses cut, replay added (the clip's range can be minutes longer)."""
    keep, flash = pacing.load_edits(job_dir, c)
    fx = pacing.load_fx(job_dir, c) or {}
    if keep is None and c.pieces:
        keep = pacing.story_keep(c, None)
    extra = (fx["replay"][1] - fx["replay"][0]) / (fx.get("replay_speed") or 0.5) if fx.get("replay") else 0.0
    return round(pacing.kept_duration(keep, c.duration) + (flash[1] - flash[0] if flash else 0.0) + extra, 1)


def load(job_dir: Path) -> dict:
    try:
        return json.loads((job_dir / FILE).read_text())
    except (OSError, ValueError):
        return {}


def run(job_dir: Path, cfg: Config, *, report: Reporter) -> str:
    cfg0, cfg = cfg, with_job_layout(cfg, job_dir)
    sel = load_json(Selection, job_dir / SELECTION)
    old, out = load(job_dir), {}
    t = load_json(Transcript, job_dir / "transcript.json")
    det = tdet = None
    for i, c in enumerate(sel.clips):
        f = job_dir / render.CLIPS_DIR / render.clip_file(job_dir, c, cfg0)
        if not f.exists():
            continue
        if (hit := old.get(c.id)) and hit.get("file") == f.name and hit.get("v") == VERSION:
            out[c.id] = hit
            continue
        if det is None:
            from .reframe import _detector, _text_detector
            det = _detector(cfg.reframe)
            try:
                tdet = _text_detector()
            except Exception:  # noqa: BLE001  (no model: that check is skipped)
                tdet = None
        report(i / len(sel.clips), f"Checking quality {i + 1}/{len(sel.clips)}")
        issues = check(f, c, finished_s(job_dir, c), det, tdet, first_word(job_dir, t, c))
        out[c.id] = {"file": f.name, "v": VERSION, **verdict(issues)}
    (job_dir / FILE).write_text(json.dumps(out, indent=1))
    n = {v: sum(x["verdict"] == v for x in out.values()) for v in ("ok", "warn", "fail")}
    return f"quality: {n['ok']} good, {n['warn']} with warnings, {n['fail']} failed"


def verdict(issues: list[dict]) -> dict:
    codes = {x["code"] for x in issues}
    return {"verdict": "fail" if codes & set(FAILS) else "warn" if codes else "ok", "issues": issues}


def first_word(job_dir: Path, t: Transcript, c: Clip) -> float | None:
    keep, _ = pacing.load_edits(job_dir, c)
    ws = [w.start - c.start for s in mix.view(t, c).sentences if s.end > c.start and s.start < c.end for w in s.words
          if w.start >= c.start - 0.05]
    return pacing.remap(max(0.0, min(ws)), keep) if ws else None


def frames(f: Path, w: int, h: int):
    p = subprocess.Popen([ffmpeg.require("ffmpeg"), "-nostdin", "-loglevel", "error", "-i", str(f), "-an", "-vf",
                          f"fps={FPS},scale={w}:{h}", "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        while len(buf := p.stdout.read(w * h * 3)) == w * h * 3:
            yield np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    finally:
        p.stdout.close()
        p.wait()


def check(f: Path, c: Clip, seconds: float, det, tdet, first: float | None) -> list[dict]:
    import cv2
    from .reframe import detect_text

    w, h = (960, 540) if c.landscape else (540, 960)
    det.setInputSize((w, h))
    n = cut = faces_n = empty = blurry = texts = text_n = 0
    for i, fr in enumerate(frames(f, w, h)):
        n += 1
        g = cv2.cvtColor(cv2.resize(fr, (w // 3, h // 3), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        empty += g.std() < 9
        blurry += cv2.Laplacian(g, cv2.CV_64F).var() < 40 and g.std() > 20
        _, fs = det.detect(fr)
        big = [x for x in (fs if fs is not None else []) if x[3] > 0.13 * h and x[-1] > 0.75]
        if big:
            faces_n += 1
            x = max(big, key=lambda b: b[2] * b[3])
            cut += x[0] < -0.12 * x[2] or x[0] + x[2] > w + 0.12 * x[2]
        if tdet is not None and i % 4 == 0 and not c.landscape:
            text_n += 1
            # captions sit low and wide; ours never go below 78 %, the watermark sits at 69 %
            texts += any(b[1] > 0.8 and b[2] - b[0] > 0.3 for b in detect_text(tdet, fr, 0.015))
    return issues(c, seconds, first, n, faces_n, cut, empty, blurry, texts, text_n)


def issues(c: Clip, seconds, first, n, faces_n, cut, empty, blurry, texts, text_n) -> list[dict]:
    out = []
    add = lambda code, msg: out.append({"code": code, "message": msg})  # noqa: E731
    lo, hi = script.LENGTHS["long" if c.landscape else "short"]
    # a script is measured before its pauses are cut, so the finished video may be a little shorter
    if c.format and not lo * 0.8 <= seconds <= hi + 0.5:
        add("length", f"It is {seconds:.0f} s long; it should be {lo:.0f}-{hi:.0f} s")
    if text_n and texts / text_n >= 0.3:
        add("captions", "The original video's own captions still show at the bottom")
    if faces_n >= 4 and cut / faces_n >= 0.15:
        add("face_cut", f"A face is cut off by the edge {cut / faces_n:.0%} of the time")
    if empty >= FPS * 1.5:
        add("empty", f"The picture is nearly empty for {empty / FPS:.0f} s")
    if n and blurry / n >= 0.5:
        add("blurry", "Most of it is shaky or blurry footage")
    if first is not None and first > 1.0:
        add("slow_start", f"Nobody speaks for the first {first:.1f} s")
    return out
