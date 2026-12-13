"""Edit effects on the output timeline (style section): what the big edit channels do on top of the cut.

  zoom cuts   the zoom alternates (1.0 / zoom_amount) at every cut, and inside a long shot at a word gap every
              few seconds, so jump cuts look deliberate and the picture keeps changing
  punch-in    a quick push-in on the key moment and on every action note
  flash       a white flash where the story changes beat (hook -> build -> payoff) and before the replay
  sfx         a whoosh on every flash, a hit on the key moment, a pop for each action note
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
from . import pacing

PUNCH_RAMP_S = 0.12
PUNCH_HOLD_S = 1.1
REPLAY_LABEL = "*INSTANT REPLAY*"


@dataclass
class FxPlan:
    total: float                                             # output length of the main part (without replay)
    zoom_keys: list[tuple[float, float]] = field(default_factory=list)  # (t, zoom) steps, sorted
    punches: list[float] = field(default_factory=list)
    flashes: list[float] = field(default_factory=list)
    whooshes: list[float] = field(default_factory=list)
    hits: list[float] = field(default_factory=list)
    pops: list[float] = field(default_factory=list)
    actions: list[tuple[float, str]] = field(default_factory=list)  # (t, text)
    chapters: list[tuple[float, str]] = field(default_factory=list)  # compilations: (t, label) where a moment starts
    replay: tuple[float, float] | None = None                # clip-relative source seconds
    replay_speed: float = 0.5
    flash_s: float = 0.08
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
                z = self.zoom_keys[k][1]
        for p in self.punches:
            if p <= t < p + PUNCH_HOLD_S:
                ramp = min(1.0, (t - p) / PUNCH_RAMP_S)
                z = max(z, 1.0 + (self.punch_amount - 1.0) * (0.5 - 0.5 * math.cos(ramp * math.pi)))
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
        d["zoom_keys"] = [tuple(x) for x in d.get("zoom_keys") or []]
        d["actions"] = [tuple(x) for x in d.get("actions") or []]
        d["chapters"] = [tuple(x) for x in d.get("chapters") or []]
        d["replay"] = tuple(d["replay"]) if d.get("replay") else None
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    @property
    def active(self) -> bool:
        return bool(self.zoom_keys or self.punches or self.flashes or self.replay or self.whooshes or self.hits
                    or self.pops)

    def flash_at(self, t: float) -> float:
        """White overlay strength 0-1 (fades out over flash_s)."""
        for f in self.flashes:
            if f <= t < f + self.flash_s:
                return 0.85 * (1 - (t - f) / self.flash_s)
        return 0.0


def plan(c: Clip, keep: list[tuple[float, float]] | None, lead: float, st: StyleCfg,
         word_starts: list[float] | None = None) -> FxPlan:
    """keep = kept clip-relative spans (None = all), lead = cold-open seconds in front, word_starts = output
    times where words start (zoom changes inside long shots land there)."""
    dur = c.end - c.start
    total = pacing.kept_duration(keep, dur) + lead
    fx = FxPlan(total=round(total, 3), replay_speed=st.replay_speed, flash_s=st.flash_s,
                punch_amount=st.punch_amount)

    def out(src_t: float) -> float:  # source seconds -> output seconds
        return pacing.remap(src_t - c.start, keep) + lead

    # every cut on the output timeline: the joins between kept spans, and where the cold open hands over
    cuts = sorted({round(out(c.start + a), 3) for a, _ in (keep or [])[1:]} | ({round(lead, 3)} if lead else set()))
    beat_cuts = []
    if c.pieces and c.beats:
        for k in range(1, len(c.pieces)):
            if c.beats[k] != c.beats[k - 1]:
                beat_cuts.append(round(out(c.pieces[k][0]), 3))

    if st.zoom_cuts:
        bounds = [0.0, *[x for x in cuts if 0 < x < total], total]
        starts = sorted(word_starts or [])
        keys: list[float] = []
        for a, b in zip(bounds, bounds[1:]):
            keys.append(a)
            t = a
            while b - t > st.zoom_every_s * 1.4:  # long shot: change the zoom at a word near every zoom_every_s
                target = t + st.zoom_every_s
                near = [w for w in starts if t + 1.0 < w < b - 1.0]
                t = min(near, key=lambda w: abs(w - target)) if near else target
                keys.append(round(t, 3))
        fx.zoom_keys = [(k, 1.0 if i % 2 == 0 else st.zoom_amount) for i, k in enumerate(keys)]

    if c.chapters:  # a compilation: each moment's label shows until the next one starts
        fx.chapters = [(round(out(ch.t), 3), ch.text) for ch in c.chapters if c.start <= ch.t <= c.end]
        beat_cuts = sorted(set(beat_cuts) | {t for t, _ in fx.chapters})
    if st.flash:
        fx.flashes = [t for t in beat_cuts if 0.3 < t < total - 0.3]
    if c.key_t is not None and c.start <= c.key_t <= c.end:
        kt = round(out(c.key_t), 3)
        if st.punch_in:
            fx.punches.append(max(0.0, kt - 0.25))
        if st.sfx:
            fx.hits.append(kt)
    if st.action_captions:
        for a in c.actions:
            if c.start <= a.t <= c.end and (keep is None or any(x - 0.3 <= a.t - c.start <= y + 0.3 for x, y in keep)):
                t = round(min(out(a.t), max(0.0, total - st.action_s)), 3)
                fx.actions.append((t, a.text))
                if st.punch_in:
                    fx.punches.append(t)
                if st.sfx:
                    fx.pops.append(t)
    fx.punches = _spaced(sorted(fx.punches), PUNCH_HOLD_S)
    fx.actions = _spaced_actions(sorted(fx.actions), st.action_s)

    if st.replay and len(c.replay) == 2 and c.replay[1] - c.replay[0] >= 0.6:
        a, b = c.replay[0] - c.start, min(c.replay[1], c.replay[0] + st.replay_max_s) - c.start
        if 0 <= a < b <= dur:
            fx.replay = (round(a, 3), round(b, 3))
            if st.flash:
                fx.flashes.append(round(total, 3))
    if st.sfx:
        fx.whooshes = sorted(fx.flashes)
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
