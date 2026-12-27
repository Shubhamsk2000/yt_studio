"""Soft cuts, the emoji on the banner, and a picture that doesn't fill the screen."""

import numpy as np
import pytest

from shorts.config import STYLE_PRESETS, SCRIPT_STYLE, Config, StyleCfg
from shorts.models import Clip, ClipScores, Shot
from shorts.stages import captions, emoji, framing, fx, render, smooth


def clip(**kw):
    base = dict(id="s", rank=1, start=0.0, end=9.0, start_sentence=0, end_sentence=9, title="t", hook="h", reason="r",
                scores=ClipScores(hook=5, standalone=5, payoff=5, energy=5), score=5, text="")
    return Clip(**{**base, **kw})


MIX = dict(segments=[[100, 103], [103.5, 106], [20, 23.5]], pieces=[[0, 3], [3, 5.5], [5.5, 9]], beats=["a", "b", "c"])


def test_no_style_flashes():
    for st in (SCRIPT_STYLE, *STYLE_PRESETS.values()):
        assert "flash" not in st and "sfx" not in st


def test_a_removed_pause_and_a_new_scene_are_told_apart():
    c = clip(**MIX)
    assert smooth.joins(c, [(0, 3), (3, 5.5), (5.5, 9)]) == [(3, False), (5.5, True)]
    p = fx.plan(c, [(0, 3), (3, 5.5), (5.5, 9)], 0.0, StyleCfg(zoom_cuts=True, blend_s=0.17, blend_pause_s=0.1))
    assert p.blends == [(3, 0.1), (5.5, 0.17)] and [t for t, _ in p.zoom_keys] == [0.0, 5.5]


def test_the_zoom_never_jumps_inside_a_scene():
    p = fx.plan(clip(key_t=6.0), None, 0.0, StyleCfg(zoom_cuts=True, punch_in=True))
    z = [p.zoom_at(k / 30) for k in range(270)]
    assert max(abs(a - b) for a, b in zip(z, z[1:])) < 0.02 and max(z) == pytest.approx(1.18)


def test_crossfade_keeps_length_and_level():
    rng = np.random.default_rng(1)
    noise = lambda n: rng.normal(0, 0.1, (n, 2)).astype(np.float32)  # noqa: E731
    out = smooth.crossfade([noise(48000), noise(48000)], [noise(6000)], [noise(6000)])
    assert len(out) == 96000
    rms = [float(np.sqrt(np.mean(out[k:k + 1000] ** 2))) for k in range(40000, 56000, 1000)]
    assert min(rms) > 0.085 and max(rms) < 0.115


def test_the_overlap_stops_at_a_word_that_was_cut_away():
    words = [(0.0, 1.0), (1.05, 2.0)]
    assert smooth.room(words, 1.0, 0.14, True) == pytest.approx(0.05)
    assert smooth.room(words, 5.0, 0.14, True) == 0.14
    assert smooth.room(words, 1.05, 0.14, False) == pytest.approx(0.05)


def test_a_cut_away_picture_melts_into_the_next():
    import cv2
    p = fx.FxPlan(total=2.0, blends=[(1.0, 0.2)])
    d = render.FxDraw(p, 10, cv2)
    seen = [int(d(np.full((4, 4, 3), 0 if k < 10 else 200, np.uint8))[0, 0, 0]) for k in range(20)]
    assert seen[9] == 0 and seen[10] == 0 and 0 < seen[11] < 200 and seen[12] == 200


def test_the_banner_keeps_room_for_its_emoji():
    c = clip(hook_text="Who ate his dumpling? \U0001F95F", title="x \U0001F62D")
    assert captions.hook_text(c) == "Who ate his dumpling?" and captions.hook_emoji(c) == "\U0001F95F"
    assert captions.hook_emoji(clip(title="x \U0001F62D")) == "\U0001F62D"
    text = captions.to_ass([], Config().captions, "Who ate it?", face="\U0001F95F")
    note = next(x for x in text.splitlines() if x.startswith("Comment: "))
    assert "\\h" in text and emoji.STYLE in note and "\U0001F95F" in note or "\\ud83e" in note
    assert "Comment: " not in captions.to_ass([], Config().captions, "Who ate it?")


def test_a_wide_picture_sits_in_the_middle_and_white_is_white():
    import cv2
    rc = Config().reframe
    assert rc.fit_y == 0.5
    y, h = render.wide_band(1.0, 1080, 1920, rc)
    assert y == (1920 - h) / 2
    white = framing.with_background(rc, framing.Framing(background="white"))
    out = render.compose_wide(np.zeros((90, 160, 3), np.uint8), 0.5, 1.0, 108, 192, white, cv2)
    assert out[0].min() == 255 and out[-1].min() == 255 and out[96].max() == 0
    band = render.picture_band(Shot(start=0, end=9, mode="manual", x=[0.5], a=[1.0]), 0, 160, 90, 108, 192, rc)
    assert band == (42, 108)


def test_a_white_background_alone_is_worth_saving():
    assert framing.Framing().empty and not framing.Framing(background="white").empty
