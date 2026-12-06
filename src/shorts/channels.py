"""YouTube channels managed by the studio: configs/channels/<id>.yaml, one file per channel.

A project belongs to one channel (layout.json "channel"). The channel decides what the AI looks for (niche,
creators), how shorts are cut (format: "moments" or "story"), how they look (style preset) and how they are
titled; its `settings:` override configs/shorts.yaml for its projects only. Adding a channel is adding a file.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from common.paths import CONFIG_DIR

CHANNELS_DIR = CONFIG_DIR / "channels"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")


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
    folder = folder or CHANNELS_DIR
    if not folder.is_dir():
        return []
    out = [c for p in sorted(folder.glob("*.yaml")) if (c := _load(p))]
    return out


def broken_channels(folder: Path | None = None) -> list[str]:
    """Channel files that don't load (bad YAML or unknown keys), for the setup checks."""
    folder = folder or CHANNELS_DIR
    if not folder.is_dir():
        return []
    return [p.name for p in sorted(folder.glob("*.yaml")) if _load(p) is None]


def get_channel(channel_id: str, folder: Path | None = None) -> Channel | None:
    if not channel_id or not ID_RE.match(channel_id):
        return None
    return _load((folder or CHANNELS_DIR) / f"{channel_id}.yaml")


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
