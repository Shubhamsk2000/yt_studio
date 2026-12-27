"""The source video's own burned-in captions are cropped away (ours replace them)."""
from pathlib import Path

import numpy as np
import pytest

from shorts.config import ReframeCfg
from shorts.models import Clip, ClipScores, ReframePlan, Shot, TextSample
from shorts.stages import pacing
from shorts.stages.canvas import Canvas
from shorts.stages.reframe import source_caption_keep, visible_text_boxes
from shorts.stages.render import Framer


def plan(texts, mode="track", keep_h=1.0) -> ReframePlan:
    shot = Shot(start=0, end=3000, mode=mode, x=[0.5] * 3000, cams=[[0.0, 0.0, 0.3, 0.3]] if mode == "split" else [])
    return ReframePlan(key="k", fps=30, n_frames=3000, src_w=1920, src_h=1080, shots=[shot], keep_h=keep_h,
                       texts=[TextSample(f=i * 30, boxes=b) for i, b in enumerate(texts)])


def cc(i: int) -> list[list[float]]:   # two caption lines, their length changes with the words
    w = 0.35 + (i * 7 % 23) / 100
    return [[0.24, 0.87, w, 0.92], [0.24, 0.93, w + 0.05, 0.98]]


def test_changing_captions_along_the_bottom_are_cut_off():
    k = source_caption_keep(plan([cc(i) if i % 4 else [] for i in range(40)]))
    assert 0.84 < k < 0.87                                   # just above the first line and its dark box


def test_three_line_captions_and_the_limit():
    tall = [cc(i) + ([[0.24, 0.82, 0.4, 0.87]] if i % 5 == 0 else []) for i in range(40)]
    assert source_caption_keep(plan(tall)) == pytest.approx(0.802)
    assert source_caption_keep(plan([[[0.2, 0.755, 0.4 + i / 100, 0.8]] for i in range(20)])) == 0.78


def test_logos_signs_and_clean_videos_are_left_alone():
    assert source_caption_keep(plan([[] for _ in range(40)])) == 1
    assert source_caption_keep(plan([[[0.7, 0.9, 0.95, 0.97]]] * 40)) == 1                   # a logo / HUD: never changes
    assert source_caption_keep(plan([cc(i) if i < 8 else [] for i in range(40)])) == 1       # a sign in one scene
    assert source_caption_keep(plan([[[0.2, 0.3, 0.4 + i / 100, 0.4]] for i in range(40)])) == 1


def test_a_clip_with_a_single_caption_follows_the_rest_of_the_video():
    few = plan([cc(0)] + [[]] * 30)
    full = plan([cc(i) for i in range(30)])
    clean = plan([[]] * 30)
    assert source_caption_keep(few) == 1
    assert source_caption_keep(few, [full, full, clean]) < 0.87
    assert source_caption_keep(few, [full, clean, clean]) == 1
    assert source_caption_keep(clean, [full, full]) == 1     # nothing to hide here: keep the whole picture


@pytest.mark.parametrize("mode", ["track", "fit"])
def test_the_strip_is_not_drawn(mode):
    import cv2
    frame = np.full((1080, 1920, 3), 90, np.uint8)
    frame[int(0.86 * 1080):] = (0, 0, 255)
    cv = Canvas(540, 960, (0, 0, 540, 960))
    red = lambda im: int(((im[..., 2] > 150) & (im[..., 0] < 60)).sum())  # noqa: E731
    shot = plan([], mode).shots[0]
    assert red(Framer(cv, None, ReframeCfg(), cv2)(frame, shot, 0)) > 1000
    out = Framer(cv, None, ReframeCfg(), cv2, keep_h=0.85)(frame, shot, 0)
    assert out.shape == (960, 540, 3) and red(out) == 0


def test_our_captions_no_longer_dodge_text_that_is_gone():
    texts = [[[0.40, 0.88, 0.60, 0.94], [0.45, 0.17, 0.55, 0.255]]]
    out = visible_text_boxes(plan(texts, keep_h=0.85), 0, ReframeCfg())
    assert len(out) == 1 and out[0][1] == pytest.approx(0.2) and out[0][3] == pytest.approx(0.3)


def test_the_crop_is_saved_with_the_edit(tmp_path: Path):
    c = Clip(id="x", rank=1, start=0, end=9, start_sentence=0, end_sentence=1, title="t", hook="h", reason="r", score=5,
             scores=ClipScores(hook=5, standalone=5, payoff=5, energy=5), text="")
    assert pacing.load_keep_h(tmp_path, c) == 1
    pacing.save_edits(tmp_path, c, None, None, None, 0.8)
    assert pacing.load_keep_h(tmp_path, c) == 0.8 and pacing.load_edits(tmp_path, c) == (None, None)
    pacing.save_edits(tmp_path, c, None)
    assert not pacing.edits_path(tmp_path, c).exists()


def test_a_line_never_moves_onto_an_action_note():
    from shorts.config import CaptionCfg, StyleCfg
    from shorts.stages.captions import clear_of_notes
    st, cc = StyleCfg(), CaptionCfg(position=0.6)
    up = clear_of_notes(lambda t: 900, [(5.0, "*FALLS IN*")], st, cc)
    assert up(5.2) is None and up(4.6) is None and up(1.0) == 900 and up(8.0) == 900
    down = clear_of_notes(lambda t: 1400, [(5.0, "*FALLS IN*")], st, cc)
    assert down(5.2) == 1400                                 # below it is fine
