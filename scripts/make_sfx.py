"""Synthesize the edit sound effects into assets/sfx/ (whoosh, hit, pop). Made from noise and sine waves here,
so they are ours to use anywhere. Run again to regenerate: .venv/bin/python scripts/make_sfx.py"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 48000
OUT = Path(__file__).resolve().parents[1] / "assets" / "sfx"
rng = np.random.default_rng(7)


def _save(name: str, x: np.ndarray) -> None:
    x = x / (np.max(np.abs(x)) + 1e-9) * 0.9
    OUT.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


def _bandpass(x: np.ndarray, centers: np.ndarray, q: float = 1.2) -> np.ndarray:
    """Time-varying band-pass (state-variable filter), one centre frequency per sample."""
    y = np.zeros_like(x)
    lp = bp = 0.0
    for n in range(len(x)):
        f = 2 * np.sin(np.pi * min(centers[n], SR / 6) / SR)
        hp = x[n] - lp - bp / q
        bp += f * hp
        lp += f * bp
        y[n] = bp
    return y


def whoosh(dur: float = 0.45) -> np.ndarray:
    n = int(SR * dur)
    t = np.linspace(0, 1, n)
    centers = 300 + 2600 * np.sin(np.pi * t) ** 2          # sweeps up, then back down
    env = np.sin(np.pi * t) ** 1.5
    return _bandpass(rng.standard_normal(n), centers) * env


def hit(dur: float = 0.7) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    freq = 38 + 50 * np.exp(-t * 18)                        # a deep boom that drops in pitch
    boom = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 6)
    click = rng.standard_normal(n) * np.exp(-t * 90) * 0.35
    return np.tanh(2.2 * (boom + click))


def pop(dur: float = 0.12) -> np.ndarray:
    n = int(SR * dur)
    t = np.arange(n) / SR
    freq = 320 + 900 * np.exp(-t * 45)
    return np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 30)


if __name__ == "__main__":
    for name, fn in (("whoosh", whoosh), ("hit", hit), ("pop", pop)):
        _save(name, fn())
        print(f"assets/sfx/{name}.wav")
