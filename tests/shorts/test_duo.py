"""Two people, one above the other (reframe.two_person "stack"), and the dark-studio camera cuts it relies on."""
import cv2
import numpy as np
import pytest

from shorts.config import ReframeCfg
from shorts.models import Clip, FaceSample, ReframePlan, Shot, TextSample, VideoMeta
from shorts.stages import framing, reframe
from shorts.stages.canvas import Canvas
from shorts.stages.reframe import (SeamSum, crop_path, duo_crops, duo_keep, find_people, is_camera_cut, plan_shots,
                                   same_look, visible_text_boxes)
from shorts.stages.render import Framer, compose

FPS = 24.0
CW = 1080 * 9 / 16 / 1920
RC = ReframeCfg(two_person="stack", screen_layout="track")
META = VideoMeta(id="x", title="x", source_url="", duration=10, width=1920, height=1080, fps=FPS, file="x.mkv")
L, R = [0.27, 0.35, 0.15, 0.29, 0.9], [0.73, 0.33, 0.15, 0.30, 0.9]


def samples(*per_sample, step=4, start=0):
    return [FaceSample(f=start + k * step, faces=faces) for k, faces in enumerate(per_sample)]


def plan(ss, n, cuts=(0,), rc=RC, **kw):
    return plan_shots(list(cuts), n, ss, FPS, CW, rc, **kw)


def test_two_people_far_apart_get_a_panel_each_left_on_top():
    s, = plan(samples(*[[R, L]] * 30), 120)
    assert s.mode == "duo" and len(s.cams) == 2 and s.x is None
    (ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1) = s.cams
    assert ax1 <= 0.5 <= bx0                                    # neither reaches into the other's half
    for (x0, y0, x1, y1), f in zip(s.cams, (L, R)):
        assert (x1 - x0) * 1920 / ((y1 - y0) * 1080) == pytest.approx(1080 / 960, rel=0.01)
        assert x0 < f[0] - f[2] / 2 and f[0] + f[2] / 2 < x1    # the whole face
        assert y0 <= f[1] - f[3] * 0.8                          # with its hair
        assert 0.33 < (f[1] - 0.1 * f[3] - y0) / (y1 - y0) < 0.47
        assert 0 <= x0 and x1 <= 1 and 0 <= y0 and y1 <= 1


def test_off_keeps_the_old_layouts():
    s, = plan(samples(*[[R, L]] * 30), 120, rc=ReframeCfg(screen_layout="track"))
    assert s.mode == "fit"


def test_a_person_missed_in_most_samples_still_counts():
    assert plan(samples(*([[R, L]] * 9 + [[R]] * 21)), 120)[0].mode == "duo"
    assert plan(samples(*([[R, L]] * 3 + [[R]] * 27)), 120)[0].mode == "track"


def test_small_background_face_is_not_a_person():
    tiny = [0.2, 0.4, 0.04, 0.08, 0.9]
    assert plan(samples(*[[R, tiny]] * 30), 120)[0].mode == "track"


def test_people_who_fit_one_window_share_it():
    a, b = [0.45, 0.35, 0.08, 0.15, 0.9], [0.57, 0.35, 0.08, 0.15, 0.9]
    assert plan(samples(*[[a, b]] * 30), 120)[0].mode == "track"
    assert plan(samples(*[[a, b]] * 30), 120, seams=[0.5])[0].mode == "duo"  # a split screen: always


def test_one_person_crossing_the_frame_is_not_two():
    s, = plan(samples(*([[L]] * 15 + [[R]] * 15)), 120)
    assert s.mode == "track"


def test_second_person_known_from_the_same_camera():
    wide, close = np.random.default_rng(1).integers(0, 200, (2, 36, 64, 3)).astype(np.float32)
    ss = samples(*[[R, L]] * 30) + samples(*[[R]] * 30, start=120) + samples(*[[R]] * 30, start=240)
    shots = plan(ss, 360, cuts=(0, 120, 240), looks=[wide, close, wide + 1])
    assert [s.mode for s in shots] == ["duo", "track", "duo"]


def test_a_blip_does_not_flip_the_layout():
    one = [0.5, 0.35, 0.15, 0.29, 0.9]
    ss = samples(*[[one]] * 15) + samples(*[[L, R]] * 3, start=60) + samples(*[[one]] * 15, start=72)
    shots = plan(ss, 132, cuts=(0, 60, 72), seams=[None, 0.5, None])
    assert [s.mode for s in shots] == ["track"] * 3
    assert len(shots[1].x) == 12 and shots[1].x[0] - CW / 2 >= 0.5  # the bigger one alone, clear of the seam


def test_panels_stay_off_the_seam_and_hold_the_whole_movement():
    a = np.array([[0.36 + 0.03 * np.sin(k), 0.35, 0.15, 0.3] for k in range(40)])
    b = np.array([[0.64, 0.33, 0.15, 0.3]] * 40)
    (x0, _, x1, _), (bx0, _, bx1, _) = duo_crops(a, b, CW, 0.5)
    assert x1 < 0.5 < bx0
    assert x0 < 0.33 - 0.075 and x1 > 0.39 + 0.075


def seam_of(*frames):
    s = SeamSum()
    for f in frames:
        s.add(f)
    return s.find()


def test_seam_found_where_it_shows_and_only_there():
    img = np.zeros((360, 640), np.uint8)
    img[200:, :320] = 90                                        # a table that ends at the seam, black above
    assert seam_of(img, img) == pytest.approx(0.5, abs=0.005)
    assert seam_of(np.zeros_like(img)) is None
    ramp = np.tile(np.linspace(0, 250, 640).astype(np.uint8), (360, 1))
    assert seam_of(ramp) is None
    noise = np.random.default_rng(0).integers(0, 255, img.shape).astype(np.uint8)
    assert seam_of(noise) is None


def test_dark_cut_is_a_lone_spike():
    calm = [0.004] * 10
    assert is_camera_cut(0.11, calm, 0.25)
    assert is_camera_cut(0.30, [], 0.25)
    assert not is_camera_cut(0.05, calm, 0.25)
    assert not is_camera_cut(0.11, [0.01, 0.03, 0.05, 0.08], 0.25)   # motion building up
    assert not is_camera_cut(0.11, [0.004], 0.25)                    # too little to compare with


def test_same_look():
    a = np.random.default_rng(2).integers(0, 200, (36, 64, 3)).astype(np.float32)
    assert same_look(a, a + 2) and not same_look(a, a[:, ::-1]) and not same_look(a, None)


def test_turned_head_is_centred_behind_the_face():
    left = [*R[:4], 0.9, -0.3]                                  # nose left: the hair is on the right
    g, = find_people(samples(*[[left]] * 4), RC)
    assert np.median(g[:, 1]) > R[0] + 0.02


def test_moving_crop_never_cuts_the_face():
    fr = list(range(0, 48, 4))
    xs = [0.3 if f < 20 else min(0.7, 0.3 + (f - 20) * 0.025) for f in fr]   # faster than the speed limit
    bounds = [(f, x - 0.06, x + 0.06) for f, x in zip(fr, xs)]
    path = crop_path(fr, xs, 48, FPS, CW, RC, bounds)
    assert all(abs(path[f] - x) <= 0.0601 for f, x in zip(fr, xs))


DUO = Shot(start=0, end=10, mode="duo", cams=[[0.05, 0.1, 0.45, 0.732], [0.55, 0.1, 0.95, 0.732]])


@pytest.mark.parametrize("size", [(1080, 1920), (540, 960), (800, 1000)])
def test_compose_shape_and_panels(size):
    w, h = size
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[:, :960] = (255, 0, 0)
    frame[:, 960:] = (0, 0, 255)
    out = compose(frame, DUO, 3, w, h, META, RC, cv2)
    assert out.shape == (h, w, 3) and out.dtype == np.uint8
    assert (out[h // 4] == (255, 0, 0)).all() and (out[3 * h // 4] == (0, 0, 255)).all()
    assert out[h // 2].max() < 40                               # the divider


def test_keep_h_cuts_the_source_captions_off():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[int(0.8 * 1080):] = 255
    low = DUO.model_copy(update={"cams": [[0.0, 0.2, 0.49, 0.974], [0.51, 0.1, 0.95, 0.795]]})
    out = Framer(Canvas(540, 960, (0, 0, 540, 960)), META, RC, cv2, None, 0.78)(frame, low, 0)
    assert out.max() < 40
    assert duo_keep([[0.1, 0.2, 0.4, 0.7]], 0.8) == [[0.1, 0.2, 0.4, 0.7]]
    (x0, y0, x1, y1), = duo_keep([[0.0, 0.1, 0.5, 0.9]], 0.7)   # too tall: smaller, same shape
    assert (y0, y1) == (0.0, 0.7) and (x1 - x0) / (y1 - y0) == pytest.approx(0.5 / 0.8)


def test_editor_and_captions_paths_take_it():
    from shorts.editor import cam_view

    p = ReframePlan(key="k", fps=FPS, n_frames=10, src_w=1920, src_h=1080, shots=[DUO],
                    texts=[TextSample(f=0, boxes=[[0.1, 0.8, 0.9, 0.9]])])
    assert visible_text_boxes(p, 2, RC) == []
    assert cam_view(DUO, META, RC) is None
    assert reframe.effective_plan(p, ReframeCfg(two_person="stack")).shots == [DUO]
    fr = framing.Framing(cam=framing.CamBox(x=0.5, y=0.5, h=0.5))
    assert framing.apply(p, fr).shots == [DUO]
    keyed = framing.apply(p, framing.Framing(keys=[framing.Key(f=2, x=None), framing.Key(f=5, x=0.3)])).shots[0]
    assert keyed.mode == "manual" and len(keyed.x) == 10 and not keyed.cams


def test_caption_line_sits_between_the_panels(tmp_path, monkeypatch):
    from shorts.config import Config
    from shorts.stages import captions

    p = ReframePlan(key="k", fps=FPS, n_frames=10, src_w=1920, src_h=1080, shots=[DUO])
    monkeypatch.setattr(captions.framing, "load_plan", lambda *a: p)
    c = Clip.model_construct(id="c", start=0.0, end=1.0, title="t", hook_text="")
    _, seam, line_y = captions._placer(tmp_path, Config(), META, c, None, 0.0)
    assert seam(DUO) == 960 and line_y(0.1) == 960
