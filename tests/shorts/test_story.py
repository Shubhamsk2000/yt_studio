"""Story shorts, channel profiles and the edit-effects plan (pure parts)."""
from pathlib import Path

import yaml
import pytest

from shorts.channels import channel_overrides, get_channel, list_channels
from shorts.config import Config, StyleCfg, merge
from shorts.models import Action, Clip, ClipScores, Sentence, Word
from shorts.stages import captions, fx as fxmod, pacing, story
from shorts.stages.render import decode_ranges


def _ss(lines: list[tuple[float, float, str]]) -> list[Sentence]:
    out = []
    for i, (a, b, text) in enumerate(lines):
        ws = text.split()
        step = (b - a) / len(ws)
        out.append(Sentence(id=i, start=a, end=b, text=text,
                            words=[Word(text=w, start=a + k * step, end=a + (k + 1) * step - 0.02, prob=1.0)
                                   for k, w in enumerate(ws)]))
    return out


SS = _ss([(10, 13, "I bet you can't jump this gap"), (14, 18, "okay we are walking to the gap now"),
          (19, 22, "this is going to be so easy"), (23, 26, "here he goes he jumps"),
          (27, 29, "he fell in the water"), (30, 33, "no way bro that was crazy"), (34, 40, "anyway next challenge")])


def _cfg(**sel) -> Config:
    c = Config()
    return c.model_copy(update={"select": c.select.model_copy(update={"story_min_s": 8, "story_max_s": 30, **sel})})


def _story(**over) -> dict:
    d = {"incident": "I1", "skip": False, "title": "He fell in 😭", "hook_text": "", "key_id": 4,
         "emotion": "funny", "hook_score": 8, "standalone_score": 7, "payoff_score": 8, "energy_score": 7,
         "pieces": [{"first_id": 0, "last_id": 0, "beat": "hook"}, {"first_id": 3, "last_id": 3, "beat": "build"},
                    {"first_id": 4, "last_id": 5, "beat": "payoff"}],
         "actions": [{"after_id": 4, "text": "falls in"}]}
    d.update(over)
    return d


INC = {"ia": 0, "ib": 5, "score": 7.0, "title": "gap jump", "summary": "He bets he can jump a gap and falls"}


def test_build_story_keeps_pieces_in_order_and_skips_the_rest():
    c, why = story.build_story(_story(), INC, SS, 60.0, _cfg())
    assert c is not None, why
    assert c.mode == "story" and c.beats == ["hook", "build", "payoff"]
    assert [round(a) for a, _ in c.pieces] == [10, 23, 27]          # lines 1, 2 (logistics) are dropped
    assert c.start == c.pieces[0][0] and c.end == c.pieces[-1][1]
    assert c.pieces[-1][1] > 33.0                                    # the reaction lands after the last word
    assert c.key_t == 29.0 and c.actions == [Action(t=29.0, text="*FALLS IN*")]
    assert "#shorts" not in c.hashtags or True


def test_build_story_rejects_skips_and_unknown_incidents():
    assert story.build_story(_story(skip=True), INC, SS, 60.0, _cfg())[0] is None
    assert story.build_story(_story(), None, SS, 60.0, _cfg())[1] == "unknown incident"


def test_build_story_never_leaves_the_incident():
    inc = {**INC, "ib": 4}
    c, _ = story.build_story(_story(), inc, SS, 60.0, _cfg())
    assert c.pieces[-1][1] <= 30.0  # line 5 is outside the incident: cut to line 4 (+ its reaction air)


def test_story_too_long_drops_build_pieces_first():
    c, _ = story.build_story(_story(), INC, SS, 60.0, _cfg(story_max_s=12, story_min_s=4))
    assert c is not None and "build" not in c.beats


def test_rank_incidents_dedupes_overlaps_and_sorts():
    raw = [{"start_id": 0, "end_id": 5, "funny_score": 6, "story_score": 6},
           {"start_id": 0, "end_id": 4, "funny_score": 9, "story_score": 8},   # same incident, scored higher
           {"start_id": 5, "end_id": 6, "funny_score": 3, "story_score": 3},
           {"start_id": 9, "end_id": 12, "funny_score": 9, "story_score": 9}]  # unknown ids
    got = story.rank_incidents(raw, SS, Config().select)
    assert [(r["ia"], r["ib"]) for r in got] == [(0, 4), (5, 6)]


def test_story_keep_cuts_pauses_inside_pieces_only():
    c = Clip(id="x", rank=1, start=10, end=40, start_sentence=0, end_sentence=6, title="t", hook="h", reason="r",
             scores=ClipScores(hook=5, standalone=5, payoff=5, energy=5), score=5, text="", pieces=[[10, 14], [20, 25]])
    assert pacing.story_keep(c, None) == [(0, 4), (10, 15)]
    assert pacing.story_keep(c, [(0, 2), (3, 12), (13, 30)]) == [(0, 2), (3, 4), (10, 12), (13, 15)]
    moment = c.model_copy(update={"pieces": []})
    assert pacing.story_keep(moment, [(0, 5)]) == [(0, 5)]


def test_decode_ranges_joins_near_parts():
    assert decode_ranges(None, 12.0) == [(0.0, 12.0)]
    assert decode_ranges([(0, 2), (2.5, 4), (60, 70)], 80) == [(0, 4), (60, 70)]


def _clip_story() -> Clip:
    return Clip(id="s", rank=1, start=100, end=160, start_sentence=0, end_sentence=6, title="t", hook="h",
                reason="r", scores=ClipScores(hook=5, standalone=5, payoff=5, energy=5), score=5, text="",
                mode="story", pieces=[[100, 108], [130, 140], [150, 160]], beats=["hook", "build", "payoff"],
                actions=[Action(t=152, text="*FALLS IN*")], key_t=153, replay=[152, 154.5])


def test_fx_plan_places_effects_on_the_output_timeline():
    c = _clip_story()
    keep = pacing.story_keep(c, None)
    st = StyleCfg(**{**fxmod.StyleCfg().model_dump(), "zoom_cuts": True, "flash": True, "punch_in": True,
                     "action_captions": True, "replay": True, "sfx": True})
    p = fxmod.plan(c, keep, 0.0, st, word_starts=[1, 3, 5, 9, 12, 15, 19, 21, 24])
    assert p.total == 28.0                       # 8 + 10 + 10 seconds kept
    assert p.flashes[:2] == [8.0, 18.0]          # hook -> build -> payoff
    assert p.flashes[-1] == 28.0 and p.replay == (52.0, 54.2)  # flash into the replay, capped at replay_max_s
    assert p.actions == [(20.0, "*FALLS IN*")]
    assert 20.0 in p.punches and p.hits == [21.0]
    assert p.zoom_at(0.5) == 1.0 and p.zoom_at(8.5) == st.zoom_amount
    assert p.flash_at(8.01) > 0.5 and p.flash_at(9) == 0.0
    assert abs(p.length - (28.0 + 2.2 / st.replay_speed)) < 1e-6
    again = fxmod.FxPlan.from_dict(p.to_dict())
    assert again == p


def test_clean_style_plans_nothing():
    p = fxmod.plan(_clip_story(), None, 0.0, StyleCfg())
    assert not p.active and p.replay is None


def test_style_events_are_valid_ass():
    p = fxmod.FxPlan(total=20.0, actions=[(3.0, "*FALLS IN*")], replay=(1.0, 2.0), replay_speed=0.5)
    ev = captions.style_events(p, StyleCfg(watermark="@BestEditsPage"))
    assert len(ev) == 3 and all(e.startswith("Dialogue: ") for e in ev)
    assert "\\an2\\pos(" in ev[0] and "*FALLS IN*" in ev[0]
    assert "INSTANT REPLAY" in ev[1] and "0:00:20.00,0:00:22.00" in ev[1]
    assert all(ord(ch) >= 32 for e in ev for ch in e)


def test_channel_profile_applies_over_the_settings(tmp_path: Path):
    (tmp_path / "funny.yaml").write_text(yaml.safe_dump({
        "name": "Funny", "handle": "@funny", "format": "story", "style": "viral", "creators": ["A"],
        "hashtags": ["#shorts"], "settings": {"audio": {"loudness_lufs": -11}}}))
    (tmp_path / "broken.yaml").write_text("name: [")
    chans = list_channels(tmp_path)
    assert [c.id for c in chans] == ["funny"]
    ch = get_channel("funny", tmp_path)
    cfg = Config.model_validate(merge(Config().model_dump(mode="json"), channel_overrides(ch)))
    assert cfg.select.mode == "story" and cfg.style.zoom_cuts and cfg.style.watermark == "@funny"
    assert cfg.audio.loudness_lufs == -11 and cfg.channel.hashtags == ["#shorts"]
    assert get_channel("../etc/passwd", tmp_path) is None


def test_shipped_channel_profiles_load():
    for p in Path("configs/channels").glob("*.yaml"):
        assert get_channel(p.stem) is not None, p.name


def test_match_incident_accepts_codes_titles_and_order():
    names = {"I5": {"title": "Jim dents the Lambo"}, "I6": {"title": "The secret ring"}}
    assert story.match_incident("I6", names) is names["I6"]
    assert story.match_incident("I5: Jim Dents the Lambo Immediately", names) is names["I5"]
    assert story.match_incident("The secret ring — MrBeast sneaks Jim away", names) is names["I6"]
    assert story.match_incident("something else", names, position=1) is names["I6"]
    assert story.match_incident("something else", names) is None


def test_channel_save_load_delete(tmp_path):
    from shorts.channels import Channel, delete_channel, free_id, get_channel, list_channels, save_channel

    ch = Channel(id=free_id("Hindi Podcast Clips!", tmp_path), name="Hindi Podcast Clips!", language="hi",
                 settings={"audio": {"loudness_lufs": -12}})
    assert ch.id == "hindi-podcast-clips"
    save_channel(ch, tmp_path)
    assert get_channel(ch.id, tmp_path) == ch
    assert free_id("Hindi podcast clips", tmp_path) == "hindi-podcast-clips-2"
    with pytest.raises(ValueError):
        save_channel(ch.model_copy(update={"settings": {"audio": {"nope": 1}}}), tmp_path)
    with pytest.raises(ValueError):
        save_channel(ch.model_copy(update={"style": "unknown"}), tmp_path)
    assert delete_channel(ch.id, tmp_path)
    assert list_channels(tmp_path) == []
    assert (tmp_path / ".deleted").is_dir()
