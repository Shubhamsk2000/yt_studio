#!/usr/bin/env python3
"""The Studio's buttons for Claude Code (standard library only). Used by the make-shorts skill.

  new URL [--type stream|gameplay|podcast] [--make moment,story,ranking] [--long] [--channel ID] [--focus TEXT]
  waiting              projects that wait for scripts
  wait ID              until the project needs scripts, is finished or failed (prints what it is)
  brief ID             rules + transcript or shortlist: everything needed to write the scripts
  check ID FILE        check the scripts, save nothing
  script ID FILE       save the scripts and render them
  result ID            one line per short: length, quality check
  sheet ID [CLIP ...]  contact sheet per short (default: only the ones with a warning, and the first)
  note ID TEXT         show the user what you are doing (the project's Activity)
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BASE = os.environ.get("STUDIO_URL", "http://127.0.0.1:8000").rstrip("/") + "/api/shorts"
STUDIO = BASE.removesuffix("/api/shorts")


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw and "json" in r.headers.get("Content-Type", "") else raw
    except urllib.error.HTTPError as e:
        sys.exit(f"{e.code}: {e.read().decode()[:600]}")
    except urllib.error.URLError as e:
        sys.exit(f"The Studio is not running at {STUDIO} ({e.reason})")


def state(j):
    running = next((s for s in j["stages"] if s["status"] == "running"), None)
    return f"{j['id']} {j['status']}" + (f" ({running['key']}: {running.get('message') or ''})" if running else "") \
        + (f" ERROR {j['error']}" if j.get("error") else "") + f" · {j.get('title') or ''}"


def new(a):
    body = {"url": a.url, "video_type": a.type, "formats": a.make.split(","), "writer": "claude",
            "ranking_length": "long" if a.long else "short"}
    if a.channel:
        body["channel"] = a.channel
    if a.focus:
        body["focus"] = a.focus
    print(state(call("POST", "/jobs", body)))


def waiting(_):
    print("\n".join(state(j) for j in call("GET", "/jobs") if j["status"] == "waiting") or "nothing is waiting")


def wait(a):
    while (j := call("GET", f"/jobs/{a.id}"))["status"] in ("queued", "running"):
        time.sleep(10)
    print(state(j))


def scripts(a, dry):
    data = json.load(open(a.file))
    r = call("PUT", f"/jobs/{a.id}/script", {"clips": data["clips"] if isinstance(data, dict) else data, "dry": dry})
    for c in r["clips"]:
        print(f"ok  {c['format']} {c['seconds']:.0f}s · {c['title']}")
    for p in r["problems"]:
        print("FIX", p)
    print("saved, rendering" if r["saved"] else "not saved")


def result(a):
    r = call("GET", f"/jobs/{a.id}/clips")
    for c in r["clips"]:
        q = c.get("qa") or {}
        print(f"{c['id']} {c['format']} {c['duration']:.0f}s {q.get('verdict', 'unchecked')} · {c['title']}"
              + "".join(f"\n    {i['message']}" for i in q.get("issues", [])))


def sheet(a):
    clips = call("GET", f"/jobs/{a.id}/clips")["clips"]
    pick = [c for c in clips if c["id"] in a.clips] if a.clips else \
        [c for i, c in enumerate(clips) if i == 0 or (c.get("qa") or {}).get("verdict") in ("warn", "fail")]
    out = tempfile.mkdtemp(prefix="sheets_")
    for c in pick:
        if not c.get("url"):
            print(c["id"], "is not rendered yet")
            continue
        n = 6 if c.get("landscape") else 12
        size, tile = ("480:-2", "2x3") if c.get("landscape") else ("180:-2", "6x2")
        f = f"{out}/{c['id']}.jpg"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", STUDIO + c["url"], "-vf",
                        f"fps={n / max(c['duration'], 1):.5f},scale={size},tile={tile}", "-frames:v", "1", f], check=True)
        print(f)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("url")
    n.add_argument("--type", default="stream", choices=("stream", "gameplay", "podcast"))
    n.add_argument("--make", default="moment,story,ranking")
    n.add_argument("--long", action="store_true", help="ranking as a 2-4 min 16:9 video")
    n.add_argument("--channel")
    n.add_argument("--focus")
    sub.add_parser("waiting")
    for name in ("wait", "brief", "result", "sheet", "check", "script", "note"):
        s = sub.add_parser(name)
        s.add_argument("id")
        if name in ("check", "script"):
            s.add_argument("file")
        if name == "sheet":
            s.add_argument("clips", nargs="*")
        if name == "note":
            s.add_argument("text", nargs="+")
    a = p.parse_args()
    {"new": new, "waiting": waiting, "wait": wait, "result": result, "sheet": sheet,
     "brief": lambda a: print(call("GET", f"/jobs/{a.id}/brief")),
     "check": lambda a: scripts(a, True), "script": lambda a: scripts(a, False),
     "note": lambda a: call("POST", f"/jobs/{a.id}/note", {"text": " ".join(a.text)})}[a.cmd](a)


if __name__ == "__main__":
    main()
