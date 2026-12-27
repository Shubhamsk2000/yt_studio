"""Scripts (moment / story / ranking): what is accepted, what the pipeline does with them, the API Claude Code uses
and the quality check (pure parts: no AI, no ffmpeg)."""
import json

import pytest

from shorts import pipeline, server
from shorts.config import Config
from shorts.models import Selection, load_json
from shorts.stages import qa, script

from test_compile import _clip, _project, _ss, _api, ws  # noqa: F401

LINES = _ss([(k * 5.0, k * 5.0 + 4.8, f"line {k} says a few words here") for k in range(60)])
P = lambda a, b=None, **kw: {"first": a, "last": a if b is None else b, **kw}  # noqa: E731
STORY = {"format": "story", "title": "He had no brakes", "hook_text": "No brakes?", "key": 17,
         "parts": [P(16, beat="hook"), P(2, 4, beat="setup"), P(8, 9, beat="build"), P(16, 18, beat="payoff")]}


def _job(ws, writer="claude", formats=("story",), **opts):  # noqa: F811
    d = _project(ws, "vid1", [_clip("old", 0, 30)], LINES, layout={"video_type": "stream", "formats": list(formats),
                                                                    "writer": writer, **opts})
    (d / "selection.json").unlink()
    return d


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(script, "loudness_fn", lambda *a, **k: (None, {}))
    monkeypatch.setattr("shorts.stages.download.load_info", lambda *a, **k: {})


def _meta(d):
    from shorts.models import VideoMeta
    return load_json(VideoMeta, d / "meta.json")


def _apply(d, *clips, dry=False):
    return script.apply(d, _meta(d), Config(), {"clips": list(clips)}, dry=dry)


def test_story_becomes_a_clip_with_its_own_timeline(ws):  # noqa: F811
    d = _job(ws)
    r = _apply(d, STORY)
    assert r["saved"] and not r["problems"]
    c = load_json(Selection, d / "selection.json").clips[0]
    assert c.format == "story" and 30 <= c.duration <= 60 and not c.landscape
    assert c.segments[0][0] >= 79 and c.segments[1][0] < 15        # the hook comes from later on
    assert c.cuts and len(c.parts) == 4


def test_too_long_or_unknown_lines_are_refused_and_nothing_is_saved(ws):  # noqa: F811
    d = _job(ws)
    long = {**STORY, "parts": [P(0, 8), P(10, 18), P(20, 28)]}
    r = _apply(d, STORY, long)
    assert not r["saved"] and r["problems"] and not (d / "selection.json").exists()
    assert not _apply(d, {**STORY, "parts": [P(500), P(501), P(502)]})["saved"]


def test_dry_check_saves_nothing(ws):  # noqa: F811
    d = _job(ws)
    r = _apply(d, STORY, dry=True)
    assert not r["problems"] and not r["saved"] and not (d / "script.json").exists()


def test_long_ranking_is_landscape(ws):  # noqa: F811
    d = _job(ws, formats=("ranking",), ranking_length="long")
    parts = [P(k * 6, k * 6 + 3, label=f"FALL NUMBER {k}") for k in range(8)]
    r = _apply(d, {"format": "ranking", "title": "Top 8 falls", "hook_text": "Wait for one", "parts": parts})
    assert r["saved"], r["problems"]
    c = load_json(Selection, d / "selection.json").clips[0]
    assert c.landscape and 120 <= c.duration <= 240


def test_pipeline_waits_for_claude_then_uses_the_scripts(ws, monkeypatch):  # noqa: F811
    d = _job(ws)
    monkeypatch.setattr(script, "shortlist", lambda *a, **k: script.Shortlist())
    sel, _ = script.run(d, _meta(d), Config(), report=lambda *a, **k: None)
    assert sel is None
    _apply(d, STORY)
    sel, _ = script.run(d, _meta(d), Config(), report=lambda *a, **k: None)
    assert sel.author == "claude" and len(sel.clips) == 1


def test_changed_choices_need_new_scripts(ws, monkeypatch):  # noqa: F811
    d = _job(ws)
    _apply(d, STORY)
    monkeypatch.setattr(script, "shortlist", lambda *a, **k: script.Shortlist())
    (d / "layout.json").write_text(json.dumps({"formats": ["story", "moment"], "writer": "claude"}))
    assert script.run(d, _meta(d), Config(), report=lambda *a, **k: None)[0] is None


def test_api_from_url_to_claudes_scripts(ws, monkeypatch):  # noqa: F811
    c, r = _api()
    J = "/api/shorts/jobs"
    j = c.post(J, json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "video_type": "podcast",
                        "formats": ["story"], "writer": "claude"}).json()
    assert (j["video_type"], j["formats"], j["writer"], j["status"]) == ("podcast", ["story"], "claude", "queued")
    d = ws / j["id"]
    assert c.get(f"{J}/{j['id']}/brief").status_code == 409                       # no transcript yet

    worker = _worker(r)
    monkeypatch.setattr(pipeline, "run", _raise_waiting)
    worker._handle("run", j["id"])
    assert c.get(f"{J}/{j['id']}").json()["status"] == "waiting"

    done = _project(ws, "src", [], LINES)
    for f in ("meta.json", "transcript.json"):
        (d / f).write_text((done / f).read_text())
    assert "TRANSCRIPT" in c.get(f"{J}/{j['id']}/brief").text
    bad = c.put(f"{J}/{j['id']}/script", json={"clips": [{**STORY, "parts": [P(1)]}]}).json()
    assert bad["problems"] and not bad["saved"]
    assert c.get(f"{J}/{j['id']}").json()["status"] == "waiting"
    assert c.put(f"{J}/{j['id']}/script", json={"clips": [STORY]}).json()["saved"]
    assert c.get(f"{J}/{j['id']}").json()["status"] == "queued"
    got = c.get(f"{J}/{j['id']}/clips").json()
    assert got["author"] == "claude" and got["clips"][0]["format"] == "story" and got["clips"][0]["qa"] is None
    assert c.post(f"{J}/{j['id']}/note", json={"text": "looking"}).status_code == 204
    assert "Claude: looking" in c.get(f"{J}/{j['id']}/log").text


def test_plan_change_on_an_old_project(ws):  # noqa: F811
    _project(ws, "vid1", [_clip("old", 0, 30)], LINES)
    c, _ = _api()
    assert c.get("/api/shorts/jobs/vid1").json()["formats"] == []
    assert c.put("/api/shorts/jobs/vid1/plan", json={"writer": "auto"}).status_code == 422
    j = c.put("/api/shorts/jobs/vid1/plan", json={"video_type": "gameplay", "formats": ["ranking"],
                                                   "ranking_length": "long"}).json()
    assert (j["status"], j["video_type"], j["ranking_length"]) == ("queued", "gameplay", "long")


def _raise_waiting(*a, **k):
    raise pipeline.WaitingForClaude("3 scenes")


def _worker(r):
    """The router's own worker (it is a closure of the routes)."""
    for rt in r.routes:
        for cell in rt.endpoint.__closure__ or ():
            if isinstance(cell.cell_contents, server.Worker):
                return cell.cell_contents
    raise AssertionError("no worker")


# ---------------------------------------------------------------- quality check

def _issues(c, **kw):
    a = dict(seconds=45, first=0.2, n=90, faces_n=60, cut=2, empty=0, blurry=5, texts=0, text_n=20) | kw
    return qa.verdict(qa.issues(c, **a))


def test_quality_verdicts():
    c = _clip("a", 0, 45, format="story")
    assert _issues(c)["verdict"] == "ok"
    assert _issues(c, seconds=95)["verdict"] == "fail"
    assert _issues(c, texts=10)["verdict"] == "fail"
    assert _issues(c, cut=30)["verdict"] == "warn"
    assert _issues(c, first=2.0)["verdict"] == "warn"
    assert _issues(_clip("b", 0, 45), seconds=20)["verdict"] == "ok"      # an older clip has no length rule


# ---------------------------------------------------------------- framing details

def _plan(faces, mode="track", **kw):
    from shorts.models import FaceSample, ReframePlan, Shot
    return ReframePlan(key="k", fps=30, n_frames=300, src_w=1920, src_h=1080,
                       shots=[Shot(start=0, end=300, mode=mode, x=[0.5] * 300, **kw)],
                       samples=[FaceSample(f=f, faces=faces) for f in range(0, 120, 5)])


def test_the_hook_box_moves_off_a_face():
    from shorts.stages.captions import clear_hook_y
    c = _clip("a", 0, 10, format="moment", hook_text="This bike really has no brakes")
    at = lambda *f: clear_hook_y(_plan([[*f, 0.9]]), Config(), c, None)  # noqa: E731
    assert at(0.5, 0.5, 0.2, 0.3) is None                 # a face in the middle: the usual place is free
    assert at(0.5, 0.29, 0.1, 0.18) == 0.115              # just under the top: above the head
    assert at(0.5, 0.2, 0.2, 0.4) == 0.755                # a close-up: under the captions
    assert at(0.9, 0.2, 0.2, 0.4) is None                 # not on screen


def test_an_edge_through_a_face_is_no_split_screen():
    from shorts.models import FaceSample
    from shorts.stages.reframe import seam_through_face
    one = [FaceSample(f=k, faces=[[0.51, 0.3, 0.12, 0.3, 0.9]]) for k in range(10)]
    two = [FaceSample(f=k, faces=[[0.3, 0.3, 0.12, 0.3, 0.9], [0.72, 0.3, 0.12, 0.3, 0.9]]) for k in range(10)]
    rc = Config().reframe
    assert seam_through_face(one, 0.5, rc) and not seam_through_face(two, 0.5, rc)


def test_yall_is_one_word():
    from shorts.models import Word
    from shorts.text import merge_fragments
    ws = [Word(text=x, start=k, end=k + 1, prob=1) for k, x in enumerate(["Are", "y", "'all?", "ok"])]
    assert [w.text for w in merge_fragments(ws)] == ["Are", "y'all?", "ok"]


def test_a_short_script_grows_with_its_neighbours_but_keeps_the_hook():
    from shorts.models import VideoMeta
    m = VideoMeta(id="v", title="t", source_url="u", file="f", duration=300, width=1920, height=1080, fps=30)
    s = script.Script.model_validate({**STORY, "parts": [P(30, beat="hook"), P(10), P(20)]})
    got = script.fit(s, LINES, m)
    assert (got.parts[0].first, got.parts[0].last) == (30, 30)
    c, why = script.build(got, LINES, m, Config())
    assert c and 34 <= c.duration <= 45, why
    assert got.parts[1].first <= 10 <= got.parts[1].last


def test_free_ranking_is_cut_around_the_landing_lines():
    from shorts.models import Transcript, VideoMeta
    m = VideoMeta(id="v", title="t", source_url="u", file="f", duration=300, width=1920, height=1080, fps=30)
    t = Transcript(language="en", model="m", duration=300, sentences=LINES)
    scenes = [script.Scene(first=k * 10, last=k * 10 + 9, what="x", payoff=f"line {k * 10 + 6} says a few words here",
                           label=f"FALL {k}") for k in range(6)]
    ask = lambda p, sc: ({"title": "Top 5 falls", "hook_text": "Wait for one", "why": "", "description": "",  # noqa: E731
                          "items": [{"scene": k, "label": f"FALL {k}"} for k in (5, 4, 4, 99, 3, 2, 1)]}, "model")
    got, why, _ = script.write_ranking(scenes, t, m, Config(), "short", None, "", ask)
    assert got and not why
    assert len(got[0].parts) == 5 and got[0].parts[-1].first <= 6 <= got[0].parts[-1].last


def test_a_moment_never_plays_a_line_twice(ws):  # noqa: F811
    d = _job(ws, formats=("moment",))
    r = _apply(d, {**STORY, "format": "moment", "parts": [P(6, 7, beat="hook"), P(2, 9, beat="scene")]})
    assert r["saved"], r["problems"]
    c = load_json(Selection, d / "selection.json").clips[0]
    assert c.segments == sorted(c.segments) and c.text.count("line 6 ") == 1
