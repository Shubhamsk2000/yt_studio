"""Compilations: the archive, the moments the AI's answer becomes, the joined timeline, the countdown labels and the
API (pure parts: no AI, no ffmpeg)."""
import json

import pytest
from fastapi.testclient import TestClient

from shorts import config as config_mod, server
from shorts.config import Config, StyleCfg
from shorts.models import Action, Clip, ClipScores, Selection, Sentence, Transcript, VideoMeta, Word, save_json
from shorts.stages import captions, compile as comp, fx as fxmod


def _ss(lines, first_id=0):
    out = []
    for i, (a, b, text) in enumerate(lines):
        ws = text.split()
        step = (b - a) / len(ws)
        out.append(Sentence(id=first_id + i, start=a, end=b, text=text,
                            words=[Word(text=w, start=a + k * step, end=a + (k + 1) * step - 0.02, prob=1.0)
                                   for k, w in enumerate(ws)]))
    return out


def _clip(cid, start, end, score=7.0, **kw):
    return Clip(id=cid, rank=1, start=start, end=end, start_sentence=0, end_sentence=1, title=f"title {cid}",
                hook="", reason="why", scores=ClipScores(hook=7, standalone=7, payoff=7, energy=7), score=score,
                text="text", **kw)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    w = tmp_path / "ws"
    w.mkdir()
    monkeypatch.setattr(Config, "workspace", lambda self: w)
    monkeypatch.setattr(config_mod, "LOCAL", tmp_path / "shorts.local.yaml")
    return w


def _project(ws, vid, clips, sentences, reviews=None, layout=None):
    d = ws / vid
    d.mkdir()
    save_json(VideoMeta(id=vid, title=f"Video {vid}", source_url="https://youtu.be/x", file="v.mp4", duration=600,
                        width=1920, height=1080, fps=30.0), d / "meta.json")
    save_json(Selection(source="gemini", clips=clips), d / "selection.json")
    save_json(Transcript(language="en", model="m", duration=600, sentences=sentences), d / "transcript.json")
    if reviews:
        (d / "reviews.json").write_text(json.dumps(reviews))
    if layout is not None:
        (d / "layout.json").write_text(json.dumps(layout))
    return d


SS = _ss([(10, 12, "watch this jump"), (12.5, 14, "he jumps now"), (15, 16, "he fell in"),
          (16.2, 18, "no way bro"), (40, 42, "much later we talk"), (60, 61, "next thing")])


# ---------------------------------------------------------------- archive

def test_archive_ranks_picks_and_skips_rejected_and_compilations(ws):
    _project(ws, "a", [_clip("x", 10, 18, score=6), _clip("y", 40, 42, score=9)], SS, reviews={"y": "rejected"})
    _project(ws, "b", [_clip("z", 10, 18, score=5.5)], SS, reviews={"z": "approved"}, layout={"channel": "mine"})
    c = _project(ws, "comp-x", [_clip("q", 0, 30, score=10)], SS)
    comp.save(c, comp.Compilation(request=comp.CompRequest(theme="t")))
    cands, videos = comp.archive(ws, "mine")
    assert [(x.key, x.job, x.clip.id) for x in cands] == [("C1", "b", "z"), ("C2", "a", "x")]  # approved + channel
    assert videos == 2
    line = comp.candidate_line(cands[0])
    assert line.startswith('[C1] "title z"') and "approved by the creator" in line


def test_archive_leaves_out_mixes(ws):
    mix = _clip("m", 0, 6, score=10, mode="mix", segments=[[10, 14], [40, 42]], pieces=[[0, 4], [4, 6]])
    _project(ws, "a", [mix, _clip("x", 10, 18)], SS)
    _project(ws, "b", [mix], SS)
    cands, videos = comp.archive(ws, None)
    assert [x.clip.id for x in cands] == ["x"] and videos == 1


# ---------------------------------------------------------------- the cut answer -> moments

def _cands(ws, clip=None):
    _project(ws, "a", [clip or _clip("x", 9.9, 18.2)], SS)
    cands, _ = comp.archive(ws, None)
    return {x.key: x for x in cands}, {"a": Transcript(language="en", model="m", duration=600, sentences=SS)}


def test_moment_is_its_lines_with_air_and_the_reaction(ws):
    short, ts = _cands(ws)
    m = comp.build_moments([{"id": "C1", "first_id": 0, "last_id": 3, "key_id": 2}], short, ts)[0]
    assert m.job == "a" and m.clip == "x" and (m.first_sentence, m.last_sentence) == (0, 3)
    assert m.pieces[0][0] == pytest.approx(10 - comp.LEAD_S)
    assert 18 < m.pieces[-1][1] <= 18 + comp.TAIL_S     # the reaction lands, not into the next line
    assert m.key_t == 16.0 and "he fell in" in m.text


def test_lines_outside_the_pick_or_unknown_ids_are_dropped(ws):
    short, ts = _cands(ws)
    assert comp.build_moments([{"id": "C1", "first_id": 0, "last_id": 4, "key_id": 2}], short, ts) == []
    assert comp.build_moments([{"id": "C9", "first_id": 0, "last_id": 1, "key_id": 1}], short, ts) == []
    two = comp.build_moments([{"id": "C1", "first_id": 0, "last_id": 3, "key_id": 2},
                              {"id": "C1", "first_id": 1, "last_id": 3, "key_id": 2}], short, ts)
    assert len(two) == 1                                  # the same stretch twice


def test_a_too_long_stretch_loses_dead_air_around_its_payoff(ws):
    ss = _ss([(10, 12, "what is he doing"), (14, 15, "that's red hulk"), (17, 18, "oh my god"),
              (30, 31, "what the hell")])
    _project(ws, "a", [_clip("x", 9.9, 31.5)], ss)
    cands, _ = comp.archive(ws, None)
    ts = {"a": Transcript(language="en", model="m", duration=600, sentences=ss)}
    m = comp.build_moments([{"id": "C1", "first_id": 0, "last_id": 3, "key_id": 1}], {"C1": cands[0]}, ts)[0]
    assert (m.first_sentence, m.last_sentence) == (0, 2)  # the line after 12 s of silence goes, the setup stays
    assert comp.total_s([m]) <= comp.MOMENT_MAX_S


def test_story_picks_only_offer_their_pieces(ws):
    short, ts = _cands(ws, _clip("x", 9.9, 18.2, mode="story", pieces=[[9.9, 12.2], [14.9, 18.2]]))
    x = short["C1"]
    assert [s.id for s in comp.lines_of(x, ts["a"])] == [0, 2, 3]
    m = comp.build_moments([{"id": "C1", "first_id": 0, "last_id": 3, "key_id": 2}], short, ts)[0]
    assert len(m.pieces) == 2 and m.pieces[0][1] <= 12.2 and m.pieces[1][0] >= 14.9


def test_fit_total_drops_the_weakest_of_a_countdown():
    ms = [comp.CompMoment(job="a", clip=str(i), video="v", pieces=[[0, 15]], first_sentence=0, last_sentence=0)
          for i in range(5)]
    left = comp.fit_total(ms, "countdown")
    assert comp.total_s(left) <= comp.TOTAL_MAX_S and [m.clip for m in left] == ["2", "3", "4"]
    left = comp.fit_total(ms, "montage")
    assert left[0].clip == "0" and left[-1].clip == "4"   # a montage keeps its opener and its closer


def test_lines_move_to_the_joined_timeline_and_are_renumbered():
    t = Transcript(language="en", model="m", duration=600, sentences=SS)
    out = comp._lines(t, 12.4, 16.1, offset=-12.0, first_id=7)
    assert [s.id for s in out] == [7, 8]
    assert out[0].text == "he jumps now" and out[0].start == pytest.approx(0.5)
    assert out[1].text == "he fell in" and out[1].end == pytest.approx(3.98)


def test_request_key_ignores_spacing_and_case_but_not_a_new_take():
    a = comp.CompRequest(theme="Funniest  Speed")
    assert comp.request_key(a) == comp.request_key(comp.CompRequest(theme="funniest speed"))
    assert comp.request_key(a) != comp.request_key(a.model_copy(update={"take": 1}))
    assert comp.new_id("Funniest Speed moments!", "x").startswith("comp-funniest-speed-moments-")


def test_on_screen_hook_has_no_emojis():
    assert comp._plain("Speed got HUMBLED 😭💀") == "Speed got HUMBLED"


# ---------------------------------------------------------------- countdown labels

def _comp_clip():
    return _clip("c", 0.0, 30.0, mode="story", pieces=[[0.25, 9.0], [9.5, 19.0], [19.5, 29.5]],
                 beats=["hook", "build", "payoff"],
                 chapters=[Action(t=0.25, text="#3"), Action(t=9.5, text="#2"), Action(t=19.5, text="#1")])


def test_chapters_flash_and_label_each_moment():
    st = StyleCfg(flash=True, sfx=True)
    c = _comp_clip()
    keep = [(a - c.start, b - c.start) for a, b in c.pieces]
    fx = fxmod.plan(c, keep, 0.0, st)
    assert [x for _, x in fx.chapters] == ["#3", "#2", "#1"]
    assert fx.chapters[1][0] == pytest.approx(8.75) and fx.chapters[1][0] in fx.flashes
    assert fx.whooshes == fx.flashes
    assert fxmod.FxPlan.from_dict(fx.to_dict()).chapters == fx.chapters
    ass = captions.to_ass([], Config().captions, hook="Top 3 fails", hc=Config().hook, fx=fx, st=st)
    assert "Style: Rank," in ass and ass.count(",Rank,,") == 3
    first = next(l for l in ass.splitlines() if ",Rank,," in l)
    assert first.startswith(f"Dialogue: 3,{captions._ts(Config().hook.duration_s)}")  # after the hook banner


def test_clips_without_chapters_keep_their_files_byte_for_byte():
    """A preview's cache name hashes its captions and edits files: other clips must not change."""
    c = _clip("m", 0.0, 10.0)
    fx = fxmod.plan(c, None, 0.0, StyleCfg())
    assert "chapters" not in fx.to_dict()
    ass = captions.to_ass([], Config().captions, hook="x", hc=Config().hook, fx=fx, st=StyleCfg())
    assert "Rank" not in ass and "\n\n[Events]" in ass


# ---------------------------------------------------------------- layout

def test_layout_is_kept_when_every_moment_shares_it(ws):
    cfg = Config()
    a = _project(ws, "a", [], SS)
    b = _project(ws, "b", [], SS)
    t = _project(ws, "talk", [], SS, layout={"video_type": "talking", "screen_layout": "track"})
    c = ws / "comp"
    c.mkdir()
    (c / "layout.json").write_text(json.dumps({"channel": "mine"}))
    comp.match_layout(c, [a, b], cfg)
    got = json.loads((c / "layout.json").read_text())
    assert got["channel"] == "mine" and got["screen_layout"] == cfg.reframe.screen_layout
    comp.match_layout(c, [a, t], cfg)
    got = json.loads((c / "layout.json").read_text())
    assert got == {"channel": "mine", "screen_layout": "track"}


# ---------------------------------------------------------------- API

def _api():
    import threading
    from collections import deque

    from fastapi import FastAPI
    from common.runner import SerialRunner

    class Idle(SerialRunner):
        def __init__(self):
            self._q = deque()
            self._cv = threading.Condition()
            self.current = None

    app = FastAPI()
    r = server.make_router(Idle(), None)
    app.include_router(r, prefix="/api/shorts")
    return TestClient(app), r


def test_create_edit_and_pick_again(ws):
    c, r = _api()
    assert c.post("/api/shorts/compilations", json={"theme": " a "}).status_code == 422
    j = c.post("/api/shorts/compilations", json={"theme": "funniest  fails", "format": "countdown", "moments": 50}).json()
    assert j["kind"] == "compilation" and j["status"] == "queued" and j["title"] == "funniest fails"
    assert [s["key"] for s in j["stages"]] == ["select", "assemble", "sources", "reframe", "captions", "render"]
    d = ws / j["id"]
    got = c.get(f"/api/shorts/jobs/{j['id']}/compilation").json()
    assert got["request"] == {"theme": "funniest fails", "format": "countdown", "moments": 10, "take": 0}
    assert got["plan"] is None
    assert json.loads((d / "layout.json").read_text()) == {"screen_layout": "track"}
    assert c.put(f"/api/shorts/jobs/{j['id']}/focus", json={"text": "x"}).status_code == 409

    r.store.update(j["id"], status="done")
    j2 = c.put(f"/api/shorts/jobs/{j['id']}/compilation", json={}).json()    # nothing changed: a new take
    assert j2["status"] == "queued" and comp.load(d).request.take == 1
    r.store.update(j["id"], status="done")
    j3 = c.put(f"/api/shorts/jobs/{j['id']}/compilation", json={"theme": "best wins", "moments": None}).json()
    assert j3["title"] == "best wins"
    assert comp.load(d).request.model_dump() == {"theme": "best wins", "format": "countdown", "moments": None, "take": 0}
    r.store.update(j["id"], status="done")
    assert c.post(f"/api/shorts/jobs/{j['id']}/reselect").json()["status"] == "queued"
    assert comp.load(d).request.take == 1
    assert c.put(f"/api/shorts/jobs/{j['id']}/compilation", json={}).status_code == 409   # it's queued


def test_compilation_jobs_reload_with_their_own_stages(ws):
    c, r = _api()
    j = c.post("/api/shorts/compilations", json={"theme": "funniest fails"}).json()
    store = server.JobStore(Config())
    again = store.get(j["id"])
    assert again.kind == "compilation" and again.status == "interrupted"
    assert [s.key for s in again.stages][:2] == ["select", "assemble"]
    assert c.get("/api/shorts/jobs/nope/compilation").status_code == 404
