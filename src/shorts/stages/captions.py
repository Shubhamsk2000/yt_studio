"""Stage 5: pacing + word-by-word captions + hook text -> edits/<id>.json, captions/<id>.ass.

Pacing first (which pauses to cut, see pacing.py), then captions timed on the edited timeline.
One caption "line" holds up to max_words words; it is drawn once per word, with that word
highlighted, so the highlight follows the speech. In facecam "split" shots the line sits on the seam
between cam and screen. The hook text (Gemini's on-screen line) is shown at the top for the first
seconds (below the corner cam in "pip" shots). Everything is laid out on a 1080x1920 canvas and libass scales it to the output size.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

from ..config import CaptionCfg, Config, HookCfg, StyleCfg, with_job_layout
from ..text import merge_fragments
from ..models import Clip, ReframePlan, Selection, Transcript, VideoMeta, load_json
from common.progress import Reporter
from . import fx as fxmod
from . import emoji
from . import mix, pacing
from .canvas import canvas
from . import framing
from .reframe import (caption_band, pip_bottom, plan_path, source_caption_keep, split_panel_frac,
                      visible_text_boxes)
from .select import OUT as SELECTION

CAPTIONS_DIR = "captions"
# a countdown's "#3": top-left corner, under the Shorts top bar (the hook is centred, captions sit lower or on the
# facecam seam, so nothing else is drawn there)
RANK_SIZE, RANK_COLOR, RANK_X, RANK_Y = 130, "#FFE500", 44, 0.1
W, H = 1080, 1920
# a script's ranking: "1. LABEL" rows under the title, filled in as the countdown goes
LIST_X, LIST_Y, LIST_STEP, LIST_SIZE = 56, 0.215, 78, 58
RANK_COLORS = ["#FFD84D", "#E5E9F0", "#FFA564"]     # gold, silver, bronze; the rest white
LAND_W, LAND_H = 1920, 1080                         # a long ranking video
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\u2B00-\u2BFF]+")  # the caption font has none: boxes


@dataclass
class CapWord:
    text: str          # as displayed
    start: float       # seconds from the clip start
    end: float
    sentence_start: bool = False
    emphasis: bool = False
    ends_clause: bool = False  # original text ended in . , ? ! ; :


@dataclass
class CapLine:
    words: list[CapWord]
    start: float
    end: float


def ass_path(job_dir: Path, clip: Clip) -> Path:
    return job_dir / CAPTIONS_DIR / f"{clip.id}.ass"


def run(job_dir: Path, cfg: Config, *, report: Reporter | None = None) -> str:
    report = report or (lambda fraction=None, message=None: None)
    out_dir = job_dir / CAPTIONS_DIR
    out_dir.mkdir(exist_ok=True)
    (job_dir / pacing.EDITS_DIR).mkdir(exist_ok=True)
    cfg = with_job_layout(cfg, job_dir)
    sel = load_json(Selection, job_dir / SELECTION)
    t = load_json(Transcript, job_dir / "transcript.json")
    meta = load_json(VideoMeta, job_dir / "meta.json")
    cc = cfg.captions
    wanted, wanted_edits = set(), set()
    n_lines, n_flash, cut_s = 0, 0, 0.0
    for i, c in enumerate(sel.clips):
        report(i / max(len(sel.clips), 1), f"Clip {i + 1}/{len(sel.clips)}")
        keep, flash, n = build_clip(job_dir, cfg, t, meta, c)
        if pacing.edits_path(job_dir, c).exists():  # cuts, a cold open or an effects plan
            wanted_edits.add(pacing.edits_path(job_dir, c).name)
        if keep:
            cut_s += c.duration - pacing.kept_duration(keep, c.duration)
        n_flash += bool(flash)
        n_lines += n
        if ass_path(job_dir, c).exists():
            wanted.add(ass_path(job_dir, c).name)
    for f in out_dir.iterdir():
        if f.name not in wanted:
            f.unlink()
    for f in (job_dir / pacing.EDITS_DIR).iterdir():
        if f.name not in wanted_edits:
            f.unlink()
    parts = [f"{len(sel.clips)} clips"]
    if cc.enabled:
        parts.append(f"{n_lines} caption lines")
    if n_flash:
        parts.append(f"{n_flash} cold open{'s' * (n_flash != 1)}")
    if cfg.pacing.enabled:
        parts.append(f"{cut_s:.0f}s of pauses cut")
    return " · ".join(parts)


def build_clip(job_dir: Path, cfg: Config, t: Transcript, meta: VideoMeta, c: Clip
               ) -> tuple[list[pacing.Span] | None, pacing.Span | None, int]:
    """Pacing + cold open + captions for one clip -> edits/<id>.json and captions/<id>.ass.
    Returns (keep, flash, caption lines); no .ass is left when the clip has neither captions nor a hook."""
    cfg = with_job_layout(cfg, job_dir)
    t = mix.view(t, c)
    cc = cfg.captions
    cv = canvas(cfg, W, H, c)  # tweet card: everything sits inside its video window
    keep = None
    audio = (mix.clip_audio(job_dir, c)
             if cfg.pacing.enabled or cfg.cold_open.enabled else None)
    if cfg.pacing.enabled:
        keep = pacing.keep_segments(spoken_spans(t, c), c.duration, cfg.pacing, audio)
    keep = pacing.story_keep(c, keep)
    flash = pacing.flash_window(c, t, audio, cfg.cold_open) if not c.pieces else None
    lead = flash[1] - flash[0] if flash else 0.0   # the cold open plays before the clip's own timeline

    words = edit_words(clip_words(t, c, cc), keep, c.duration, cc, lead)
    fx = fxmod.plan(c, keep, lead, cfg.style)
    keep_h = source_keep(job_dir, cfg, meta, c)
    pacing.save_edits(job_dir, c, keep, flash, fx.to_dict() if fx.active else None, keep_h)
    if c.landscape:  # 16:9: ordinary subtitle lines
        cc = cc.model_copy(update={"max_words": 6, "max_chars": 34})
    lines = build_lines(words, cc) if cc.enabled else []
    hook = hook_text(c) if cfg.hook.enabled and (c.show_hook or not cfg.hook.auto) else ""
    if cv.framed:
        hook = ""  # the tweet text is the hook
    p = ass_path(job_dir, c)
    if not lines and not hook and not fx.actions and not cfg.style.watermark and not fx.replay \
            and not any(text for _, text in fx.chapters):
        p.unlink(missing_ok=True)
        return keep, flash, 0
    plan, seam, line_y = _placer(job_dir, cfg, meta, c, keep, lead, keep_h)
    line_y = clear_of_notes(line_y, fx.actions, cfg.style, cc)

    if c.landscape:
        text = landscape_ass(lines, cc, cfg.hook, c, fx, cfg.style)
        if not p.exists() or p.read_text() != text:
            p.write_text(text)
        return keep, flash, len(lines)
    if c.format == "ranking":  # the title stays up with the list under it
        hook = ""
    hook_min_y = None
    if hook and plan is not None:  # keep the hook clear of the facecam (corner or top panel) while it shows
        spans = [(0, int(pacing.unmap(min(cfg.hook.duration_s, c.duration), keep) * plan.fps) + 1)]
        if flash:  # the cold open plays first, from the payoff's frames
            spans.append((int(flash[0] * plan.fps), int(flash[1] * plan.fps) + 1))
        bottoms = []
        for sh in plan.shots:
            if not any(sh.start < e and s < sh.end for s, e in spans):
                continue
            if (b := pip_bottom(sh, plan.src_w, plan.src_h, cfg.reframe, H)) is not None:
                bottoms.append(b)
            elif (y := seam(sh)) is not None:  # below the caption line that sits on the seam
                bottoms.append(y + round(cc.size * 0.6))
        hook_min_y = max(bottoms) if bottoms else None
    text = to_ass(lines, cc, hook, cfg.hook, line_y, lead=lead, hook_min_y=hook_min_y,
                  hook_y=c.hook_y if c.hook_y is not None or not hook else clear_hook_y(plan, cfg, c, keep, keep_h),
                  fx=fx, st=cfg.style, title=hook_text(c) if c.format == "ranking" else "", face=hook_emoji(c))
    if not p.exists() or p.read_text() != text:  # unchanged files keep their render cache valid
        p.write_text(text)
    return keep, flash, len(lines)


HOOK_SPOTS = (0.115, 0.755)     # other heights for the hook box: above a face, or under the captions


def clear_hook_y(plan: ReframePlan | None, cfg: Config, c: Clip, keep, keep_h: float = 1.0) -> float | None:
    """Where the hook box goes when its usual place would cover a face in the first seconds (scripts only).
    None = the usual place."""
    if plan is None or not c.format or c.landscape:
        return None
    end = int(pacing.unmap(min(cfg.hook.duration_s, c.duration), keep) * plan.fps) + 1
    crop_w = min(1.0, 9 / 16 * plan.src_h * keep_h / plan.src_w)
    bands: list[tuple[float, float]] = []       # top and bottom of the faces on screen, fractions of the short
    for s in (s for s in plan.samples if s.f < end):
        sh = plan.shot_at(s.f)
        for f in s.faces:
            cx, cy, w, h = f[:4]
            if sh.mode == "duo":
                bands += [((k + (cy - h / 2 - y0) / (y1 - y0)) / 2, (k + (cy + h / 2 - y0) / (y1 - y0)) / 2)
                          for k, (x0, y0, x1, y1) in enumerate(sh.cams) if x0 < cx < x1]
            elif sh.x and h >= 0.1 and abs(cx - sh.x[min(s.f - sh.start, len(sh.x) - 1)]) < crop_w / 2:
                bands.append(((cy - h / 2) / keep_h, (cy + h / 2) / keep_h))
    if not bands:
        return None
    half = (len(wrap(hook_text(c), cfg.hook.max_chars_per_line)) * cfg.hook.size * 1.25 / 2 + 16) / H

    def covered(y: float) -> float:
        return sum(max(0.0, min(b, y + half) - max(a, y - half)) / max(0.01, b - a) for a, b in bands) / len(bands)

    if covered(cfg.hook.position) <= 0.08:
        return None
    return min(HOOK_SPOTS, key=lambda y: (covered(y) > 0.08, HOOK_SPOTS.index(y)))


def source_keep(job_dir: Path, cfg: Config, meta: VideoMeta, c: Clip) -> float:
    """How much of the frame height to draw so the video's own burned-in captions don't show under ours."""
    if not cfg.captions.hide_source:
        return 1.0
    plan = framing.load_plan(job_dir, c, cfg, meta)
    if plan is None or not plan.texts:
        return 1.0
    keep = source_caption_keep(plan)
    if keep < 1 or not caption_band(plan)[1]:
        return keep
    mine = plan_path(job_dir, c)
    return source_caption_keep(plan, [load_json(ReframePlan, p) for p in mine.parent.glob("*.json") if p != mine])


def clear_of_notes(line_y, actions: list[tuple[float, str]], st: StyleCfg, cc: CaptionCfg):
    """line_y, except that a line never moves up onto an action note that is showing (to dodge a sign, say)."""
    def placed(start: float) -> int | None:
        y = line_y(start)
        if y is not None and y - cc.size * 0.6 < st.action_y * H and y < cc.position * H - cc.size * 0.6 \
                and any(t - 0.6 < start < t + st.action_s for t, _ in actions):
            return None
        return y
    return placed


def _placer(job_dir: Path, cfg: Config, meta: VideoMeta, c: Clip, keep: list[pacing.Span] | None, lead: float,
            keep_h: float = 1.0):
    """(framing plan, seam(shot), line_y(start on the output timeline)): where the caption line of each moment
    goes, shared by the burned-in captions and the editor's live preview."""
    cc = cfg.captions
    cv = canvas(cfg, W, H, c)
    plan = framing.load_plan(job_dir, c, cfg, meta)
    if plan is not None:
        plan = plan.model_copy(update={"keep_h": keep_h})
    win_aspect = cv.win[2] / cv.win[3]

    def seam(shot) -> int | None:
        """Stacked facecam shot -> y (canvas px) of the line between the cam panel and the gameplay."""
        if shot.mode == "split" and shot.cams and cfg.reframe.screen_layout == "split":
            frac = shot.split[0] if shot.split else split_panel_frac(shot.cams, meta.width, meta.height, cfg.reframe,
                                                                     win_aspect)
            return cv.y(frac)
        if shot.mode == "duo":  # two people, one above the other: on the line between them
            return cv.y(0.5)
        return None

    def line_y(start: float) -> int | None:
        """Facecam split shot -> caption centred on the seam between cam and screen; otherwise moved off
        any burned-in text it would cover. None = the default position."""
        default = cv.y(cc.position) - round(cc.size * 0.6) if cv.framed else None
        if plan is None:
            return default
        fi = int(pacing.unmap(max(0.0, start - lead), keep) * plan.fps)
        shot = plan.shot_at(fi)
        if (y := seam(shot)) is not None:
            return y
        if cv.framed:  # source text positions aren't mapped into the card window
            return default
        return avoid_y(visible_text_boxes(plan, fi, cfg.reframe), cc)

    return plan, seam, line_y


_transcripts: dict[Path, tuple[float, Transcript]] = {}


def _transcript(job_dir: Path) -> Transcript:
    """transcript.json, kept in memory while unchanged (a day-long stream's is ~12 MB)."""
    p = job_dir / "transcript.json"
    mt = p.stat().st_mtime
    hit = _transcripts.get(p)
    if hit and hit[0] == mt:
        return hit[1]
    t = load_json(Transcript, p)
    _transcripts.clear()  # one job open in the editor at a time: keep just that one
    _transcripts[p] = (mt, t)
    return t


def preview(job_dir: Path, cfg: Config, meta: VideoMeta, c: Clip) -> dict:
    """The captions as they will be burned in, on the clip's own (uncut) timeline, for the editor's live
    preview: same lines, same word timing, same position per line. Line times are clip seconds, y is the
    line's centre as a fraction of the height (None = the default position: bottom edge at `position`)."""
    cfg = with_job_layout(cfg, job_dir)
    cc = cfg.captions
    style = {"enabled": cc.enabled, "position": cc.position, "size": cc.size, "font": cc.font,
             "text_color": cc.text_color, "highlight_color": cc.highlight_color,
             "emphasis_color": cc.emphasis_color, "outline": cc.outline, "shadow": cc.shadow,
             "pop_scale": cc.pop_scale, "lines": []}
    if not cc.enabled or not (job_dir / "transcript.json").exists():
        return style
    keep, flash = pacing.load_edits(job_dir, c)
    if not cfg.pacing.enabled and not c.pieces:
        keep = None
    if not cfg.cold_open.enabled:
        flash = None
    lead = flash[1] - flash[0] if flash else 0.0
    lines = build_lines(edit_words(clip_words(mix.view(_transcript(job_dir), c), c, cc), keep, c.duration, cc, lead), cc)
    _, _, line_y = _placer(job_dir, cfg, meta, c, keep, lead, pacing.load_keep_h(job_dir, c))

    def back(x: float) -> float:  # output timeline -> clip seconds (what the editor's player shows)
        return round(pacing.unmap(max(0.0, x - lead), keep), 3)

    out = []
    for ln in lines:
        y = line_y(ln.start)
        out.append({"start": back(ln.start), "end": back(ln.end), "y": None if y is None else round(y / H, 4),
                    "words": [{"text": w.text, "start": back(w.start), "end": back(w.end), "emphasis": w.emphasis}
                              for w in ln.words]})
    style["lines"] = out
    return style


def refresh_clip(job_dir: Path, cfg: Config, c: Clip) -> None:
    """Rebuild one clip's edits + captions with the current settings (e.g. the cold open was switched off
    after the captions were made: the old .ass is shifted behind a flash that no longer plays)."""
    build_clip(job_dir, cfg, load_json(Transcript, job_dir / "transcript.json"),
               load_json(VideoMeta, job_dir / "meta.json"), c)

def spoken_spans(t: Transcript, clip: Clip) -> list[tuple[float, float]]:
    """(start, end) of every word in the clip, relative to the clip start (for pacing)."""
    return [(max(0.0, w.start - clip.start), w.end - clip.start) for s in t.sentences
            if clip.start_sentence <= s.id <= clip.end_sentence for w in s.words if w.end > clip.start]


def edit_words(words: list[CapWord], keep: list[tuple[float, float]] | None, dur: float,
               cc: CaptionCfg, lead: float = 0.0) -> list[CapWord]:
    """Move caption words onto the output timeline: pauses removed, and `lead` seconds of cold open in front."""
    if not keep and not lead:
        return words
    if keep:  # words inside a cut (a story's dropped lines) are not shown, not squeezed onto the cut point
        words = [w for w in words if any(a - 0.05 <= (w.start + w.end) / 2 <= b + 0.05 for a, b in keep)]
    moved = [CapWord(w.text, pacing.remap(w.start, keep) + lead, pacing.remap(w.end, keep) + lead,
                     w.sentence_start, w.emphasis, w.ends_clause) for w in words]
    return fix_timing(moved, pacing.kept_duration(keep, dur) + lead, cc.min_word_s)


def avoid_y(boxes: list[tuple[float, float, float, float]], cc: CaptionCfg) -> int | None:
    """Centre y (px, 1080x1920 canvas) for a caption line that would cover burned-in text: the nearest free
    spot above or below it inside the safe zone. None = the default position is fine (or nothing fits)."""
    if not boxes or not cc.avoid_text:
        return None
    block = cc.size * 1.25
    bottom = cc.position * H
    top = bottom - block
    m = cc.text_margin

    def covers(t: float, b: float) -> bool:
        return any(y0 * H - m < b and y1 * H + m > t for _, y0, _, y1 in boxes)

    if not covers(top, bottom):
        return None
    lo, hi = cc.safe_top * H + block / 2, cc.safe_bottom * H - block / 2
    cands = [c for _, y0, _, y1 in boxes for c in (y0 * H - m - block / 2, y1 * H + m + block / 2)]
    free = [c for c in cands if lo <= c <= hi and not covers(c - block / 2, c + block / 2)]
    if not free:
        return None
    default = bottom - block / 2
    best = min(free, key=lambda c: abs(c - default))
    return math.ceil(best) if best > default else math.floor(best)   # round away from the text, never into it


def hook_emoji(c: Clip) -> str:
    """The banner's emoji: its own, else the title's."""
    return emoji.first(c.hook_text, c.title)


def hook_text(c: Clip) -> str:
    return " ".join(EMOJI.sub(" ", c.hook_text or c.title or "").split())


# ---------------------------------------------------------------- words (pure)

def clip_words(t: Transcript, clip: Clip, cc: CaptionCfg) -> list[CapWord]:
    """The clip's words, timed relative to the clip, cleaned up for display."""
    off = cc.offset_ms / 1000
    dur = clip.end - clip.start
    words: list[CapWord] = []
    for s in t.sentences:
        if not (clip.start_sentence <= s.id <= clip.end_sentence):
            continue
        for k, w in enumerate(merge_fragments(s.words)):   # also fixes transcripts made before a merge rule
            text = display_text(w.text, cc.uppercase)
            if not text:
                continue
            words.append(CapWord(text, w.start - clip.start + off, w.end - clip.start + off,
                                 sentence_start=k == 0, ends_clause=bool(re.search(r"[.,?!;:]$", w.text.strip()))))
    mark_emphasis(words, clip.emphasis_words)
    if cc.emphasize_numbers:
        for w in words:
            if re.search(r"[$€£₹]|\d", w.text):
                w.emphasis = True
    return fix_timing([w for w in words if w.end > 0 and w.start < dur], dur, cc.min_word_s)


def display_text(text: str, uppercase: bool) -> str:
    """Caption-style text: no trailing , . ; : (keeps ? ! and numbers), safe for ASS."""
    t = text.strip().replace("{", "(").replace("}", ")").replace("\\", "").rstrip(",.;:")
    return t.upper() if uppercase else t


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9$%']", "", s.lower())


def mark_emphasis(words: list[CapWord], phrases: list[str]) -> None:
    """Mark words that form one of Gemini's emphasis phrases (matched as a whole sequence)."""
    norm = [_norm(w.text) for w in words]
    for ph in phrases:
        toks = [x for x in (_norm(p) for p in ph.split()) if x]
        if not toks:
            continue
        for i in range(len(words) - len(toks) + 1):
            if norm[i:i + len(toks)] == toks:
                for w in words[i:i + len(toks)]:
                    w.emphasis = True


def fix_timing(words: list[CapWord], dur: float, min_s: float) -> list[CapWord]:
    """Monotonic starts, inside the clip, every word visible for at least min_s."""
    out: list[CapWord] = []
    for i, w in enumerate(words):
        start = max(0.0, w.start, out[-1].start + 0.01 if out else 0.0)
        nxt = words[i + 1].start if i + 1 < len(words) else dur
        end = min(max(w.end, start + min_s), max(nxt, start + min_s), dur)
        if end <= start:
            continue
        out.append(CapWord(w.text, round(start, 3), round(end, 3), w.sentence_start, w.emphasis, w.ends_clause))
    return out


def build_lines(words: list[CapWord], cc: CaptionCfg, bridge_s: float = 0.5, tail_s: float = 0.2) -> list[CapLine]:
    lines: list[list[CapWord]] = []
    cur: list[CapWord] = []
    for w in words:
        if cur:
            chars = sum(len(x.text) for x in cur) + len(cur) + len(w.text)
            if (len(cur) >= cc.max_words or chars > cc.max_chars or w.sentence_start
                    or w.start - cur[-1].end > cc.pause_s):
                lines.append(cur)
                cur = []
        cur.append(w)
        if w.ends_clause:
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)

    out: list[CapLine] = []
    for i, ws in enumerate(lines):
        nxt = lines[i + 1][0].start if i + 1 < len(lines) else None
        end = ws[-1].end
        # hold the line through short gaps so it doesn't blink off between lines
        end = nxt if nxt is not None and nxt - end <= bridge_s else end + tail_s
        if nxt is not None:
            end = min(end, nxt)
        out.append(CapLine(ws, ws[0].start, round(end, 3)))
    return out


# ---------------------------------------------------------------- ASS (pure)

def _ass_color(hex_rgb: str, alpha: int = 0) -> str:
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ts(s: float) -> str:
    cs = max(0, round(s * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def wrap(text: str, max_chars: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > max_chars:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(cur)
    return lines[:3]


def to_ass(lines: list[CapLine], cc: CaptionCfg, hook: str = "", hc: HookCfg | None = None,
           line_y=None, lead: float = 0.0, hook_min_y: int | None = None, hook_y: float | None = None,
           fx: "fxmod.FxPlan | None" = None, st: StyleCfg | None = None, title: str = "", face: str = "") -> str:
    """face = the emoji at the end of the banner ("" = none)."""
    hc = hc or HookCfg()
    st = st or StyleCfg()
    margin_v = round(H * (1 - cc.position))
    rank_style = ""  # only compilations have it: every other clip's captions file stays as it was
    if title:
        rank_style = (f"Style: Rank,{cc.font},{LIST_SIZE},&H00FFFFFF,&H00FFFFFF,&H00000000,&H60000000,0,0,0,0,100,100,"
                      "0,0,1,7,3,7,0,0,0,1\n")
    elif fx is not None and any(text for _, text in fx.chapters):
        rank_style = (f"Style: Rank,{cc.font},{RANK_SIZE},{_ass_color(RANK_COLOR)},{_ass_color(RANK_COLOR)},"
                      "&H00000000,&H60000000,0,0,0,0,100,100,2,0,1,10,5,8,0,0,0,1\n")
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{cc.font},{cc.size},{_ass_color(cc.text_color)},{_ass_color(cc.text_color)},&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,{cc.outline:g},{cc.shadow:g},2,70,70,{margin_v},1
Style: Hook,{hc.font},{hc.size},{_ass_color(hc.text_color)},{_ass_color(hc.text_color)},{_ass_color(hc.box_color)},&H80000000,0,0,0,0,100,100,0,0,3,16,0,5,60,60,0,1
Style: Act,{cc.font},{st.action_size},{_ass_color(st.action_color)},{_ass_color(st.action_color)},&H00000000,&H50000000,0,0,0,0,100,100,1,0,1,8,4,2,60,60,0,1
Style: Mark,{cc.font},34,&H70FFFFFF,&H70FFFFFF,&H90000000,&H00000000,0,0,0,0,100,100,1,0,1,2,0,5,0,0,0,1
{rank_style}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    hi, em, base = _ass_color(cc.highlight_color), _ass_color(cc.emphasis_color), _ass_color(cc.text_color)
    pop = round(cc.pop_scale * 100)
    events = []
    if hook:
        text = "\\N".join(display_text(x, False) for x in wrap(hook, hc.max_chars_per_line))
        n = text.count("\\N") + 1
        half = round(n * hc.size * 1.25 / 2) + 16  # half the box's height
        if hook_y is not None:  # placed in the editor: exactly there, kept inside the frame
            y = min(max(round(hook_y * H), half), H - half)
        else:
            y = round(hc.position * H)
            if hook_min_y is not None:  # top of the hook box goes below the corner cam
                y = max(y, hook_min_y + 28 + half)
        if face:
            gap, spot = emoji.place(text.split("\\N")[-1], face, hc.font, hc.size, W / 2, y, n)
            text += gap
            events.append(emoji.note(_ts(0.1), _ts(lead + hc.duration_s - 0.12), spot))
        events.append(f"Dialogue: 1,{_ts(0)},{_ts(lead + hc.duration_s)},Hook,,0,0,0,,"
                      f"{{\\an5\\pos({W // 2},{y})\\fad(80,220)\\fscx80\\fscy80\\t(0,160,\\fscx100\\fscy100)}}{text}")
    for line in lines:
        y = line_y(line.start) if line_y else None
        pos = f"{{\\an5\\pos({W // 2},{y})}}" if y is not None else ""
        for i, active in enumerate(line.words):
            a = line.start if i == 0 else active.start
            b = line.words[i + 1].start if i + 1 < len(line.words) else line.end
            if b - a < 0.01:
                continue
            parts = []
            for w in line.words:
                if w is active:  # the spoken word is always the highlight colour; emphasis pops bigger
                    s = round(pop * 1.06) if w.emphasis else pop
                    parts.append(f"{{\\c{hi}\\fscx{s}\\fscy{s}}}{w.text}{{\\r}}")
                elif w.emphasis:
                    parts.append(f"{{\\c{em}}}{w.text}{{\\c{base}}}")
                else:
                    parts.append(w.text)
            events.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Cap,,0,0,0,,{pos}{' '.join(parts)}")
    if title and fx is not None:
        events += ranking_events(title, fx, hc, face)
        fx = fxmod.FxPlan.from_dict({**fx.to_dict(), "chapters": []})
    events += style_events(fx, st, lead, ranks_after=lead + hc.duration_s if hook else 0.0)
    return head + "\n".join(events) + "\n"


def ranking_rows(fx: "fxmod.FxPlan") -> list[tuple[int, str, float]]:
    """(rank, label, output second it is revealed) of a script's countdown."""
    out = []
    for t, text in fx.chapters:
        k, _, label = text.partition("|")
        if k.isdigit():
            out.append((int(k), display_text(EMOJI.sub("", label), True), t))
    return out


def ranking_events(title: str, fx: "fxmod.FxPlan", hc: HookCfg, face: str = "") -> list[str]:
    """Title at the top for the whole short, the numbers under it, each label popping in when its item starts."""
    size = round(hc.size * 0.86)
    lines = [display_text(x, False) for x in wrap(title, hc.max_chars_per_line + 4)][:2]
    note = []
    if face and lines:
        gap, spot = emoji.place(lines[-1], face, hc.font, size, W / 2, round(0.135 * H), len(lines))
        lines[-1] += gap
        note = [emoji.note(_ts(0), _ts(fx.length), spot)]
    out = [*note, f"Dialogue: 1,{_ts(0)},{_ts(fx.length)},Hook,,0,0,0,,{{\\an5\\pos({W // 2},{round(0.135 * H)})\\fs{size}}}"
           + "\\N".join(lines)]
    rows = ranking_rows(fx)
    for k, label, t in rows:
        y = round(LIST_Y * H) + (k - 1) * LIST_STEP
        col = _ass_color(RANK_COLORS[k - 1] if k <= len(RANK_COLORS) else "#FFFFFF")
        pos = f"\\an7\\pos({LIST_X},{y})\\c{col}"
        if t > 0.05:
            out.append(f"Dialogue: 2,{_ts(0)},{_ts(t)},Rank,,0,0,0,,{{{pos}}}{k}.")
        out.append(f"Dialogue: 2,{_ts(t)},{_ts(fx.length)},Rank,,0,0,0,,{{{pos}\\fscx70\\fscy70"
                   f"\\t(0,140,\\fscx108\\fscy108)\\t(140,230,\\fscx100\\fscy100)}}{k}. {label}")
    return out


def landscape_ass(lines: list[CapLine], cc: CaptionCfg, hc: HookCfg, c: Clip, fx: "fxmod.FxPlan", st: StyleCfg) -> str:
    """16:9 ranking video: subtitles low in the frame, "#7 LABEL" top left, the title over the first seconds."""
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {LAND_W}
PlayResY: {LAND_H}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{cc.font},66,{_ass_color(cc.text_color)},{_ass_color(cc.text_color)},&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,5,2,2,120,120,70,1
Style: Hook,{hc.font},78,{_ass_color(hc.text_color)},{_ass_color(hc.text_color)},{_ass_color(hc.box_color)},&H80000000,0,0,0,0,100,100,0,0,3,18,0,8,120,120,70,1
Style: Rank,{cc.font},84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H60000000,0,0,0,0,100,100,0,0,1,8,3,7,60,60,50,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev, rows = [], ranking_rows(fx)
    title = hook_text(c)
    if title:
        ev.append(f"Dialogue: 3,{_ts(0)},{_ts(hc.duration_s)},Hook,,0,0,0,,{{\\fad(80,200)}}{display_text(title, False)}")
    for i, (k, label, t) in enumerate(rows):
        end = rows[i + 1][2] if i + 1 < len(rows) else fx.length
        t = max(t, hc.duration_s) if i == 0 and title else t
        col = _ass_color(RANK_COLORS[k - 1] if k <= len(RANK_COLORS) else "#FFFFFF")
        ev.append(f"Dialogue: 2,{_ts(t)},{_ts(end)},Rank,,0,0,0,,{{\\c{col}\\fad(100,120)}}#{k} {{\\c&HFFFFFF&}}{label}")
    hi = _ass_color(cc.highlight_color)
    for ln in lines:
        for i, w in enumerate(ln.words):
            a = ln.start if i == 0 else w.start
            b = ln.words[i + 1].start if i + 1 < len(ln.words) else ln.end
            if b - a >= 0.01:
                ev.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Cap,,0,0,0,,"
                          + " ".join(f"{{\\c{hi}}}{x.text}{{\\r}}" if x is w else x.text for x in ln.words))
    return head + "\n".join(ev) + "\n"


def style_events(fx: "fxmod.FxPlan | None", st: StyleCfg, lead: float = 0.0, ranks_after: float = 0.0) -> list[str]:
    """Action notes ("*TIPS $1,000*", popping in with a glow), the replay label and the watermark."""
    if fx is None:
        return []
    out = []
    y = round(st.action_y * H)
    glow = "&H00000000"  # black outline (a coloured one washes out on bright scenes), softened a little
    for t, text in fx.actions:
        body = display_text(text, True)
        out.append(f"Dialogue: 2,{_ts(t)},{_ts(min(t + st.action_s, fx.total))},Act,,0,0,0,,"
                   f"{{\\an2\\pos({W // 2},{y})\\3c{glow}\\blur2\\fscx60\\fscy60\\t(0,120,\\fscx112\\fscy112)"
                   f"\\t(120,200,\\fscx100\\fscy100)\\fad(40,160)}}{body}")
    for i, (t, text) in enumerate(fx.chapters):  # a countdown's "#3", until the next moment starts
        if not text:
            continue
        end = fx.chapters[i + 1][0] if i + 1 < len(fx.chapters) else fx.total
        t = max(t, ranks_after)  # not under the hook banner (a wide one reaches the corner)
        if end - t < 0.3:
            continue
        out.append(f"Dialogue: 3,{_ts(t)},{_ts(end)},Rank,,0,0,0,,"
                   f"{{\\an7\\pos({RANK_X},{round(RANK_Y * H)})\\fscx40\\fscy40\\t(0,140,\\fscx115\\fscy115)"
                   f"\\t(140,240,\\fscx100\\fscy100)\\fad(60,120)}}{display_text(text, True)}")
    if fx.replay:
        out.append(f"Dialogue: 2,{_ts(fx.total)},{_ts(fx.length)},Act,,0,0,0,,"
                   f"{{\\an8\\pos({W // 2},{round(0.2 * H)})\\3c{glow}\\blur2\\fad(60,120)}}{fxmod.REPLAY_LABEL}")
    if st.watermark:
        mark = display_text(st.watermark, False)
        out.append(f"Dialogue: 0,{_ts(0)},{_ts(fx.length)},Mark,,0,0,0,,"
                   f"{{\\an5\\pos({W // 2},{round(st.watermark_y * H)})}}{mark}")
    return out
