"""Stage 4: decide where the 9:16 window goes, shot by shot -> reframe/<clip_id>.json.

One streaming pass over each clip at low resolution:
  * camera cuts are found from how much a 64x36 thumbnail changes between frames (pixels + layout;
    colour histograms miss cuts between two angles of the same scene);
  * faces are detected (OpenCV YuNet) ~6x per second and on the first frame of every shot.
Each shot then gets ONE mode, so the framing never flickers mid-shot:
  TRACK   one face dominates, or the whole group fits in a 9:16 window -> follow it (smoothed)
  FIT     faces spread wider than 9:16 -> whole frame over a blurred copy of itself
  CENTER  no reliable face -> centre crop
  SPLIT   a facecam box over gameplay / a screen (found as a rectangle whose border edges stay put while
          the content moves). Drawn per reframe.screen_layout: "pip" = the gameplay fills the frame and the
          cam sits in a top corner; "split" = cam panel on top, the screen underneath
  DUO     two people who don't fit one 9:16 window, or a side-by-side split screen (reframe.two_person:
          "stack") -> two equal panels, the left person on top, each a locked crop on the head and shoulders
At a cut the crop jumps (that's what a cut looks like); within a shot it is locked when the
subject barely moves, otherwise smoothed and speed-limited.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import urllib.request
from pathlib import Path

import numpy as np

from common.paths import MODELS_DIR

from ..config import Config, ReframeCfg, with_job_layout
from ..models import Clip, FaceSample, ReframePlan, Selection, Shot, TextSample, VideoMeta, load_json, save_json
from common.progress import Reporter
from common.ffmpeg import require
from .mix import join_frames
from .select import OUT as SELECTION

REFRAME_DIR = "reframe"
VERSION = 9
MODEL = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
MODEL_URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
             "face_detection_yunet/face_detection_yunet_2023mar.onnx")
MODEL_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
TEXT_MODEL = MODELS_DIR / "text_detection_en_ppocrv3_2023may.onnx"
TEXT_MODEL_URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
                  "text_detection_ppocr/text_detection_en_ppocrv3_2023may.onnx")
TEXT_MODEL_SHA256 = "03f550c6b406fda8bf54bd8327815f6c7e2edd98cea02348c93d879254366587"
TEXT_INPUT = (640, 352)   # the detector wants multiples of 32


def plan_path(job_dir: Path, clip: Clip) -> Path:
    return job_dir / REFRAME_DIR / f"{clip.id}.json"


def plan_key(clip: Clip, rc: ReframeCfg) -> str:
    analysis = rc.model_dump(exclude=rc.RENDER_ONLY)
    analysis["screen_layout"] = rc.screen_layout != "track"  # pip and split need the same analysis
    raw = json.dumps([VERSION, round(clip.start, 3), round(clip.end, 3), analysis], sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def crop_width(src_w: int, src_h: int) -> float:
    """Width of the full-height 9:16 window, as a fraction of the frame width."""
    return min(1.0, src_h * 9 / 16 / src_w)


def run(job_dir: Path, meta: VideoMeta, cfg: Config, *, report: Reporter | None = None) -> str:
    report = report or (lambda fraction=None, message=None: None)
    out_dir = job_dir / REFRAME_DIR
    out_dir.mkdir(exist_ok=True)
    sel = load_json(Selection, job_dir / SELECTION)
    cfg = with_job_layout(cfg, job_dir)
    rc = cfg.reframe
    if not rc.enabled:
        for f in out_dir.glob("*.json"):
            f.unlink()
        return "Disabled: centre crop"

    wanted, todo = set(), []
    for c in sel.clips:
        p = plan_path(job_dir, c)
        wanted.add(p.name)
        if not (p.exists() and load_json(ReframePlan, p).key == plan_key(c, rc)):
            todo.append(c)
    for f in out_dir.iterdir():
        if f.name not in wanted and f.suffix == ".json":
            f.unlink()

    if todo:
        det = _detector(rc)
        tdet = None
        if rc.detect_text:
            try:
                tdet = _text_detector()
            except Exception as e:  # noqa: BLE001  (no model / no network: captions just won't dodge text)
                report(None, f"Text detection unavailable ({type(e).__name__}: {e}); captions may cover on-screen text")
        total = sum(c.duration for c in todo)
        done = 0.0
        for i, c in enumerate(todo):
            def prog(frac: float, c=c, i=i) -> None:
                report((done + frac * c.duration) / total, f"Clip {i + 1}/{len(todo)}: tracking faces…")
            plan = _analyze_clip(job_dir, meta, cfg, c, rc, det, prog, tdet)
            save_json(plan, plan_path(job_dir, c))
            done += c.duration

    # 2nd pass: clips that found no cam, when the video's other clips did (a stream's cam stays put)
    if rc.screen_layout != "track":
        plans = {c.id: load_json(ReframePlan, plan_path(job_dir, c)) for c in sel.clips}
        hints: list[list[float]] = []
        for pl in plans.values():
            for s in pl.shots:
                for b in s.cams:
                    if not any(_iou(b, h) > 0.6 for h in hints):
                        hints.append(b)
        retry = [c for c in sel.clips if hints and plans[c.id].cam_hints != hints
                 and not any(s.mode == "split" for s in plans[c.id].shots)]
        if retry:
            det = _detector(rc)
            for i, c in enumerate(retry):
                report(None, f"Clip {i + 1}/{len(retry)} without a cam: trying the video's facecam…")
                plan = _analyze_clip(job_dir, meta, cfg, c, rc, det, lambda _f: None, None, hints)
                plan.texts = plans[c.id].texts  # unchanged; text detection is the slow part
                save_json(plan, plan_path(job_dir, c))
            todo = todo or retry

    counts = {"track": 0, "fit": 0, "center": 0, "split": 0, "duo": 0}
    for c in sel.clips:
        for s in load_json(ReframePlan, plan_path(job_dir, c)).shots:
            counts[s.mode] = counts.get(s.mode, 0) + 1
    n = sum(counts.values())
    split = (f", {counts['split']} facecam {'corner cam' if rc.screen_layout == 'pip' else 'split'}"
             if counts["split"] else "") + (f", {counts['duo']} two-person" if counts["duo"] else "")
    with_text = sum(1 for c in sel.clips if any(t.boxes for t in load_json(ReframePlan, plan_path(job_dir, c)).texts))
    text = f" · on-screen text in {with_text} clip{'s' * (with_text != 1)}" if with_text else ""
    return (f"{len(sel.clips)} clips · {n} shots: {counts['track']} tracked, {counts['fit']} fit, "
            f"{counts['center']} centre{split}{text}" + ("" if todo else " · cached"))


# ---------------------------------------------------------------- analysis (I/O)

def _analyze_clip(job_dir: Path, meta: VideoMeta, cfg: Config, c: Clip, rc: ReframeCfg, det, on_progress,
                  text_det=None, cam_hints=None) -> ReframePlan:
    """analyze() on the clip's own video file; the plan is keyed by the clip's real range."""
    from . import sources

    src, lc = sources.resolve(job_dir, meta, c, cfg)
    plan = analyze(src, lc, meta, rc, det, on_progress, text_det, cam_hints)
    plan.key = plan_key(c, rc)
    return plan


def ensure_model() -> Path:
    return _ensure(MODEL, MODEL_URL, MODEL_SHA256, "face")


def ensure_text_model() -> Path:
    return _ensure(TEXT_MODEL, TEXT_MODEL_URL, TEXT_MODEL_SHA256, "text")


def _ensure(path: Path, url: str, sha256: str, what: str) -> Path:
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    with urllib.request.urlopen(url, timeout=60) as r:
        tmp.write_bytes(r.read())
    if hashlib.sha256(tmp.read_bytes()).hexdigest() != sha256:
        tmp.unlink()
        raise RuntimeError(f"Downloaded {what} model failed its checksum")
    tmp.replace(path)
    return path


def _text_detector():
    os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
    import cv2

    m = cv2.dnn_TextDetectionModel_DB(str(ensure_text_model()))
    m.setBinaryThreshold(0.3)
    m.setPolygonThreshold(0.5)
    m.setMaxCandidates(200)
    m.setUnclipRatio(2.0)
    m.setInputParams(1.0 / 255.0, TEXT_INPUT, (122.67891434, 116.66876762, 104.00698793), False)
    return m


def detect_text(model, frame: np.ndarray, min_h: float = 0.025) -> list[list[float]]:
    """Axis-aligned boxes of text in the frame, as fractions; tiny ones (watermarks, UI) are ignored."""
    import cv2

    img = cv2.resize(frame, TEXT_INPUT, interpolation=cv2.INTER_AREA)
    quads, _ = model.detect(img)
    out = []
    for q in quads or []:
        q = np.asarray(q, dtype=float)
        x0, y0 = q[:, 0].min() / TEXT_INPUT[0], q[:, 1].min() / TEXT_INPUT[1]
        x1, y1 = q[:, 0].max() / TEXT_INPUT[0], q[:, 1].max() / TEXT_INPUT[1]
        if y1 - y0 >= min_h:
            out.append([round(max(0.0, x0), 4), round(max(0.0, y0), 4), round(min(1.0, x1), 4), round(min(1.0, y1), 4)])
    return out


def _detector(rc: ReframeCfg):
    os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
    import cv2

    return cv2.FaceDetectorYN.create(str(ensure_model()), "", (320, 320), rc.face_score, 0.3, 50)


def analyze(src: Path, clip: Clip, meta: VideoMeta, rc: ReframeCfg, det, on_progress, text_det=None,
            cam_hints: list[list[float]] | None = None) -> ReframePlan:
    import cv2

    h = rc.analysis_height
    w = round(h * meta.width / meta.height / 2) * 2
    det.setInputSize((w, h))
    proc = subprocess.Popen(
        [require("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error",
         "-ss", f"{clip.start:.3f}", "-i", str(src), "-t", f"{clip.duration:.3f}", "-map", "0:v:0",
         "-vf", f"scale={w}:{h}:flags=fast_bilinear", "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    step = max(1, round(meta.fps / rc.sample_fps))
    text_step = max(1, round(meta.fps / rc.text_fps))
    est_frames = max(1, round(clip.duration * meta.fps))
    cuts = [0]
    samples: list[FaceSample] = []
    texts: list[TextSample] = []
    edges: list[tuple[int, np.ndarray]] = []  # (frame, packed edge map) per sample: finds facecam borders
    prev_small = prev_gray = None
    stack = rc.two_person == "stack"
    scores: list[float] = []                  # change score of every frame since the last cut
    looks: dict[int, list] = {}               # shot start -> [sum of its thumbnails, how many]
    seam_sums: dict[int, SeamSum] = {}        # shot start -> steady vertical edges near the middle
    joins = join_frames(clip, meta.fps)
    i = 0
    try:
        size = w * h * 3
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            frame = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            small = cv2.resize(frame, (64, 36), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
            is_cut = False
            if prev_small is not None:
                score = cut_score(small, prev_small, gray, prev_gray)
                is_cut = is_camera_cut(score, scores, rc.cut_threshold)
                scores.append(score)
            if (i in joins and i > cuts[-1]) or (is_cut and i - cuts[-1] >= 2):  # ignore 1-frame flashes
                cuts.append(i)
                scores.clear()
            if i % step == 0 or i == cuts[-1]:
                _, faces = det.detect(frame)
                if rc.screen_layout != "track":
                    edges.append((i, np.packbits(cv2.Canny(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 40, 120) > 0)))
                samples.append(FaceSample(f=i, faces=[
                    [round(float((f[0] + f[2] / 2) / w), 4), round(float((f[1] + f[3] / 2) / h), 4),
                     round(float(f[2] / w), 4), round(float(f[3] / h), 4), round(float(f[-1]), 3),
                     round(float((f[8] - f[0]) / max(1.0, f[2]) - 0.5), 2)]  # nose, off the box's middle: a turned head
                    for f in (faces if faces is not None else [])
                ]))
                if stack:
                    look = looks.setdefault(cuts[-1], [np.zeros(small.shape, np.float32), 0])
                    look[0] += small
                    look[1] += 1
                    seam_sums.setdefault(cuts[-1], SeamSum()).add(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
            if text_det is not None and i % text_step == 0:
                texts.append(TextSample(f=i, boxes=detect_text(text_det, frame)))
            prev_small, prev_gray = small, gray
            i += 1
            if i % 15 == 0:
                on_progress(min(i / est_frames, 1.0))
    finally:
        proc.stdout.close()
        proc.wait()
    if i == 0:
        raise RuntimeError(f"Could not decode any frames for clip {clip.id}")

    overlays = find_overlays(samples, cuts)
    cams: dict[int, list[list[float]]] = {}
    if edges:
        cuts, cams = detect_cams(edges, (h, w), samples, cuts, overlays, rc, cam_hints)
    at = lambda c: max((k for k in looks if k <= c), default=None)  # noqa: E731  (detect_cams can add cuts)
    shots = plan_shots(cuts, i, samples, meta.fps, crop_width(meta.width, meta.height), rc, overlays, cams,
                       seams=[seam_sums[at(c)].find() if at(c) is not None else None for c in cuts] if stack else None,
                       looks=[looks[at(c)][0] / looks[at(c)][1] if at(c) is not None else None for c in cuts]
                       if stack else None)
    return ReframePlan(key=plan_key(clip, rc), fps=meta.fps, n_frames=i, src_w=meta.width, src_h=meta.height,
                       shots=shots, samples=samples, overlays=overlays, texts=texts, cam_hints=cam_hints or [])


CAPTION_TOP = 0.75       # burned-in captions sit below this
CAPTION_SHARE = 0.35     # ...in at least this share of the text checks (1 per second)
CAPTION_PAD = 0.018      # their dark box reaches this far above the letters
KEEP_MIN = 0.78          # never cut off more than the bottom 22 %


def caption_band(plan: ReframePlan) -> tuple[float | None, bool]:
    """(top of the source's own burned-in captions or None, is there any text low in the frame at all).
    Captions are there much of the time and keep changing; a logo or a game's HUD stays the same."""
    low = [[b for b in t.boxes if b[1] >= CAPTION_TOP] for t in plan.texts]
    boxes = [b for bs in low for b in bs]
    n = sum(bool(bs) for bs in low)
    if n < 5 or n < CAPTION_SHARE * len(low):
        return None, bool(boxes)
    seen: dict[tuple, int] = {}
    for bs in low:
        for k in {(round(b[0], 2), round(b[1], 2), round(b[2], 2)) for b in bs}:
            seen[k] = seen.get(k, 0) + 1
    if max(seen.values()) > 0.4 * n:
        return None, True
    tops = sorted(b[1] for b in boxes)
    return tops[int(len(tops) * 0.03)], True      # the tallest captions, not a stray sign above them


def source_caption_keep(plan: ReframePlan, others: list[ReframePlan] | None = None) -> float:
    """Part of the frame height to draw so the source's captions are gone (1 = all of it). A clip with only a line
    or two of them is recognised by the video's other clips (others)."""
    top, any_low = caption_band(plan)
    if top is None and any_low and others:
        tops = sorted(t for t in (caption_band(p)[0] for p in others) if t is not None)
        if len(tops) > len(others) / 2:
            top = tops[len(tops) // 2]
    return 1.0 if top is None else round(max(KEEP_MIN, top - CAPTION_PAD), 3)


def visible_text_boxes(plan: ReframePlan, fi: int, rc: ReframeCfg) -> list[tuple[float, float, float, float]]:
    """Burned-in text near frame `fi`, mapped into the 9:16 output (fractions of its width/height)."""
    if not plan.texts:
        return []
    near = min(plan.texts, key=lambda t: abs(t.f - fi))
    if abs(near.f - fi) > max(1, int(plan.fps)) or not near.boxes:
        return []
    shot = plan.shot_at(fi)
    out = []
    if shot.mode == "duo":
        return []  # the caption sits on the line between the panels
    if shot.mode == "split":
        if rc.screen_layout != "pip" or not shot.cams:
            return []  # cam panel + screen layout: not handled
        out_w, out_h = 1080, 1920
        (gl, gt, gr, gb), _ = pip_geometry(shot, plan.src_w, plan.src_h, out_w, out_h, rc)
        by, bh = pip_band(out_w, out_h, rc)
        if (win := screen_window(shot, fi, plan.src_w, plan.src_h, out_w / out_h)) is not None:
            (gl, gt, gr, gb), e = win
            by, bh = screen_band(e, out_w, out_h)
        l, t, r, b = gl / plan.src_w, gt / plan.src_h, gr / plan.src_w, gb / plan.src_h
        y_of = lambda v: (by + (v - t) / (b - t) * bh) / out_h  # noqa: E731  (source y -> output fraction)
        for x0, y0, x1, y1 in near.boxes:
            if x1 <= l or x0 >= r:
                continue
            out.append((max(0.0, (x0 - l) / (r - l)), y_of(y0), min(1.0, (x1 - l) / (r - l)), y_of(y1)))
        return out
    k = plan.keep_h
    src_h = plan.src_h * k                       # what is drawn: the frame without the strip cut off at the bottom
    boxes = [(x0, y0 / k, x1, min(1.0, y1 / k)) for x0, y0, x1, y1 in near.boxes if k >= 1 or y0 < k - 0.02]
    if shot.mode == "fit":
        fg = 9 / 16 * src_h / plan.src_w        # foreground height as a fraction of the output height
        top = min(max(rc.fit_y - fg / 2, 0.0), 1.0 - fg)
        return [(x0, top + y0 * fg, x1, top + y1 * fg) for x0, y0, x1, y1 in boxes]
    cw = crop_width(plan.src_w, src_h)
    x = shot.x[min(max(fi - shot.start, 0), len(shot.x) - 1)] if shot.x else 0.5
    a = shot.a[min(max(fi - shot.start, 0), len(shot.a) - 1)] if shot.a else 9 / 16
    top, fg = 0.0, 1.0                                # the window's band in the output (fractions of its height)
    if a > 9 / 16 * 1.01:                             # wider window (editor): full width, band around fit_y
        cw = min(1.0, a * src_h / plan.src_w)
        fg = min(1.0, 9 / 16 / (cw * plan.src_w / src_h))
        top = min(max(rc.fit_y - fg / 2, 0.0), 1.0 - fg)
    left = min(max(x - cw / 2, 0.0), 1.0 - cw)
    for x0, y0, x1, y1 in boxes:
        if x1 <= left or x0 >= left + cw:
            continue  # cropped away
        out.append((max(0.0, (x0 - left) / cw), top + y0 * fg, min(1.0, (x1 - left) / cw), top + y1 * fg))
    return out


# ---------------------------------------------------------------- decisions (pure)

def cut_score(small: np.ndarray, prev_small: np.ndarray, gray: np.ndarray, prev_gray: np.ndarray) -> float:
    """Mean pixel change (0-1) plus a small layout term (1 - correlation of the grey thumbnails).

    Measured on a MrBeast clip: true cuts >= 0.27, ordinary frames (incl. fast motion) <= 0.24.
    """
    diff = float(np.mean(np.abs(small.astype(np.int16) - prev_small.astype(np.int16)))) / 255
    a, b = gray - gray.mean(), prev_gray - prev_gray.mean()
    corr = float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum() + 1e-6))
    return diff + 0.1 * (1 - corr)


def is_camera_cut(score: float, since_cut: list[float], threshold: float) -> bool:
    """Is a frame with this change score the first of a new shot? since_cut: the scores of the shot so far.

    Between two cameras in a dark studio little changes in absolute terms (Raj Shamani podcast: cuts score
    0.10-0.22), but it is a lone spike: 10-200x the frames before it, where motion builds up over several."""
    if score > threshold:
        return True
    recent = since_cut[-CUT_HISTORY:]
    return len(recent) >= 3 and score > SPIKE_MIN and score > SPIKE_RATIO * max(0.01, *recent)


CUT_HISTORY = 8          # frames a dark-scene cut must stand out from
SPIKE_MIN = 0.06
SPIKE_RATIO = 6.0


def find_overlays(samples: list[FaceSample], cuts: list[int], tol: float = 0.012) -> list[list[float]]:
    """Faces on on-screen graphics (e.g. a scoreboard with headshots): pixel-static across camera cuts.

    A real head always moves a little and changes at a cut; a printed one doesn't. A face counts as an
    overlay if it sits in the same spot (std < 0.4% of the frame) in >= 30% of samples, across >= 2 shots.
    """
    if len(samples) < 6 or len(cuts) < 2:
        return []
    clusters: list[dict] = []
    for s in samples:
        shot = sum(c <= s.f for c in cuts) - 1
        for f in s.faces:
            for c in clusters:
                if abs(c["cx"] - f[0]) < tol and abs(c["cy"] - f[1]) < tol and abs(c["w"] - f[2]) < tol:
                    c["pts"].append(f)
                    c["shots"].add(shot)
                    break
            else:
                clusters.append({"cx": f[0], "cy": f[1], "w": f[2], "pts": [f], "shots": {shot}})
    out = []
    for c in clusters:
        pts = np.array(c["pts"])
        if (len(pts) >= 0.3 * len(samples) and len(c["shots"]) >= 2
                and pts[:, 0].std() < 0.004 and pts[:, 1].std() < 0.004 and pts[:, 2].std() < 0.004):
            out.append([round(float(v), 4) for v in pts[:, :4].mean(axis=0)])
    return out


def _is_overlay(f: list[float], overlays: list[list[float]], tol: float = 0.015) -> bool:
    return any(abs(f[0] - o[0]) < tol and abs(f[1] - o[1]) < tol and abs(f[2] - o[2]) < tol for o in overlays)

def head_shift(f: list[float]) -> float:
    """How far the middle of the head is from the middle of the face box (fraction of the frame width): on a
    turned head the box covers the face, and the hair and the ear are on the side away from the nose."""
    return float(np.clip(-HEAD_TURN * f[5], -0.2, 0.2)) * f[2] if len(f) > 5 else 0.0


HEAD_TURN = 0.5


def window_bounds(faces: list[list[float]], x: float, crop_w: float, rc: ReframeCfg,
                  overlays: list[list[float]] | None = None) -> tuple[float, float] | None:
    """Range of crop centres that keep the biggest face whole, with a little air (None: the crop is on others)."""
    faces = [f for f in faces if f[3] >= rc.min_face_h and not _is_overlay(f, overlays or [])]
    f = max(faces, key=lambda f: f[2] * f[3], default=None)
    if f is None or abs(f[0] - x) > crop_w / 2:
        return None
    lo, hi = f[0] + 0.6 * f[2] - crop_w / 2, f[0] - 0.6 * f[2] + crop_w / 2
    return (lo, hi) if lo <= hi else (f[0], f[0])


def classify(faces: list[list[float]], crop_w: float, rc: ReframeCfg,
             overlays: list[list[float]] | None = None) -> tuple[str, float | None]:
    """One sample -> ("track", x) | ("fit", None) | ("none", None)."""
    faces = [f for f in faces if f[3] >= rc.min_face_h and not _is_overlay(f, overlays or [])]
    if not faces:
        return "none", None
    faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
    top = faces[0][2] * faces[0][3]
    group = [f for f in faces if f[2] * f[3] >= rc.group_ratio * top]
    x0 = min(f[0] - f[2] / 2 for f in group)
    x1 = max(f[0] + f[2] / 2 for f in group)
    if x1 - x0 <= crop_w * 0.85:  # everyone who matters fits (with some room for shoulders)
        return "track", (x0 + x1) / 2
    if len(faces) == 1 or top >= rc.dominance * faces[1][2] * faces[1][3]:
        return "track", faces[0][0]
    return "fit", None


def plan_shots(cuts: list[int], n_frames: int, samples: list[FaceSample], fps: float, crop_w: float,
               rc: ReframeCfg, overlays: list[list[float]] | None = None,
               cams: dict[int, list[list[float]]] | None = None, seams: list[float | None] | None = None,
               looks: list[np.ndarray | None] | None = None) -> list[Shot]:
    """One mode per shot. seams / looks (one per shot): the split-screen seam and the mean thumbnail, used for
    the two-person layout (rc.two_person "stack")."""
    bounds = list(zip(cuts, cuts[1:] + [n_frames]))
    shots: list[Shot] = []
    duos = plan_duos(bounds, samples, fps, crop_w, rc, overlays, seams, looks) if rc.two_person == "stack" else {}
    for k, (a, b) in enumerate(bounds):
        ss = [s for s in samples if a <= s.f < b]
        if cams and cams.get(k):
            shots.append(split_shot(a, b, cams[k], ss))
            continue
        if k in duos:
            shots.append(duos[k])
            continue
        kinds = [(s.f, *classify(s.faces, crop_w, rc, overlays)) for s in ss]
        n = max(1, len(kinds))
        n_none = sum(k == "none" for _, k, _ in kinds)
        n_fit = sum(k == "fit" for _, k, _ in kinds)
        track = [(f, x) for f, k, x in kinds if k == "track"]
        if not kinds or n_none / n >= rc.no_face_fraction:
            shots.append(Shot(start=a, end=b, mode="center", x=[0.5] * (b - a), why="no reliable face"))
        elif n_fit / n >= rc.fit_fraction or not track:
            shots.append(Shot(start=a, end=b, mode="fit", why="faces spread wider than 9:16"))
        else:
            xs = track_path(ss, track, a, b, fps, crop_w, rc, overlays)
            static = len(set(xs)) == 1
            shots.append(Shot(start=a, end=b, mode="track", x=xs,
                              why="subject locked" if static else "following subject"))
    return shots


def track_path(ss: list[FaceSample], track: list[tuple[int, float]], a: int, b: int, fps: float, crop_w: float,
               rc: ReframeCfg, overlays: list[list[float]] | None = None) -> list[float]:
    """Crop path of a TRACK shot: follows its samples' targets, moved over for a head that is turned most of the
    time, and never cuts into the biggest face."""
    by_f = {s.f: s.faces for s in ss}
    turned = [head_shift(f) for t, x in track for f in by_f.get(t, []) if abs(f[0] - x) < 1e-6]  # one face followed
    shift = float(np.median(turned)) if len(turned) > len(track) / 2 else 0.0
    bounds = []
    for t, x in track:
        if (lh := window_bounds(by_f.get(t, []), x, crop_w, rc, overlays)) is not None:
            bounds.append((t - a, *lh))
    return crop_path([f - a for f, _ in track], [x + shift for _, x in track], b - a, fps, crop_w, rc, bounds)


def crop_path(frames: list[int], xs: list[float], n: int, fps: float, crop_w: float, rc: ReframeCfg,
              bounds: list[tuple[int, float, float]] | None = None) -> list[float]:
    """Per-frame crop centre for one shot: locked if the subject barely moves, else smoothed + speed-limited.
    bounds: (frame, lowest, highest centre) that keep the face whole; the smoothing may not leave them."""
    lo = math.ceil(crop_w / 2 * 1e4) / 1e4  # rounded inward: values are stored with 4 decimals
    hi = math.floor((1 - crop_w / 2) * 1e4) / 1e4
    xs_arr = np.array(xs, dtype=float)
    if xs_arr.max() - xs_arr.min() <= rc.static_tolerance:
        x = float(np.median(xs_arr))
        if bounds:  # inside the bounds of (nearly) all samples, if there is such a place
            b_lo, b_hi = np.percentile([v[1] for v in bounds], 95), np.percentile([v[2] for v in bounds], 5)
            x = float(np.clip(x, b_lo, b_hi)) if b_lo <= b_hi else x
        x = float(np.clip(x, lo, hi))
        return [round(x, 4)] * n
    path = np.interp(np.arange(n), frames, xs_arr)  # holds the first/last value at the ends
    sigma = max(1.0, rc.smooth_s * fps / 2)
    k = np.arange(-int(3 * sigma), int(3 * sigma) + 1)
    kernel = np.exp(-(k ** 2) / (2 * sigma ** 2))
    kernel /= kernel.sum()
    padded = np.pad(path, len(k) // 2, mode="edge")
    path = np.convolve(padded, kernel, mode="valid")
    vmax = rc.max_speed / fps
    for i in range(1, n):  # speed limit: no whip-pans
        path[i] = path[i - 1] + np.clip(path[i] - path[i - 1], -vmax, vmax)
    if bounds:
        # a face that jumps between two samples is somebody else: no whip-pan to them
        steady = [v for j, v in enumerate(bounds)
                  if all(abs((v[1] + v[2]) - (o[1] + o[2])) / 2 <= max(0.04, 2 * vmax * abs(v[0] - o[0]))
                         for o in bounds[max(0, j - 1):j + 2])]
        if steady:
            f, b_lo, b_hi = (np.array(v, dtype=float) for v in zip(*steady))
            path = np.clip(path, np.interp(np.arange(n), f, b_lo), np.interp(np.arange(n), f, b_hi))
    return [round(float(v), 4) for v in np.clip(path, lo, hi)]


# ---------------------------------------------------------------- two people, one above the other (pure)

DUO_ASPECT = 1080 / 960     # one panel, width / height
DUO_SHARE = 0.25            # a person seen in this share of the samples is there (profiles are often missed)
DUO_SMALL = 0.09            # smaller faces (of the frame's height): a wide shot of the room, shown whole
DUO_MIN_S = 0.8             # a shorter two-person shot between two others doesn't flip the layout
DUO_FACE = 0.44             # face height, of the panel's height...
DUO_FACE_MAX = 0.52         # ...up to this when the person would sit off-centre otherwise
DUO_EYES = 0.40             # eyes this far down the panel
SAME_LOOK = 0.93            # correlation of two shots' thumbnails that means the same camera framing


class SeamSum:
    """Collects, over a shot's samples, where a vertical edge stands near the middle of the frame."""
    LO, HI = 0.42, 0.58

    def __init__(self) -> None:
        self.n = 0
        self.step = self.lit = None

    def add(self, gray: np.ndarray) -> None:
        W = gray.shape[1]
        self.W, a, b = W, int(self.LO * W), int(self.HI * W)
        g = gray.astype(np.int16)
        left, right = g[:, a - 1:b - 1], g[:, a + 1:b + 1]
        step = np.abs(left - right) > 5
        lit = np.maximum(g[:, a - 3:b - 3], g[:, a + 3:b + 3]) > 10
        if self.step is None:
            self.step, self.lit = np.zeros(step.shape, np.float32), np.zeros(step.shape, np.float32)
        self.step += step
        self.lit += lit
        self.n += 1

    def find(self) -> float | None:
        return None if not self.n else find_seam(self.step / self.n, self.lit / self.n, self.W)


def find_seam(step: np.ndarray, lit: np.ndarray, width: int) -> float | None:
    """x (fraction of the width) of a split screen's seam, or None. step / lit: how often each pixel of the middle
    columns (SeamSum.LO..HI) is on a vertical edge / next to something bright. Rows that are black on both sides
    (a dark studio) can't show the seam and don't count; the others must show it, in one straight line."""
    rows = lit > 0.5
    n = rows.sum(0)
    hits = ((step > 0.5) & rows).sum(0)
    cover = hits / np.maximum(n, 1)
    ok = (n >= 0.15 * step.shape[0]) & (cover >= 0.6)
    if not ok.any():
        return None
    x = int(np.argmax(np.where(ok, hits, 0)))
    side = np.r_[hits[max(0, x - 8):max(0, x - 4)], hits[x + 5:x + 9]]
    if side.size and side.max() > 0.5 * hits[x]:
        return None  # texture, not a line
    return round((int(SeamSum.LO * width) + x + 0.5) / width, 4)


def same_look(a: np.ndarray | None, b: np.ndarray | None) -> bool:
    """Two mean thumbnails of the same camera framing (or the same split screen)?"""
    if a is None or b is None:
        return False
    x, y = a.astype(np.float32).ravel(), b.astype(np.float32).ravel()
    if np.abs(x - y).mean() > 12:
        return False
    x, y = x - x.mean(), y - y.mean()
    return float((x * y).sum() / np.sqrt((x * x).sum() * (y * y).sum() + 1e-6)) >= SAME_LOOK


def find_people(ss: list[FaceSample], rc: ReframeCfg, overlays: list[list[float]] | None = None,
                seam: float | None = None) -> list[np.ndarray]:
    """The people of a shot, left to right: for each, their faces [head centre x, cy, w, h] over the samples (at most one
    per sample). Small background faces and people seen in less than DUO_SHARE of the samples are left out."""
    rows = [(k, f[0] + head_shift(f), *f[1:4]) for k, s in enumerate(ss) for f in s.faces
            if f[3] >= rc.min_face_h and not _is_overlay(f, overlays or [])]
    if not rows:
        return []
    F = np.array(rows, dtype=float)
    area = F[:, 3] * F[:, 4]
    F = F[area >= rc.group_ratio * np.percentile(area, 75)]
    order = F[np.argsort(F[:, 1])]
    if seam is not None:
        groups = [order[order[:, 1] < seam], order[order[:, 1] >= seam]]
    else:  # split where the positions leave a gap; people move, so a gap is measured in face widths
        cut = np.flatnonzero(np.diff(order[:, 1]) > 0.5 * np.median(order[:, 3])) + 1
        groups = np.split(order, cut)
    out = []
    for g in groups:
        if not len(g):
            continue
        one = g[np.lexsort((-g[:, 3] * g[:, 4], g[:, 0]))]     # the biggest face of each sample
        one = one[np.unique(one[:, 0], return_index=True)[1]]
        if len(one) >= max(2, DUO_SHARE * len(ss)):
            out.append(one)
    return out


def seam_through_face(ss: list[FaceSample], seam: float, rc: ReframeCfg, overlays=None) -> bool:
    """The "seam" runs through somebody's face: it is an edge in the scene (a laptop, a door), not a split screen."""
    on = [any(f[3] >= rc.min_face_h and f[0] - 0.35 * f[2] < seam < f[0] + 0.35 * f[2]
              and not _is_overlay(f, overlays or []) for f in s.faces) for s in ss]
    seen = sum(bool(s.faces) for s in ss)
    return sum(on) >= max(1, 0.3 * seen)


def _pair(ss: list[FaceSample], crop_w: float, rc: ReframeCfg, overlays, seam: float | None
          ) -> tuple[np.ndarray, np.ndarray] | None:
    """The two people of a shot that needs two panels, or None."""
    people = find_people(ss, rc, overlays, seam)
    if len(people) != 2:
        return None
    a, b = people
    if seam is None:
        both = len(np.intersect1d(a[:, 0], b[:, 0]))
        turns = int((np.diff([w for _, w in sorted([(k, 0) for k in a[:, 0]] + [(k, 1) for k in b[:, 0]])]) != 0).sum())
        if both < 0.1 * len(ss) and turns < 4:
            return None  # one person who moved across the frame
        ma, mb = np.median(a[:, 1:], axis=0), np.median(b[:, 1:], axis=0)
        if (mb[0] + mb[2] / 2) - (ma[0] - ma[2] / 2) <= crop_w * 0.85:
            return None  # one window holds both
    return a[:, 1:], b[:, 1:]


def panel_crop(faces: np.ndarray, lo: float, hi: float, aspect: float, bottom: float = 1.0) -> list[float]:
    """Crop [x0, y0, x1, y1] (fractions of the source) on one person: head and shoulders, eyes DUO_EYES down,
    inside the columns lo..hi. faces: their [cx, cy, w, h] over the shot; aspect: the crop's width / height in
    fractions of the source."""
    cx, cy, w, h = np.median(faces, axis=0)
    left, right = np.percentile(faces[:, 0] - faces[:, 2] / 2, 5), np.percentile(faces[:, 0] + faces[:, 2] / 2, 95)
    top = np.percentile(faces[:, 1] - faces[:, 3] / 2, 5) - 0.35 * h     # the hair is above the face box
    chin = np.percentile(faces[:, 1] + faces[:, 3] / 2, 95)
    most = min(bottom, (hi - lo) / aspect)
    need = max((right - left + 0.3 * w) / aspect, (chin - top) * 1.1)     # everywhere the head goes, whole
    size = min(most, max(h / DUO_FACE, need))
    least = min(size, max(h / DUO_FACE_MAX, need))
    mid = (left + right) / 2 if right - left > 1.5 * w else cx
    while True:
        cw = size * aspect
        x0 = float(np.clip(mid - cw / 2, lo, hi - cw))
        if abs(x0 + cw / 2 - mid) <= 0.1 * cw or size <= least:
            break
        size = max(least, size * 0.97)
    y0 = min((cy - 0.1 * h) - DUO_EYES * size, top)
    y0 = float(np.clip(y0, 0.0, bottom - size))
    return [round(v, 4) for v in (x0, y0, x0 + cw, y0 + size)]


def duo_crops(a: np.ndarray, b: np.ndarray, crop_w: float, seam: float | None = None) -> list[list[float]]:
    """The two panels' crops, left person first; neither reaches over the seam or into the other person."""
    aspect = DUO_ASPECT * crop_w / (9 / 16)
    ma, mb = np.median(a, axis=0), np.median(b, axis=0)
    if seam is not None:
        end, start = seam - 0.006, seam + 0.006
    else:  # halfway between the two faces, but in the middle of the frame if that is close: a split screen's seam
        # doesn't always show (black on black)
        end = start = ((ma[0] + ma[2] / 2) + (mb[0] - mb[2] / 2)) / 2
        if abs(end - 0.5) < 0.06:
            end, start = 0.494, 0.506
    return [panel_crop(a, 0.0, float(end), aspect), panel_crop(b, float(start), 1.0, aspect)]


def plan_duos(bounds: list[tuple[int, int]], samples: list[FaceSample], fps: float, crop_w: float, rc: ReframeCfg,
              overlays=None, seams=None, looks=None) -> dict[int, Shot]:
    """The shots with two people who need a panel each: {shot index: Shot}. What a shot's own samples don't show
    (a profile the detector misses) is taken from the clip's other shots with the same camera framing."""
    n = len(bounds)
    seams, looks = seams or [None] * n, looks or [None] * n
    mine = [[s for s in samples if a <= s.f < b] for a, b in bounds]
    seams = [None if x is not None and seam_through_face(ss, x, rc, overlays) else x for x, ss in zip(seams, mine)]
    out: dict[int, Shot] = {}
    for k, (a, b) in enumerate(bounds):
        alike = [j for j in range(n) if j != k and same_look(looks[k], looks[j])]
        seam = seams[k] if seams[k] is not None else next((seams[j] for j in alike if seams[j] is not None), None)
        pair = _pair(mine[k], crop_w, rc, overlays, seam)
        if pair is None and alike:
            pair = _pair([s for j in sorted([k, *alike]) for s in mine[j]], crop_w, rc, overlays, seam)
        if pair is None:
            continue
        if max(float(np.median(p[:, 3])) for p in pair) < DUO_SMALL:
            out[k] = Shot(start=a, end=b, mode="fit", why="wide shot of the room")
            continue
        cams = duo_crops(*pair, crop_w, seam)
        why = "split screen: one above the other" if seam is not None else "two people, one above the other"
        out[k] = Shot(start=a, end=b, mode="duo", cams=cams, why=why)
        if b - a < DUO_MIN_S * fps and 0 < k < n - 1:
            out[k] = _duo_blip(out[k], pair, crop_w, seam)
    return out


def _duo_blip(s: Shot, pair, crop_w: float, seam: float | None) -> Shot:
    """A two-person shot too short for its own layout: the bigger person alone."""
    who = max((0, 1), key=lambda j: float(np.median(pair[j][:, 2] * pair[j][:, 3])))
    lo, hi = crop_w / 2, 1 - crop_w / 2
    if seam is not None:
        lo, hi = (lo, min(hi, seam - crop_w / 2)) if who == 0 else (max(lo, seam + crop_w / 2), hi)
    x = round(float(np.clip(np.median(pair[who][:, 0]), lo, max(lo, hi))), 4)
    return Shot(start=s.start, end=s.end, mode="track", x=[x] * (s.end - s.start), why="short two-person shot")


def duo_keep(cams: list[list[float]], keep_h: float) -> list[list[float]]:
    """The panels' crops moved up (or, when that isn't enough, made smaller) so they end above keep_h."""
    out = []
    for x0, y0, x1, y1 in cams:
        y0, y1 = y0 - min(y0, max(0.0, y1 - keep_h)), y1 - min(y0, max(0.0, y1 - keep_h))
        if y1 > keep_h:
            inset = (x1 - x0) * (y1 - keep_h) / (y1 - y0) / 2
            x0, x1, y1 = x0 + inset, x1 - inset, keep_h
        out.append([x0, y0, x1, y1])
    return out


# ---------------------------------------------------------------- facecam detection (pure)

def _line_maps(P: np.ndarray, thr: float) -> tuple[np.ndarray, np.ndarray]:
    """Cumulative sums of 'steady vertical line' / 'steady horizontal line' pixels.

    A border wobbles by a pixel between frames, so persistence is summed across a 3 px band first.
    The frame's own edges count as lines: a cam tucked into a corner has only two drawn sides.
    """
    import cv2

    H, W = P.shape
    ev = cv2.filter2D(P, -1, np.ones((1, 3), np.float32), borderType=cv2.BORDER_CONSTANT) >= thr
    eh = cv2.filter2D(P, -1, np.ones((3, 1), np.float32), borderType=cv2.BORDER_CONSTANT) >= thr
    ev[:, 0] = ev[:, -1] = True
    eh[0, :] = eh[-1, :] = True
    ch = np.zeros((H, W + 1), np.int32)
    ch[:, 1:] = np.cumsum(eh, 1)
    cv = np.zeros((H + 1, W), np.int32)
    cv[1:] = np.cumsum(ev, 0)
    return ch, cv


def _peaks(idx: np.ndarray, cov: np.ndarray, keep: int = 10) -> list[int]:
    """Collapse runs of adjacent candidate lines to their strongest member; keep the best few."""
    out: list[tuple[float, int]] = []
    run: list[int] = []
    for j, x in enumerate(idx):
        if run and x != idx[run[-1]] + 1:
            best = max(run, key=lambda r: cov[r])
            out.append((cov[best], int(idx[best])))
            run = []
        run.append(j)
    if run:
        best = max(run, key=lambda r: cov[r])
        out.append((cov[best], int(idx[best])))
    return [x for _, x in sorted(out, reverse=True)[:keep]]


def find_cam_box(P: np.ndarray, face: tuple[float, float, float, float], thr: float,
                 cover: float = 0.85) -> tuple[int, int, int, int] | None:
    """Largest steady rectangle around a face (x, y, w, h in px) -> (x0, y0, x1, y1) px, or None.

    P is edge persistence (0-1 per pixel). Each side must be a steady line along >= `cover` of its
    length (ignoring 10% at each end for rounded corners).
    """
    H, W = P.shape
    ch, cv = _line_maps(P.astype(np.float32), thr)
    fx, fy, fw, fh = face
    cx, cy = fx + fw / 2, fy + fh / 2
    ya, yb = max(0, int(cy - 0.3 * fh)), min(H, int(cy + 0.3 * fh))
    xa, xb = max(0, int(cx - 0.3 * fw)), min(W, int(cx + 0.3 * fw))
    if yb <= ya or xb <= xa:
        return None

    edge_x, edge_y = 0.03 * W, 0.03 * H  # a search range that nearly reaches the frame edge includes it

    def cols(lo, hi):
        lo, hi = (0 if lo < edge_x else lo), (W if hi > W - edge_x else hi)
        idx = np.arange(max(0, int(lo)), min(W, int(hi)))
        c = (cv[yb, idx] - cv[ya, idx]) / (yb - ya)
        found = _peaks(idx[c >= cover], c[c >= cover])
        return found + [e for e in (0, W - 1) if idx.size and idx[0] <= e <= idx[-1] and e not in found]

    def rows(lo, hi):
        lo, hi = (0 if lo < edge_y else lo), (H if hi > H - edge_y else hi)
        idx = np.arange(max(0, int(lo)), min(H, int(hi)))
        c = (ch[idx, xb] - ch[idx, xa]) / (xb - xa)
        found = _peaks(idx[c >= cover], c[c >= cover])
        return np.array(found + [e for e in (0, H - 1) if idx.size and idx[0] <= e <= idx[-1] and e not in found], int)

    # the streamer may sit far from the camera and off-centre: the cam can be many face-widths wide
    lefts, rights = cols(cx - 5 * fw, cx - 0.4 * fw), cols(cx + 0.4 * fw, cx + 5 * fw)
    tops, bots = rows(cy - 3 * fh, cy - 0.3 * fh), rows(cy + 0.3 * fh, cy + 3 * fh)
    if not (lefts and rights and len(tops) and len(bots)):
        return None
    # a candidate line stands for a run of adjacent rows/cols (the face band sees thick or wobbly
    # borders, and static room detail inside the cam, as one run): snap each side to the best line
    # within `slack` px along its full length, as presence checks do (see _cover)
    slack = 3

    def hsnap(y: int, a: int, b: int) -> tuple[int, float]:
        ys = np.arange(max(0, y - slack), min(H, y + slack + 1))
        c = (ch[ys, b] - ch[ys, a]) / (b - a)
        k = int(np.argmax(c))
        return int(ys[k]), float(c[k])

    def vsnap(x: int, t: int, b: int) -> tuple[int, float]:
        xs = np.arange(max(0, x - slack), min(W, x + slack + 1))
        c = (cv[b, xs] - cv[t, xs]) / (b - t)
        k = int(np.argmax(c))
        return int(xs[k]), float(c[k])

    # prefer real drawn sides over the frame's edge (a line just inside the edge is the cam's border,
    # the strip beyond it is gameplay), then the largest box (lines inside a cam make smaller rectangles)

    best, best_key = None, (-5, 0)
    for l in lefts:
        for r in rights:
            w = r - l
            if w > 0.6 * W or w < max(1.3 * fw, 0.12 * W):
                continue
            m = int(0.1 * w)
            a, b = l + m, r - m
            ts = [y for y, c in (hsnap(int(t), a, b) for t in tops) if c >= cover]
            bs = [y for y, c in (hsnap(int(bo), a, b) for bo in bots) if c >= cover]
            for t in ts:
                for bo in bs:
                    h = bo - t
                    if h > 0.75 * H or h < max(1.15 * fh, 0.2 * H) or not 0.5 <= w / h <= 2.5:
                        continue
                    if (-_n_edge((l, t, r, bo), H, W), w * h) <= best_key:
                        continue
                    mm = int(0.1 * h)
                    l2, cl = vsnap(int(l), t + mm, bo - mm)
                    r2, cr = vsnap(int(r), t + mm, bo - mm)
                    if cl >= cover and cr >= cover:
                        best, best_key = (l2, int(t), r2, int(bo)), (-_n_edge((l2, t, r2, bo), H, W), w * h)
    return best


def _n_edge(box: tuple[int, int, int, int], H: int, W: int) -> int:
    """How many of a box's sides lie on the frame's edge."""
    l, t, r, b = box
    return (l <= 2) + (t <= 2) + (r >= W - 3) + (b >= H - 3)


def border_cover(P: np.ndarray, box: tuple[int, int, int, int], thr: float, slack: int = 3) -> float:
    """How much of a box's border (weakest side) is a steady line in P; each side may sit `slack` px off."""
    return _cover(*_line_maps(P.astype(np.float32), thr), box, slack)


def _cover(ch: np.ndarray, cv: np.ndarray, box: tuple[int, int, int, int], slack: int = 3) -> float:
    return min(_sides(ch, cv, box, slack))


def _sides(ch: np.ndarray, cv: np.ndarray, box: tuple[int, int, int, int], slack: int = 3
           ) -> tuple[float, float, float, float]:
    """Steady-line coverage of each side of a box (top, bottom, left, right); each may sit `slack` px off."""
    H, W = ch.shape[0], cv.shape[1]
    l, t, r, b = box
    mw, mh = int(0.1 * (r - l)), int(0.1 * (b - t))
    xa, xb, ya, yb = l + mw, r - mw, t + mh, b - mh
    if xb <= xa or yb <= ya:
        return 0.0, 0.0, 0.0, 0.0

    def hline(y0: int) -> float:
        ys = np.arange(max(0, y0 - slack), min(H, y0 + slack + 1))
        return float(((ch[ys, xb] - ch[ys, xa]) / (xb - xa)).max())

    def vline(x0: int) -> float:
        xs = np.arange(max(0, x0 - slack), min(W, x0 + slack + 1))
        return float(((cv[yb, xs] - cv[ya, xs]) / (yb - ya)).max())

    return hline(t), hline(b), vline(l), vline(r)


def _cam_on(ch: np.ndarray, cv: np.ndarray, box: tuple[int, int, int, int], face: bool = False) -> bool:
    """Is a known cam box on screen in one frame? A cam without a drawn border shows its edge only
    where it contrasts with the gameplay behind it, so one side may fade for a moment: 3 sides must
    be clear lines and the 4th at least partly there. A face inside the box is evidence too.
    Sides on the frame's edge prove nothing (they are always a line): a cam in a corner or along an
    edge must show all of its inner sides."""
    H, W = ch.shape[0], cv.shape[1]
    l, t, r, b = box
    on_edge = (t <= 2, b >= H - 3, l <= 2, r >= W - 3)
    inner = sorted(v for v, e in zip(_sides(ch, cv, box), on_edge) if not e)
    if not inner:
        return False
    if len(inner) < 4:
        return inner[0] >= (0.5 if face else 0.75)
    if face:
        return inner[1] >= 0.5 and inner[0] >= 0.25
    return inner[1] >= 0.75 and inner[0] >= 0.4


def _outside_steady(P: np.ndarray, box: tuple[int, int, int, int], thr: float) -> float:
    """Share of steady edge pixels outside the box: high = a static scene, not a cam over moving content."""
    m = np.ones(P.shape, bool)
    m[box[1]:box[3], box[0]:box[2]] = False
    return float((P[m] >= thr).mean())


def _iou(a, b) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter + 1e-9)


def _shot_of(f: int, cuts: list[int]) -> int:
    return sum(c <= f for c in cuts) - 1


def detect_cams(edges: list[tuple[int, np.ndarray]], shape: tuple[int, int], samples: list[FaceSample],
                cuts: list[int], overlays: list[list[float]], rc: ReframeCfg,
                hints: list[list[float]] | None = None) -> tuple[list[int], dict[int, list[list[float]]]]:
    """Find facecam boxes; return (cuts, {shot index: cam boxes [x0, y0, x1, y1] as fractions}).

    Boxes are found on edge persistence (whole clip, then per shot for cams that move or zoom in).
    Presence is then checked on every sample frame, and shots are split where a cam appears or
    disappears: a cut from gameplay to an animation is easy to miss, a cam border is not.
    """
    H, W = shape
    thr = rc.cam_edge_persistence
    frames = [f for f, _ in edges]
    unpack = lambda e: np.unpackbits(e, count=H * W).reshape(H, W).astype(np.float32)  # noqa: E731
    shot_sum: dict[int, np.ndarray] = {}
    shot_n: dict[int, int] = {}
    total = np.zeros((H, W), np.float32)
    for f, e in edges:
        m = unpack(e)
        k = _shot_of(f, cuts)
        shot_sum[k] = shot_sum.get(k, 0) + m
        shot_n[k] = shot_n.get(k, 0) + 1
        total += m
    P_all = total / len(edges)

    def face_px(f) -> tuple[float, float, float, float]:
        return ((f[0] - f[2] / 2) * W, (f[1] - f[3] / 2) * H, f[2] * W, f[3] * H)

    def usable(f) -> bool:
        return f[3] >= rc.min_face_h * 0.6 and not _is_overlay(f, overlays)

    boxes: list[tuple[int, int, int, int]] = []

    def consider(P, f, t=thr) -> bool:
        box = find_cam_box(P, face_px(f), t)
        if box and _outside_steady(P, box, thr) <= 0.08:
            if not any(_iou(box, b) > 0.8 for b in boxes):
                boxes.append(box)
            return True
        return False

    # persistence over ~4 s windows: when the gameplay holds still for long (a player standing, a menu),
    # whole-clip persistence can't tell a cam border from the scene, but a window where it moves can
    win = 24
    windows = [sum(unpack(e) for _, e in edges[j:j + win]) / len(edges[j:j + win])
               for j in range(0, len(edges), win) if len(edges[j:j + win]) >= win // 2] if len(edges) > win else []

    # 1) cams that stay put: faces that keep showing up in one spot, on whole-clip persistence
    clusters: list[dict] = []
    for s in samples:
        for f in s.faces:
            if not usable(f):
                continue
            for c in clusters:
                if abs(c["cx"] - f[0]) < 0.05 and abs(c["cy"] - f[1]) < 0.05:
                    c["faces"].append(f)
                    break
            else:
                clusters.append({"cx": f[0], "cy": f[1], "faces": [f]})
    for c in sorted(clusters, key=lambda c: -len(c["faces"]))[:6]:
        if len(c["faces"]) >= 3:
            f = list(np.median(np.array(c["faces"])[:, :4], axis=0))
            if not windows:
                consider(P_all, f)
                continue
            # candidates from the whole clip and from each window; keep the one whose border holds in
            # the most windows (a static background can make a wrong, larger box look steady overall)
            cands = {box for P in [P_all, *windows]
                     if (box := find_cam_box(P, face_px(f), thr)) and _outside_steady(P, box, thr) <= 0.08}
            if cands:
                best = max(cands, key=lambda box: (-_n_edge(box, H, W),  # the frame edge always "holds"
                                                   sum(border_cover(P, box, thr) >= 0.85 for P in windows),
                                                   -(box[2] - box[0]) * (box[3] - box[1])))
                if not any(_iou(best, x) > 0.8 for x in boxes):
                    boxes.append(best)
    # none found here, but the video's other clips found one: a stream's cam stays put, and this clip
    # may just never show it clearly against moving gameplay (a menu, a map). Try it where the
    # streamer's face keeps showing up; presence and validation below decide frame by frame
    if not boxes and hints:
        for x0, y0, x1, y1 in hints:
            b = (round(x0 * W), round(y0 * H), round(x1 * W), round(y1 * H))
            # any face counts here, also ones too still to pass as a person (a streamer sitting still)
            if sum(any(b[0] <= x[0] * W <= b[2] and b[1] <= x[1] * H <= b[3] for x in s.faces)
                   for s in samples) >= 3:
                boxes.append(b)
    # no cam that persists across the clip -> not a facecam video: never split (court lines,
    # doors and on-screen graphics make rectangles around faces in ordinary footage)
    if not boxes:
        return cuts, {}
    # 2) cams that move or grow (editors zoom the cam in for reactions): per shot
    for k, n in shot_n.items():
        if n < 4 or len(shot_n) == 1:  # one shot: step 1 already searched it (whole clip + windows)
            continue
        P = shot_sum[k] / n
        seen: list = []
        for s in samples:
            if _shot_of(s.f, cuts) != k:
                continue
            for f in s.faces:
                if usable(f) and len(seen) < 6 and not any(
                        abs(f[0] - g[0]) < 0.03 and abs(f[1] - g[1]) < 0.03 for g in seen):
                    seen.append(f)
                    consider(P, f)
    if not boxes:
        return cuts, {}

    # 3) which cams are on screen in each sample frame (a border shows up as an edge in every frame)
    by_frame = {s.f: s for s in samples}

    def face_in(b, f) -> bool:
        return f in by_frame and any(b[0] <= x[0] * W <= b[2] and b[1] <= x[1] * H <= b[3] for x in by_frame[f].faces)

    def presence() -> list[tuple]:
        # boxes whose border holds over the whole clip are fixed overlays: for those, the face alone shows
        # the cam is there (a rectangle that only formed around an in-game face for a while is not one)
        ch_all, cv_all = _line_maps(P_all, thr)
        fixed = {b for b in boxes if _cover(ch_all, cv_all, b) >= 0.85}
        out_states = []
        for f, e in edges:
            ch, cv = _line_maps(unpack(e), 0.5)
            # the streamer's face inside a known cam box is enough: in dark scenes its edges barely show
            on = [b for b in boxes if (b in fixed and face_in(b, f)) or _cam_on(ch, cv, b, face_in(b, f))]
            on.sort(key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))
            keep: list = []
            for b in on:  # a zoomed and a normal version of one cam: keep the bigger
                if not any(_iou(b, x) > 0.3 for x in keep):
                    keep.append(b)
            out_states.append(tuple(sorted(keep[:2])))
        return out_states

    def validated(states: list[tuple]) -> list[tuple]:
        """Drop boxes that rarely hold a face: a facecam shows its person most of the time."""
        good = set()
        for b in boxes:
            on = [frames[j] for j, st in enumerate(states) if b in st]
            with_face = sum(1 for f in on if face_in(b, f))
            # a facecam shows its person most of the time, and is on screen for a fair part of the clip
            # (a rectangle around an in-game face for half a second is not a cam)
            if on and with_face >= 0.5 * len(on) and len(on) >= 0.15 * len(states):
                good.add(b)
        return [tuple(b for b in st if b in good) for st in states]

    states = validated(presence())
    global_boxes = {b for st in states for b in st}
    if sum(1 for st in states if st) < 0.2 * len(states) or not global_boxes:
        return cuts, {}  # a cam that's barely on screen: not worth changing the layout
    # 4) stretches with faces but no known cam: a cam that moved for a moment? search just there
    runs, cur = [], []
    for j, st in enumerate(states):
        if not st and (not cur or _shot_of(frames[j], cuts) == _shot_of(frames[cur[-1]], cuts)):
            cur.append(j)
        else:
            if len(cur) >= 4:
                runs.append(cur)
            cur = [] if st else [j]
    if len(cur) >= 4:
        runs.append(cur)
    n_boxes = len(boxes)
    for run in runs:
        P = sum(unpack(edges[j][1]) for j in run) / len(run)
        seen: list = []
        for j in run:
            for f in (by_frame[frames[j]].faces if frames[j] in by_frame else []):
                if usable(f) and len(seen) < 4 and not any(
                        abs(f[0] - g[0]) < 0.03 and abs(f[1] - g[1]) < 0.03 for g in seen):
                    seen.append(f)
                    consider(P, f)
    if len(boxes) > n_boxes:
        states = validated(presence())

    # smooth: a state must hold for a few samples, so one noisy frame can't flip the layout
    sm = list(states)
    for j in range(len(states)):
        win = [states[x] for x in range(max(0, j - 2), min(len(states), j + 3))
               if _shot_of(frames[x], cuts) == _shot_of(frames[j], cuts)]
        sm[j] = max(set(win), key=lambda st: (win.count(st), st == states[j]))

    new_cuts = list(cuts)
    for j in range(1, len(sm)):
        if sm[j] != sm[j - 1] and _shot_of(frames[j], cuts) == _shot_of(frames[j - 1], cuts):
            new_cuts.append(frames[j])
    new_cuts = sorted(set(new_cuts))
    seg_states, seg_len = [], []
    for k in range(len(new_cuts)):
        votes = [sm[j] for j, f in enumerate(frames) if _shot_of(f, new_cuts) == k]
        seg_states.append(max(set(votes), key=votes.count) if votes else ())
        seg_len.append(len(votes))
    # a blip without a cam between cam segments is the cam animating (zooming in/out): keep the split.
    # Up to ~3 s with the same cam on both sides is the border fading against the gameplay behind it
    # (a stream cam doesn't vanish for a second or two): keep it too, so the layout doesn't flicker
    gap = max(4, round(3 * rc.sample_fps))
    for k, st in enumerate(seg_states):
        if st:
            continue
        prev = seg_states[k - 1] if k > 0 else ()
        nxt = seg_states[k + 1] if k + 1 < len(seg_states) else ()
        if seg_len[k] <= 4:
            seg_states[k] = prev or nxt
        elif seg_len[k] <= gap and prev and prev == nxt:
            seg_states[k] = prev
    out: dict[int, list[list[float]]] = {}
    for k, st in enumerate(seg_states):
        if st:
            out[k] = [[round(b[0] / W, 4), round(b[1] / H, 4), round(b[2] / W, 4), round(b[3] / H, 4)] for b in st]
    return new_cuts, out


def split_shot(a: int, b: int, cams: list[list[float]], ss: list[FaceSample]) -> Shot:
    """SPLIT shot: remember where the face sits inside each cam so the top panel can frame it."""
    fx, fy = [], []
    for cam in cams:
        x0, y0, x1, y1 = cam
        inside = [f for s in ss for f in s.faces if x0 <= f[0] <= x1 and y0 <= f[1] <= y1]
        if inside:
            fx.append(round(float(np.median([(f[0] - x0) / (x1 - x0) for f in inside])), 3))
            fy.append(round(float(np.median([(f[1] - y0) / (y1 - y0) for f in inside])), 3))
        else:
            fx.append(0.5)
            fy.append(0.45)
    return Shot(start=a, end=b, mode="split", cams=cams, face_x=fx, face_y=fy, why="facecam over screen")


def split_panel_frac(cams: list[list[float]], src_w: int, src_h: int, rc: ReframeCfg,
                     out_aspect: float = 9 / 16) -> float:
    """Height of the cam panel in a SPLIT layout, as a fraction of the output height.

    Sized so the cam is cropped as little as possible, within [split_cam_min, split_cam_max].
    out_aspect = width/height of the area the layout fills (9:16, or a tweet card's video window).
    """
    lo, hi = sorted((rc.split_cam_min, rc.split_cam_max))
    if not cams:
        return lo
    aspects = [(c[2] - c[0]) * src_w / max(1e-6, (c[3] - c[1]) * src_h) for c in cams]
    want = out_aspect / len(cams) / (sum(aspects) / len(aspects))
    return float(np.clip(want, lo, hi))


# ---------------------------------------------------------------- smart layout (pure, render time)

def _same_cams(a: Shot, b: Shot) -> bool:
    return len(a.cams) == len(b.cams) and all(_iou(x, y) > 0.6 for x, y in zip(a.cams, b.cams))


def effective_plan(plan: ReframePlan, rc: ReframeCfg) -> ReframePlan:
    """The framing actually drawn, shot by shot (reframe.smart_layout); the saved plan stays the analysis.

    * a stream (some shots show the facecam): shots with no face are the game on its own -> the whole frame
      over the background (FIT) instead of a centre crop that throws away two thirds of it;
    * a short blip without the cam between two shots with the same cam keeps the facecam layout, so the
      layout doesn't jump for a fraction of a second.
    """
    if not rc.smart_layout or rc.screen_layout == "track" or not plan.shots:
        return plan
    orig = plan.shots
    stream = bool(plan.cam_hints) or any(s.mode == "split" and s.cams for s in orig)
    if not stream:
        return plan
    blip = rc.smart_blip_s * plan.fps
    shots = []
    for k, s in enumerate(orig):
        prev = orig[k - 1] if k else None
        nxt = orig[k + 1] if k + 1 < len(orig) else None
        if s.mode == "split":
            shots.append(s)
        elif (s.end - s.start < blip and prev and nxt and prev.mode == nxt.mode == "split"
              and prev.cams and _same_cams(prev, nxt)):
            shots.append(prev.model_copy(update={"start": s.start, "end": s.end, "why": "short blip: cam kept"}))
        elif s.mode == "center":
            shots.append(Shot(start=s.start, end=s.end, mode="fit", why="gameplay only: whole frame"))
        else:
            shots.append(s)
    return plan.model_copy(update={"shots": shots})


# ---------------------------------------------------------------- facecam layouts (pure)

def crop_to_aspect(x0: float, y0: float, x1: float, y1: float, aspect: float, fx: float, fy: float
                   ) -> tuple[float, float, float, float]:
    """Largest sub-box of (x0,y0,x1,y1) with width/height = aspect, centred on (fx, fy) where possible."""
    w, h = x1 - x0, y1 - y0
    if w / h > aspect:  # too wide: trim the sides
        nw = h * aspect
        left = float(np.clip(x0 + fx * w - nw / 2, x0, x1 - nw))
        return left, y0, left + nw, y1
    nh = w / aspect
    top = float(np.clip(y0 + fy * h - nh / 2, y0, y1 - nh))
    return x0, top, x1, top + nh


def cam_box_crop(box: list[float], aspect: float, sw: int, sh: int) -> tuple[int, int, int, int]:
    """Source crop (px) of an editor facecam frame [cx, cy, h] with width/height = aspect, kept inside the frame
    (too wide for the frame: shrunk to its full width)."""
    cx, cy, h = box[:3]
    ch = max(2.0, min(1.0, h) * sh)
    cw = ch * aspect
    if cw > sw:
        cw, ch = float(sw), sw / aspect
    left = float(np.clip(cx * sw - cw / 2, 0, sw - cw))
    top = float(np.clip(cy * sh - ch / 2, 0, sh - ch))
    a, b = int(round(left)), int(round(top))
    return a, b, max(a + 2, int(round(left + cw))), max(b + 2, int(round(top + ch)))


def screen_crop(cams: list[list[float]], sw: int, sh: int, aspect: float) -> tuple[int, int, int, int]:
    """Crop (px) of the gameplay/screen with width/height = aspect: as central as possible (crosshairs,
    characters and menus sit in the middle), shifted sideways so it doesn't show the cam a second time."""
    cw, ch = round(sh * aspect), sh
    if cw > sw:
        cw, ch = sw, round(sw / aspect)
    best_left, best_cost = (sw - cw) // 2, None
    for shift in np.linspace(-0.25, 0.25, 21):
        left = int(np.clip(round((0.5 + shift) * sw - cw / 2), 0, sw - cw))
        overlap = sum(max(0, min(left + cw, x1 * sw) - max(left, x0 * sw)) for x0, _, x1, _ in cams)
        cost = overlap * 4 + abs(shift) * sw
        if best_cost is None or cost < best_cost:
            best_left, best_cost = left, cost
    top = (sh - ch) // 2
    return best_left, top, best_left + cw, top + ch


def _at(v: list[float], shot: Shot, fi: int) -> float:
    return v[min(max(fi - shot.start, 0), len(v) - 1)]


def screen_window(shot: Shot, fi: int, sw: int, sh: int, area_aspect: float
                  ) -> tuple[tuple[int, int, int, int], float] | None:
    """Facecam shot with a window set in the editor (the cam is kept): (screen crop px, its aspect).

    The window's shape `a` is never narrower than the area it fills (cam panel layout: the space under the
    cam; corner cam: the whole frame); wider = full width over a blurred copy. x None = the automatic
    position (central, shifted off the cam). None when the shot has no editor window."""
    if not shot.a:
        return None
    e = max(area_aspect, _at(shot.a, shot, fi))
    if not shot.x:
        crop = screen_crop(shot.cams, sw, sh, e)
    else:
        cw = min(sw, max(2, round(sh * e)))
        ch = min(sh, max(2, round(cw / e)))
        left = int(np.clip(round(_at(shot.x, shot, fi) * sw - cw / 2), 0, sw - cw))
        top = (sh - ch) // 2
        crop = (left, top, left + cw, top + ch)
    return crop, (crop[2] - crop[0]) / max(1, crop[3] - crop[1])


def screen_band(e: float, area_w: int, area_h: int) -> tuple[int, int]:
    """(top, height) px of a screen crop of aspect `e` inside its area: fills it, or a centred full-width band."""
    h = min(area_h, max(2, round(area_w / e / 2) * 2))
    return (area_h - h) // 2, h


def pip_geometry(shot: Shot, sw: int, sh: int, out_w: int, out_h: int, rc: ReframeCfg
                 ) -> tuple[tuple[int, int, int, int], list[tuple[tuple[int, int, int, int], tuple[int, int, int, int]]]]:
    """PIP layout -> (screen crop px, [(cam source crop px, cam output box x, y, w, h)]).

    The screen fills the whole output; each cam goes in a top corner, on the side where it sits in the
    source (a second cam takes the other corner). The cam keeps its own shape, between 3:4 and 16:9.
    """
    screen = screen_crop(shot.cams, sw, sh, max(out_w / out_h, rc.pip_screen_aspect))
    used: set[str] = set()
    cams = []
    for k, (x0, y0, x1, y1) in enumerate(shot.cams[:1] if shot.cam_box else shot.cams[:2]):
        fx = shot.face_x[k] if k < len(shot.face_x) else 0.5
        fy = shot.face_y[k] if k < len(shot.face_y) else 0.45
        ix, iy = 0.015 * (x1 - x0), 0.015 * (y1 - y0)  # inset: the cam's own border/rounded corners don't show
        bx0, by0, bx1, by1 = (x0 + ix) * sw, (y0 + iy) * sh, (x1 - ix) * sw, (y1 - iy) * sh
        aspect = float(np.clip((bx1 - bx0) / max(1.0, by1 - by0), 0.75, 16 / 9))
        a, b, c, d = crop_to_aspect(bx0, by0, bx1, by1, aspect, fx, fy)
        w = rc.pip_width * out_w
        h = w / aspect
        if h > rc.pip_max_h * out_h:
            h = rc.pip_max_h * out_h
            w = h * aspect
        w, h = int(round(w / 2) * 2), int(round(h / 2) * 2)
        side = rc.pip_corner if rc.pip_corner != "auto" else ("left" if (x0 + x1) / 2 < 0.5 else "right")
        if side in used:
            side = "left" if side == "right" else "right"
        used.add(side)
        margin = round(rc.pip_margin * out_w)
        x = margin if side == "left" else out_w - margin - w
        y = round(rc.pip_top * out_h)
        src = (int(a), int(b), max(int(a) + 2, int(c)), max(int(b) + 2, int(d)))
        if shot.cam_box:  # the frame set in the editor, in the corner cam's exact shape
            src = cam_box_crop(shot.cam_box, w / h, sw, sh)
        cams.append((src, (x, y, w, h)))
    return screen, cams


def pip_band(out_w: int, out_h: int, rc: ReframeCfg) -> tuple[int, int]:
    """(top, height) of the gameplay band in a PIP frame: the whole frame, or a full-width band in the
    middle when pip_screen_aspect is wider than the output (over a blurred copy of the gameplay)."""
    h = min(out_h, int(round(out_w / max(rc.pip_screen_aspect, 0.1) / 2) * 2))
    return (out_h - h) // 2, h


def pip_bottom(shot: Shot, src_w: int, src_h: int, rc: ReframeCfg, out_h: int = 1920) -> int | None:
    """Lowest edge (px on a 1080x1920 canvas) of the corner cam(s) in a PIP shot; None if not a PIP shot."""
    if shot.mode != "split" or not shot.cams or rc.screen_layout != "pip":
        return None
    _, cams = pip_geometry(shot, src_w, src_h, out_h * 9 // 16, out_h, rc)
    return max(y + h for _, (_, y, _, h) in cams) + round(rc.pip_border * out_h / 1920)
