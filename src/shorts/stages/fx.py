"""Edit effects on the output timeline (style section): what is done to the picture on top of the cut.

  slow zoom   the picture moves slowly in and out through each scene; it never jumps
  punch-in    a soft push-in on the key moment and on every action note
  soft cuts   the last picture before a cut melts into the next one for a few frames
  replay      the key moment again in slow motion at the end ("*INSTANT REPLAY*")

Pure: the same plan is used by the captions (action notes, replay label) and the renderer (frames, sound).
Times are output seconds (after the edit, the cold-open lead included) unless named otherwise.
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field

from ..config import StyleCfg
from ..models import Clip
from . import pacing, smooth

PUNCH_IN_S, PUNCH_STAY_S, PUNCH_OUT_S = 0.35, 0.7, 0.5
PUNCH_HOLD_S = PUNCH_IN_S + PUNCH_STAY_S + PUNCH_OUT_S
REPLAY_LABEL = "*INSTANT REPLAY*"


@dataclass
class FxPlan:
    total: float                                             # output length of the main part (without replay)
    zoom_keys: list[tuple[float, float]] = field(default_factory=list)  # (scene start, how close it gets)
    punches: list[float] = field(default_factory=list)
    zoom_s: float = 5.0                                      # seconds from the widest to the closest
    blends: list[tuple[float, float]] = field(default_factory=list)     # (t of a cut, how long it melts)
    actions: list[tuple[float, str]] = field(default_factory=list)  # (t, text)
    chapters: list[tuple[float, str]] = field(default_factory=list)  # compilations: (t, label) where a moment starts
    replay: tuple[float, float] | None = None                # clip-relative source seconds
    replay_speed: float = 0.5
    punch_amount: float = 1.0

    @property
    def replay_len(self) -> float:
        return (self.replay[1] - self.replay[0]) / self.replay_speed if self.replay else 0.0

    @property
    def length(self) -> float:
        return self.total + self.replay_len

    def zoom_at(self, t: float) -> float:
        z = 1.0
        if self.zoom_keys:
            k = bisect.bisect_right([a for a, _ in self.zoom_keys], t) - 1
            if k >= 0:
                t0, amount = self.zoom_keys[k]
                z = 1.0 + (amount - 1.0) * (0.5 - 0.5 * math.cos((t - t0) / max(1.0, self.zoom_s) * math.pi))
        for p in self.punches:
            x = t - p
            if 0 <= x < PUNCH_HOLD_S:
                on = min(1.0, x / PUNCH_IN_S, (PUNCH_HOLD_S - x) / PUNCH_OUT_S)
                z += max(0.0, self.punch_amount - z) * (0.5 - 0.5 * math.cos(on * math.pi))
        return z

    def to_dict(self) -> dict:
        from dataclasses import asdict
        d = asdict(self)
        if not d["chapters"]:  # only compilations have them: other clips' edits files stay as they were
            del d["chapters"]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "FxPlan":
        d = dict(d)
        # plans saved before the slow zoom: their steps were jumps, so they get none
        d["zoom_keys"] = [tuple(x) for x in d.get("zoom_keys") or []] if "blends" in d else []
        d["blends"] = [tuple(x) for x in d.get("blends") or []]
        d["actions"] = [tuple(x) for x in d.get("actions") or []]
        d["chapters"] = [tuple(x) for x in d.get("chapters") or []]
        d["replay"] = tuple(d["replay"]) if d.get("replay") else None
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    @property
    def active(self) -> bool:
        return bool(self.zoom_keys or self.punches or self.blends or self.replay)

    def blend_at(self, t: float) -> tuple[int, float]:
        """(which cut, share of the picture before it still showing), (-1, 0) away from the cuts."""
        k = bisect.bisect_right([a for a, _ in self.blends], t + 1e-6) - 1
        if k >= 0:
            t0, n = self.blends[k]
            if t < t0 + n:
                x = (t - t0) / n
                return k, 1.0 - x * x * (3 - 2 * x)
        return -1, 0.0


def plan(c: Clip, keep: list[tuple[float, float]] | None, lead: float, st: StyleCfg) -> FxPlan:
    """keep = kept clip-relative spans (None = all), lead = cold-open seconds in front."""
    dur = c.end - c.start
    total = pacing.kept_duration(keep, dur) + lead
    fx = FxPlan(total=round(total, 3), replay_speed=st.replay_speed,
                punch_amount=st.punch_amount, zoom_s=st.zoom_every_s)

    def out(src_t: float) -> float:  # source seconds -> output seconds
        return pacing.remap(src_t - c.start, keep) + lead

    marks = [(round(t + lead, 3), scene) for t, scene in smooth.joins(c, keep)]
    if lead:
        marks.insert(0, (round(lead, 3), True))
    if st.zoom_cuts:
        fx.zoom_keys = [(t, st.zoom_amount) for t in [0.0, *[t for t, scene in marks if scene]]]
    fx.blends = [(t, n) for t, scene in marks if (n := st.blend_s if scene else st.blend_pause_s) > 0 and t < total - n]

    if c.chapters:  # a compilation: each moment's label shows until the next one starts
        fx.chapters = [(round(out(ch.t), 3), ch.text) for ch in c.chapters if c.start <= ch.t <= c.end]
    if c.key_t is not None and c.start <= c.key_t <= c.end:
        kt = round(out(c.key_t), 3)
        if st.punch_in:
            fx.punches.append(max(0.0, kt - 0.25))
    if st.action_captions:
        for a in c.actions:
            if c.start <= a.t <= c.end and (keep is None or any(x - 0.3 <= a.t - c.start <= y + 0.3 for x, y in keep)):
                t = round(min(out(a.t), max(0.0, total - st.action_s)), 3)
                fx.actions.append((t, a.text))
                if st.punch_in:
                    fx.punches.append(t)
    fx.punches = _spaced(sorted(fx.punches), PUNCH_HOLD_S)
    fx.actions = _spaced_actions(sorted(fx.actions), st.action_s)

    if st.replay and len(c.replay) == 2 and c.replay[1] - c.replay[0] >= 0.6:
        a, b = c.replay[0] - c.start, min(c.replay[1], c.replay[0] + st.replay_max_s) - c.start
        if 0 <= a < b <= dur:
            fx.replay = (round(a, 3), round(b, 3))
    return fx


def _spaced(ts: list[float], gap: float) -> list[float]:
    out: list[float] = []
    for t in ts:
        if not out or t - out[-1] >= gap:
            out.append(t)
    return out


def _spaced_actions(acts: list[tuple[float, str]], gap: float) -> list[tuple[float, str]]:
    out: list[tuple[float, str]] = []
    for t, x in acts:
        if not out or t - out[-1][0] >= gap * 0.8:
            out.append((t, x))
    return out
