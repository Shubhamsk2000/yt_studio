"""Mix shorts: moments from all over the video on one timeline of their own."""
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from common import ffmpeg, llm
from shorts import editor, export
from shorts.config import CaptionCfg, Config
from shorts.models import Clip, ClipScores, Selection, Sentence, Transcript, VideoMeta, Word, load_json, save_json
from shorts.stages import captions, fx, mix, sources, story


def _sent(i: int, start: float, text: str, step: float = 0.5) -> Sentence:
    ws = [Word(text=w, start=start + k * step, end=start + (k + 1) * step - 0.05, prob=1.0)
          for k, w in enumerate(text.split())]
    return Sentence(id=i, start=ws[0].start, end=ws[-1].end, text=text, words=ws)


# six incidents, 100 s apart, two lines each (3 s + 3 s)
SS = [_sent(i, (i // 2) * 100 + 10 + (i % 2) * 3.1, f"moment{i // 2} line{i} one two three four") for i in range(12)]
T = Transcript.model_construct(sentences=SS)


def _story(k: int) -> Clip:
    a = k * 100 + 9.9
    return Clip(id=f"s{k}", rank=k, start=a, end=a + 7, start_sentence=2 * k, end_sentence=2 * k + 1, title=f"story {k}",
                hook="h", reason="r", scores=ClipScores(hook=5, standalone=5, payoff=5, energy=5), score=5, text="",
                mode="story", pieces=[[a, a + 7]], beats=["hook"])


def _bits(n: int = 6) -> list[dict]:
    return [{"moment": f"story {k}", "first_id": 2 * k, "last_id": 2 * k + 1, "label": f"label {k}", "score": k}
            for k in range(n)]


def _mix(codes, title="5 craziest moments", **over) -> dict:
    return {"theme": "best", "moments": codes, "title": title, "hook_text": "best bits", "hook_score": 8,
            "standalone_score": 8, "payoff_score": 8, "energy_score": 8, **over}


META = VideoMeta.model_construct(title="t", duration=700.0, fps=30.0, width=320, height=180)


def _pick(answer: dict, n: int = 6) -> list[Clip]:
    return mix.select_mixes([_story(k) for k in range(n)], SS, META, Config(), lambda p, s: answer)


def test_mix_plays_moments_in_the_given_order_on_its_own_timeline():
    (c,) = _pick({"bits": _bits(), "mixes": [_mix(["M4", "M1", "M6", "M2"], "4 craziest moments")]})[:1]
    # four were named, the "best of" mix is filled to five in front of the finale
    assert [int(a // 100) for a, _ in c.segments] == [3, 0, 5, 4, 1]
    assert c.mode == "mix" and c.start == 0 and c.end == pytest.approx(sum(b - a for a, b in c.segments), abs=0.01)
    assert c.pieces[0][0] == 0 and all(x[1] == pytest.approx(y[0], abs=0.01) for x, y in zip(c.pieces, c.pieces[1:]))
    assert [a.text for a in c.actions][:2] == ["#1 LABEL 3", "#2 LABEL 0"]
    assert c.title == "5 craziest moments"          # the count follows what is really in it
    assert c.source_start == pytest.approx(309.92)


def test_themed_mix_is_never_filled_and_repeats_dont_count():
    first = _mix(["M1", "M2", "M3", "M4", "M5"])
    got = _pick({"bits": _bits(), "mixes": [first, _mix(["M6", "M6", "M1", "M2"])]})
    assert len(got) == 1


def test_nearly_the_same_mix_twice_is_dropped():
    got = _pick({"bits": _bits(), "mixes": [_mix(["M1", "M2", "M3", "M4", "M5"]), _mix(["M5", "M4", "M3", "M2"])]})
    assert len(got) == 1


def test_no_mix_without_enough_moments_or_when_switched_off():
    assert _pick({"bits": _bits(3), "mixes": [_mix(["M1", "M2", "M3"])]}) == []
    assert _pick({}, n=3) == []
    cfg = Config()
    cfg = cfg.model_copy(update={"select": cfg.select.model_copy(update={"mix_max": 0})})
    assert mix.select_mixes([_story(k) for k in range(6)], SS, META, cfg, lambda *a: pytest.fail("asked")) == []


def test_title_count_only_touches_the_number_of_moments():
    m = {"moments": [], "title": "Speed's 5 craziest moments of 2026"}
    assert mix.mix_title(m, 4) == "Speed's 4 craziest moments of 2026"
    assert mix.mix_title({"title": "He paid $5 for this 😭"}, 4) == "He paid $5 for this 😭"


def _c() -> Clip:
    return _pick({"bits": _bits(), "mixes": [_mix(["M4", "M1", "M6", "M5", "M2"])]})[0]


def test_captions_follow_the_mix_not_the_source():
    c = _c()
    words = captions.clip_words(mix.view(T, c), c, CaptionCfg())
    said = [w.text for w in words if w.text.startswith("LINE")]
    assert said == ["LINE6", "LINE7", "LINE0", "LINE1", "LINE10", "LINE11", "LINE8", "LINE9", "LINE2", "LINE3"]
    assert words[0].start < 0.2 and words[-1].end <= c.duration + 0.01
    assert all(a.start <= b.start for a, b in zip(words, words[1:]))
    plain = _story(0)
    assert mix.view(T, plain) is T


def test_every_moment_change_flashes_and_shows_its_number():
    c = _c()
    st = Config().style.model_copy(update={"flash": True, "action_captions": True, "sfx": True})
    p = fx.plan(c, [(a, b) for a, b in c.pieces], 0.0, st)
    assert len(p.flashes) == 4 and [x[:2] for _, x in p.actions] == ["#1", "#2", "#3", "#4", "#5"]


def test_a_mix_cant_be_trimmed_and_links_to_its_first_moment():
    c = _c()
    with pytest.raises(ValueError, match="mix"):
        editor.trimmed(T, META, c, 1, 20)
    meta = META.model_copy(update={"source_url": "https://youtube.com/watch?v=x"})
    assert "&t=309s" in export.upload_text(c, meta)


def test_segments_survive_saving(tmp_path: Path):
    c = _c()
    save_json(Selection(source="gemini", clips=[c]), tmp_path / "s.json")
    assert load_json(Selection, tmp_path / "s.json").clips[0].segments == c.segments


def test_stories_are_kept_when_the_mix_call_fails(monkeypatch, tmp_path: Path):
    incs = {"incidents": [{"start_id": 2 * k, "end_id": 2 * k + 1, "title": f"i{k}", "summary": "", "funny_score": 8,
                           "story_score": 8} for k in range(6)]}

    def fake(prompt, schema, **k):
        if schema is mix.SCHEMA:
            raise llm.LLMError("quota")
        if schema is story.INCIDENT_SCHEMA:
            return incs, "m"
        names = [x.split(":")[0] for x in prompt.split("### ")[1:]]
        return {"stories": [{"incident": n, "skip": False, "title": n, "key_id": 2 * int(n[1:]) - 1, "emotion": "funny",
                             "hook_score": 8, "standalone_score": 8, "payoff_score": 8, "energy_score": 8,
                             "pieces": []} | {"pieces": [{"first_id": 0, "last_id": 11, "beat": "build"}]}
                            for n in names]}, "m"
    monkeypatch.setattr(llm, "generate_json", fake)
    t = Transcript.model_construct(sentences=[_sent(i, (i // 2) * 100 + 10 + (i % 2) * 6, SS[i].text) for i in range(12)])
    cfg = Config()
    cfg = cfg.model_copy(update={"select": cfg.select.model_copy(update={"story_min_s": 8, "story_max_s": 30})})
    sel = story.select_stories(t, META, cfg, tmp_path, lambda *a: None)
    assert len(sel.clips) == 6 and all(c.mode == "story" for c in sel.clips)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
@pytest.mark.parametrize("rate,fps", [("30", 30.0), ("60000/1001", 59.94)])
def test_the_joined_file_cuts_exactly_on_every_join(tmp_path: Path, rate: str, fps: float):
    """A grey level per 5 s of source tells which part a frame came from."""
    src = tmp_path / "v.mkv"
    subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                    f"color=black:s=64x36:r={rate}:d=30,geq=lum='16+floor(T/5)*40':cb=128:cr=128", "-f", "lavfi", "-i",
                    "sine=440:d=30", "-c:v", "libx264", "-preset", "ultrafast", "-g", "30", str(src)], check=True)
    parts = [5, 1, 3, 0, 4, 2, 5, 0, 3, 1]
    segs = [[k * 5 + 1.003 + 0.011 * i, k * 5 + 2.51 + 0.017 * i] for i, k in enumerate(parts)]
    total = sum(b - a for a, b in segs)
    c = _c().model_copy(update={"segments": segs, "end": round(total, 3), "id": "mx"})
    meta = VideoMeta.model_construct(title="t", duration=30.0, fps=fps, width=64, height=36, mode="full",
                                     source_deleted=False, file="v.mkv", source_url="")
    assert sources.ensure(tmp_path, meta, Config(), [c]) == (1, 0)
    p, lc = sources.resolve(tmp_path, meta, c)
    assert p.name == "mx.mkv" and lc.start == 0
    assert sorted(f.name for f in p.parent.iterdir()) == ["index.json", "mx.mkv"]   # nothing left behind
    raw = subprocess.run([ffmpeg.require("ffmpeg"), "-v", "error", "-i", str(p), "-vf", "scale=1:1,format=gray", "-f",
                          "rawvideo", "-"], capture_output=True, check=True).stdout
    lv = np.frombuffer(raw, np.uint8).astype(int)
    assert abs(len(lv) - total * fps) <= 1.5
    assert [i for i in range(1, len(lv)) if abs(lv[i] - lv[i - 1]) > 15] == sorted(mix.join_frames(c, fps))
    sound = sources.decode_audio(p)
    assert abs(len(sound) / sources.SR - total) < 0.03


def test_loudness_is_read_in_playing_order(tmp_path: Path):
    x = np.zeros(16000 * 60, np.int16)
    x[16000 * 40:16000 * 42] = 20000
    with wave.open(str(tmp_path / "audio.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000), w.writeframes(x.tobytes())
    c = _c().model_copy(update={"segments": [[40, 42], [5, 7]], "end": 4.0})
    a = mix.clip_audio(tmp_path, c)
    assert a.rms(0.1, 1.9) > 0.5 and a.rms(2.1, 3.9) == 0


def test_a_moment_never_catches_the_next_line():
    ss = [_sent(0, 10, "one two three four"), _sent(1, 12.1, "next words here")]
    (a, b), = mix._spans(ss[:1], ss, 100)
    assert b < 12.1 and a < 10
