"""Sound that flows over the cuts: every join gets a short crossfade instead of a dead stop.

The outgoing scene's sound rings on for a moment under the new picture, and the new scene's sound starts just
before it (an L-cut and a J-cut in one, like an editor's audio crossfade). Nothing is added: both come from the
video itself. The overlap never reaches into a word that was cut away, and the length stays exactly the same, so
captions and picture keep their timing. Scenes much louder or quieter than the rest are moved a little towards it.
"""
from __future__ import annotations

import bisect
import subprocess
import wave
from pathlib import Path

import numpy as np

from common import ffmpeg

SR = 48000
CROSS_S = 0.14        # reach on each side of a cut to another scene
CROSS_PAUSE_S = 0.06  # ...and of a pause cut out of one scene
MIN_CROSS_S = 0.012   # always at least this: no click
LEVEL_MAX_DB = 3.0    # a scene's level is moved at most this much

Span = tuple[float, float]


def scene_starts(c) -> list[float]:
    """Clip seconds where a joined clip's next piece of footage starts (its file has other sound on either side)."""
    out, at = [], 0.0
    for a, b in c.segments[:-1]:
        at += b - a
        out.append(round(at, 3))
    return out


def joins(c, keep: list[Span] | None) -> list[tuple[float, bool]]:
    """(output second, is it another scene) of every cut between kept spans."""
    out, at = [], 0.0
    for k, (a, b) in enumerate(keep or []):
        if k:
            out.append((round(at, 3), _jumps(c, keep[k - 1][1], a)))
        at += b - a
    return out


def _source(c, t: float, end: bool) -> float:
    """Clip second -> second of the whole video. At a boundary, `end` picks the piece that ends there."""
    if not c.segments:
        return c.start + t
    at = 0.0
    for k, (a, b) in enumerate(c.segments):
        n = b - a
        if t < at + n - 1e-3 or (end and t <= at + n + 1e-3) or k == len(c.segments) - 1:
            return a + min(max(t - at, 0.0), n)
        at += n
    return t


def _jumps(c, a: float, b: float, near: float = 4.0) -> bool:
    """Is there more than a removed pause between clip second a and b?"""
    d = _source(c, b, False) - _source(c, a, True)
    return d < -0.05 or d > near


def _decode(src: Path, start: float, dur: float) -> np.ndarray:
    pre = min(start, 0.0)
    out = subprocess.run([ffmpeg.require("ffmpeg"), "-nostdin", "-loglevel", "error", "-ss", f"{max(0.0, start):.4f}",
                          "-t", f"{dur + pre:.4f}", "-i", str(src), "-map", "0:a:0", "-ac", "2", "-ar", str(SR),
                          "-f", "f32le", "pipe:1"], capture_output=True)
    x = np.frombuffer(out.stdout, np.float32).reshape(-1, 2)
    n = round(dur * SR)
    lead = np.zeros((round(-pre * SR), 2), np.float32)
    x = np.concatenate([lead, x])[:n]
    return np.concatenate([x, np.zeros((n - len(x), 2), np.float32)])


def _wav(path: Path, a: float, b: float) -> np.ndarray | None:
    """a..b seconds of the whole video's sound (mono 16 kHz), as 48 kHz stereo."""
    if not path.exists() or a < 0 or b - a <= 0:
        return None
    with wave.open(str(path)) as w:
        sr = w.getframerate()
        w.setpos(min(w.getnframes(), int(a * sr)))
        x = np.frombuffer(w.readframes(int((b - a) * sr) + 2), np.int16).astype(np.float32) / 32768
        if w.getnchannels() > 1:
            x = x.reshape(-1, w.getnchannels()).mean(axis=1)
    n = round((b - a) * SR)
    if len(x) < 2 or n < 2:
        return None
    y = np.interp(np.arange(n) * sr / SR, np.arange(len(x)), x).astype(np.float32)
    return np.stack([y, y], 1)


def room(words: list[Span], t: float, want: float, after: bool) -> float:
    """How far sound can reach past a cut at t before it touches a word that isn't in the short."""
    if after:
        k = bisect.bisect_left(words, (t - 0.03, 0.0))
        free = words[k][0] - t if k < len(words) else want
    else:
        k = bisect.bisect_right(words, (t, 1e12)) - 1
        while k >= 0 and words[k][0] >= t - 0.03:
            k -= 1
        free = t - words[k][1] if k >= 0 else want
    return min(want, max(MIN_CROSS_S, free))


def crossfade(parts: list[np.ndarray], tails: list[np.ndarray], leads: list[np.ndarray]) -> np.ndarray:
    """parts joined; at join k, tails[k] continues parts[k] and leads[k] runs into parts[k + 1], equal power."""
    out = np.concatenate(parts).astype(np.float32)
    at = 0
    for k in range(len(parts) - 1):
        at += len(parts[k])
        i = min(len(leads[k]), len(parts[k]))              # samples before the join
        o = min(len(tails[k]), len(parts[k + 1]))          # and after it
        if i + o < 2:
            continue
        th = np.linspace(0, np.pi / 2, i + o, dtype=np.float32)[:, None]
        lead = leads[k][len(leads[k]) - i:]
        out[at - i:at] = out[at - i:at] * np.cos(th[:i]) + lead * np.sin(th[:i])
        out[at:at + o] = out[at:at + o] * np.sin(th[i:]) + tails[k][:o] * np.cos(th[i:])
    return out


def level_gains(levels: list[float | None]) -> list[float]:
    """Gain per scene: half of the way to the middle level, never more than LEVEL_MAX_DB."""
    known = [x for x in levels if x]
    if len(known) < 2:
        return [1.0] * len(levels)
    mid = float(np.median(known))
    out = []
    for x in levels:
        db = 20 * np.log10(mid / x) / 2 if x else 0.0
        out.append(float(10 ** (np.clip(db, -LEVEL_MAX_DB, LEVEL_MAX_DB) / 20)))
    return out


def _loud(x: np.ndarray) -> float | None:
    """How loud the loud half of a scene is (its speech, not its pauses)."""
    n = SR // 10
    if len(x) < 3 * n:
        return None
    r = np.sqrt(np.mean(x[:len(x) // n * n].reshape(-1, n * 2) ** 2, axis=1))
    v = float(np.percentile(r, 75))
    return v if v > 1e-3 else None


def build(src: Path, lc, c, keep: list[Span] | None, wav: Path, words: list[Span], dst: Path) -> Path | None:
    """The clip's edited sound as a WAV (None: nothing is cut, the video's own sound is used).
    lc = the clip on src's timeline, words = the whole transcript's (start, end), sorted."""
    if not keep or len(keep) < 2:
        return None
    edge = scene_starts(c)
    marks = joins(c, keep)
    pad = CROSS_S + 0.02
    raw = [_decode(src, lc.start + a - pad, b - a + 2 * pad) for a, b in keep]
    p = round(pad * SR)
    if not any(np.any(x) for x in raw):
        return None  # no sound track
    lens = [round((b - a) * SR) for a, b in keep]
    parts = [x[p:p + n] for x, n in zip(raw, lens)]
    # one gain per scene
    group = [0]
    for _, scene in marks:
        group.append(group[-1] + scene)
    gains = level_gains([_loud(np.concatenate([x for x, g in zip(parts, group) if g == k])) for k in range(group[-1] + 1)])
    tails, leads = [], []
    for k, (_, scene) in enumerate(marks):
        end, start = keep[k][1], keep[k + 1][0]
        want = CROSS_S if scene else CROSS_PAUSE_S
        s_end, s_start = _source(c, end, True), _source(c, start, False)
        o, i = room(words, s_end, want, True), room(words, s_start, want, False)
        # a joined file has the next scene's sound right behind the cut: the rest comes from the whole video's sound
        tail = _wav(wav, s_end, s_end + o) if any(abs(end - e) < want + 0.02 for e in edge) else \
            raw[k][p + lens[k]:p + lens[k] + round(o * SR)]
        lead = _wav(wav, s_start - i, s_start) if any(abs(start - e) < want + 0.02 for e in edge) else \
            raw[k + 1][p - round(i * SR):p]
        silent = np.zeros((round(MIN_CROSS_S * SR), 2), np.float32)
        tails.append((tail if tail is not None else silent) * gains[group[k]])
        leads.append((lead if lead is not None else silent) * gains[group[k + 1]])
    out = crossfade([x * gains[g] for x, g in zip(parts, group)], tails, leads)
    out = (np.clip(out, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(dst), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(out.tobytes())
    return dst
