"""Colour emojis on the banner. The caption renderer can only draw one-colour letters, so the captions file keeps
the place free and notes it in a comment line; the renderer puts a small picture there."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from common.paths import PROJECT_ROOT

FONT = PROJECT_ROOT / "assets" / "fonts" / "NotoColorEmoji.ttf"
FONT_PX = 109            # the only size the font has
STYLE = "Emoji"
RUN = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]")


@lru_cache(maxsize=256)
def picture(ch: str):
    """The emoji as an RGBA image without empty edges, or None when the font doesn't have it."""
    from PIL import Image, ImageDraw, ImageFont
    if not FONT.exists():
        return None
    img = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((10, 10), ch, font=ImageFont.truetype(str(FONT), FONT_PX), embedded_color=True)
    box = img.getbbox()
    return img.crop(box) if box else None


def first(*texts: str | None) -> str:
    """The first emoji that can be drawn, looking through the texts in order ("" = none)."""
    for text in texts:
        for ch in RUN.findall(text or ""):
            if picture(ch) is not None:
                return ch
    return ""


@lru_cache(maxsize=8)
def _metrics(family: str):
    """(font at 1000 px, its line height) for measuring text the way the caption renderer scales it."""
    import subprocess
    from PIL import ImageFont
    f = subprocess.run(["fc-match", "-f", "%{file}", family], capture_output=True, text=True).stdout.strip()
    font = ImageFont.truetype(f, 1000)
    return font, sum(font.getmetrics())


def width(text: str, family: str, size: float) -> float:
    """Width of a line in the captions file's units."""
    try:
        font, height = _metrics(family)
    except (OSError, ValueError):
        return len(text) * size * 0.5
    return font.getlength(text) * size / height


def place(text: str, ch: str, family: str, size: float, cx: float, y: float, lines: int) -> tuple[str, dict]:
    """(what to add behind the last line to keep the place free, where the emoji goes) for a centred banner."""
    px = size * 0.86
    space = max(1.0, width("\u00a0", family, size))
    n = max(2, round((px + size * 0.22) / space))
    whole = width(text, family, size) + n * space
    line_y = y + (lines - 1) * size / 2
    return "\\h" * n, {"ch": ch, "x": round(cx + whole / 2 - px / 2, 1), "y": round(line_y, 1), "px": round(px, 1)}


def note(start: str, end: str, spot: dict) -> str:
    """A line the caption renderer skips and the video renderer reads."""
    return f"Comment: 9,{start},{end},{STYLE},,0,0,0,,{json.dumps(spot, separators=(',', ':'))}"


def _seconds(ts: str) -> float:
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def spots(ass: Path | None) -> list[tuple[float, float, dict]]:
    out = []
    for line in (ass.read_text().splitlines() if ass and ass.exists() else []):
        if line.startswith("Comment: ") and f",{STYLE}," in line:
            f = line.split(",", 9)
            out.append((_seconds(f[1]), _seconds(f[2]), json.loads(f[9])))
    return out


def overlays(ass: Path | None, vf: list[str], out_h: int, pics: Path) -> str:
    """The -vf value: the plain filters, then every emoji laid over the finished picture. ffmpeg runs in the
    captions folder, the pictures lie in pics (next to it)."""
    from PIL import Image
    chain = ",".join(vf)
    k = out_h / 1920
    found = [(a, b, s) for a, b, s in spots(ass) if picture(s["ch"]) is not None]
    if not found:
        return chain
    pics.mkdir(exist_ok=True)
    graph, last = [f"[in]{chain}[v0]"], "v0"
    for n, (a, b, s) in enumerate(found):
        img = picture(s["ch"])
        px = max(4, round(s["px"] * k))
        w, h = (px, max(1, round(px * img.height / img.width))) if img.width >= img.height else \
            (max(1, round(px * img.width / img.height)), px)
        f = pics / f"{ord(s['ch']):x}-{w}x{h}.png"
        if not f.exists():
            img.resize((w, h), Image.LANCZOS).save(f)
        nxt = "out" if n == len(found) - 1 else f"v{n + 1}"
        graph.append(f"movie=filename=../{pics.name}/{f.name},format=rgba[e{n}]")
        graph.append(f"[{last}][e{n}]overlay=x={round(s['x'] * k - w / 2)}:y={round(s['y'] * k - h / 2)}:"
                     f"enable='between(t,{a:.2f},{b:.2f})'[{nxt}]")
        last = nxt
    return ";".join(graph)
