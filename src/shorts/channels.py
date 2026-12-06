"""YouTube channels managed by the studio: data/channels/<id>.yaml, one file per channel (edited on the Channels
page). The first time the studio starts, the starter channels in configs/channels/ are copied there; after that
data/channels is the only source, so the UI's edits never touch files git tracks.

A project belongs to one channel (layout.json "channel"). The channel decides what the AI looks for (niche,
creators), how shorts are cut (format: "moments" or "story"), how they look (style preset) and how they are
titled; its `settings:` override configs/shorts.yaml for its projects only. Adding a channel is adding a file.
"""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from common.paths import CONFIG_DIR, DATA_DIR

STARTER_DIR = CONFIG_DIR / "channels"
CHANNELS_DIR = DATA_DIR / "channels"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
FIELD_ORDER = ["name", "handle", "url", "language", "niche", "creators", "format", "style", "video_type",
               "title_style", "title_examples", "hashtags", "watermark", "sources", "settings"]


class Channel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    handle: str = ""
    url: str = ""
    language: str = "en"              # what the channel's shorts are in (Whisper language: "" = detect)
    niche: str = ""
    creators: list[str] = []
    format: Literal["moments", "story"] = "moments"
    style: str = "clean"              # a config.STYLE_PRESETS name
    video_type: str = ""              # default kind of source video for new projects (config.VIDEO_TYPES)
    title_style: str = ""
    title_examples: list[str] = []
    hashtags: list[str] = []
    watermark: bool = True            # show the handle small on the video
    sources: list[str] = []           # YouTube channels this channel clips from (for finding new videos)
    settings: dict = {}               # overrides of configs/shorts.yaml, same sections


_cache: dict[Path, tuple[float, Channel | None]] = {}


def _folder(folder: Path | None) -> Path:
    """The channels folder; the default one is seeded from configs/channels/ the first time."""
    if folder is not None:
        return folder
    if not CHANNELS_DIR.exists() and STARTER_DIR.is_dir():
        CHANNELS_DIR.mkdir(parents=True, exist_ok=True)
        for p in STARTER_DIR.glob("*.yaml"):
            shutil.copy2(p, CHANNELS_DIR / p.name)
    return CHANNELS_DIR


def _load(p: Path) -> Channel | None:
    try:
        mtime = p.stat().st_mtime
    except FileNotFoundError:
        return None
    hit = _cache.get(p)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        data = yaml.safe_load(p.read_text()) or {}
        ch = Channel.model_validate({"id": p.stem, **data})
    except Exception:  # noqa: BLE001  (a broken file must not take the studio down; health shows it)
        ch = None
    _cache[p] = (mtime, ch)
    return ch


def list_channels(folder: Path | None = None) -> list[Channel]:
    folder = _folder(folder)
    if not folder.is_dir():
        return []
    out = [c for p in sorted(folder.glob("*.yaml")) if (c := _load(p))]
    return out


def broken_channels(folder: Path | None = None) -> list[str]:
    """Channel files that don't load (bad YAML or unknown keys), for the setup checks."""
    folder = _folder(folder)
    if not folder.is_dir():
        return []
    return [p.name for p in sorted(folder.glob("*.yaml")) if _load(p) is None]


def get_channel(channel_id: str, folder: Path | None = None) -> Channel | None:
    if not channel_id or not ID_RE.match(channel_id):
        return None
    return _load(_folder(folder) / f"{channel_id}.yaml")


def slugify(name: str) -> str:
    """A channel id from its name: "Best Edits!" -> "best-edits"."""
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    return s or "channel"


def free_id(name: str, folder: Path | None = None) -> str:
    base = slugify(name)
    folder = _folder(folder)
    cid, n = base, 2
    while (folder / f"{cid}.yaml").exists():
        cid, n = f"{base[:36]}-{n}", n + 1
    return cid


def check_settings(settings: dict) -> None:
    """Raise ValueError when `settings` isn't a valid override of configs/shorts.yaml."""
    from .config import Config, load_config, merge

    if not isinstance(settings, dict):
        raise ValueError("Advanced settings must be a mapping (section: values)")
    try:
        Config.model_validate(merge(load_config().model_dump(mode="json"), settings))
    except Exception as e:  # noqa: BLE001
        first = getattr(e, "errors", lambda: [])()
        if first:
            loc = ".".join(str(x) for x in first[0].get("loc", ()))
            raise ValueError(f"Advanced settings: {loc}: {first[0].get('msg')}") from None
        raise ValueError(f"Advanced settings: {e}") from None


def save_channel(ch: Channel, folder: Path | None = None) -> Channel:
    """Write the channel's file (atomically). Validates the id, the style and the settings."""
    from .config import STYLE_PRESETS

    if not ID_RE.match(ch.id):
        raise ValueError("Channel id: lowercase letters, digits, - and _ only")
    if not ch.name.strip():
        raise ValueError("Give the channel a name")
    if ch.style not in STYLE_PRESETS:
        raise ValueError(f"Unknown style {ch.style!r}")
    check_settings(ch.settings or {})
    data = ch.model_dump(exclude={"id"})
    data = {k: data[k] for k in FIELD_ORDER if k in data and not (k == "settings" and not data[k])}
    folder = _folder(folder)
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{ch.id}.yaml"
    tmp = p.with_suffix(".yaml.tmp")
    header = "# Edited on the Channels page of YT Studio. `settings:` overrides configs/shorts.yaml for this channel.\n\n"
    tmp.write_text(header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=110))
    tmp.replace(p)
    _cache.pop(p, None)
    return ch


def delete_channel(channel_id: str, folder: Path | None = None) -> bool:
    """Move the channel's file to data/channels/.deleted/ (kept, in case). Its projects keep working without it."""
    folder = _folder(folder)
    p = folder / f"{channel_id}.yaml"
    if not ID_RE.match(channel_id) or not p.exists():
        return False
    trash = folder / ".deleted"
    trash.mkdir(exist_ok=True)
    p.replace(trash / f"{channel_id}-{int(time.time())}.yaml")
    _cache.pop(p, None)
    return True


# Starting points for a new channel: the kinds of channels the studio is built for.
TEMPLATES: list[dict] = [
    {"key": "funny-creators", "label": "Funny creator moments", "blurb": "Big YouTubers' funniest incidents as mini stories",
     "channel": {"language": "en", "format": "story", "style": "viral", "video_type": "talking",
                 "niche": "The funniest moments of big YouTubers and streamers: fails, pranks, savage replies and "
                          "chaotic reactions, each told as a complete mini story.",
                 "title_style": "Promise the emotion or the payoff, don't describe the scene. At most 55 characters, "
                                "then 1-2 emojis that match the feeling.",
                 "hashtags": ["#shorts", "#funny"],
                 "settings": {"reframe": {"fit_fraction": 0.9}, "audio": {"loudness_lufs": -11},
                              "cold_open": {"enabled": False}}}},
    {"key": "gameplay", "label": "Gameplay highlights", "blurb": "Clutches, rage and funny moments from streams",
     "channel": {"language": "en", "format": "moments", "style": "viral", "video_type": "gameplay",
                 "niche": "The best gameplay moments from streamers: clutch plays, rage quits, funny fails and big "
                          "reactions.",
                 "title_style": "Say what happened in the game in a few punchy words, then 1-2 emojis.",
                 "hashtags": ["#shorts", "#gaming"]}},
    {"key": "hindi-creators", "label": "Hindi YouTubers", "blurb": "Funny and viral moments from Indian creators",
     "channel": {"language": "hi", "format": "story", "style": "viral", "video_type": "talking",
                 "niche": "The funniest and most viral moments of Indian YouTubers and streamers, each a complete "
                          "mini story.",
                 "title_style": "Short Hinglish titles that promise the payoff, then 1-2 emojis.",
                 "hashtags": ["#shorts", "#funny", "#hindi"]}},
    {"key": "hindi-podcast", "label": "Hindi podcast clips", "blurb": "Strong opinions and stories from Hindi podcasts",
     "channel": {"language": "hi", "format": "moments", "style": "clean", "video_type": "podcast",
                 "niche": "The most interesting answers, stories and hot takes from Hindi podcasts.",
                 "title_style": "Quote or tease the strongest claim, in Hinglish, at most 60 characters.",
                 "hashtags": ["#shorts", "#podcast", "#hindi"]}},
    {"key": "english-podcast", "label": "English podcast clips", "blurb": "Hot takes, advice and stories from podcasts",
     "channel": {"language": "en", "format": "moments", "style": "clean", "video_type": "podcast",
                 "niche": "The most interesting answers, stories and hot takes from English podcasts.",
                 "title_style": "Quote or tease the strongest claim, at most 60 characters.",
                 "hashtags": ["#shorts", "#podcast"]}},
]


def channel_overrides(ch: Channel) -> dict:
    """The config overrides a project of this channel runs with (merged over configs/shorts.yaml + local)."""
    from .config import STYLE_PRESETS

    style = dict(STYLE_PRESETS.get(ch.style, STYLE_PRESETS["clean"]))
    if ch.watermark and ch.handle:
        style["watermark"] = ch.handle
    over: dict = {
        "channel": {"id": ch.id, "name": ch.name, "handle": ch.handle, "language": ch.language, "niche": ch.niche,
                    "creators": ch.creators, "title_style": ch.title_style, "title_examples": ch.title_examples,
                    "hashtags": ch.hashtags},
        "select": {"mode": ch.format},
        "style": style,
    }
    from .config import merge

    return merge(over, ch.settings or {})
