#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按视频时长等间隔抽帧：帧数 = min(8, max(3, round(sec/180)))，幂等。

输入: data/videos/*.mp4 + data/taxonomy.json
输出: data/frames/<id>/<秒>.jpg
"""
import argparse
import json
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import DATA, FRAMES, VIDEOS  # noqa: E402


def frames_for(sec):
    return min(8, max(3, round((sec or 0) / 180)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", default=None)
    ap.add_argument("--out", default=str(FRAMES))
    ap.add_argument("--tax", default=str(DATA / "taxonomy.json"))
    a = ap.parse_args()
    tax = json.load(open(a.tax))
    items = [x for x in tax if (a.id is None or x["id"] == a.id)]
    ok = skip = fail = 0
    for x in items:
        vid, sec = x["id"], x.get("sec") or 0
        src = VIDEOS / ("%s.mp4" % vid)
        if not src.exists():
            fail += 1
            continue
        d = pathlib.Path(a.out) / vid
        d.mkdir(parents=True, exist_ok=True)
        n = frames_for(sec)
        for i in range(n):
            t = int(sec * (i + 0.5) / n)
            dst = d / ("%05d.jpg" % t)
            if dst.exists() and dst.stat().st_size > 1000:
                skip += 1
                continue
            r = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(t), "-i", str(src),
                                "-frames:v", "1", "-vf", "scale=960:-2", "-q:v", "3",
                                str(dst), "-y"], capture_output=True)
            if r.returncode == 0 and dst.exists():
                ok += 1
            else:
                fail += 1
    print("ok=%d skip=%d fail=%d" % (ok, skip, fail))


if __name__ == "__main__":
    main()
