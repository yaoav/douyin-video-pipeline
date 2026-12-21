#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 analysis/*.json 展开成两张表：规则索引 + 视频总表（UTF-8-SIG，Excel 可直接打开）。

输出:
  analysis/rules_index.csv
  analysis/videos_index.csv
"""
import csv
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import ANALYSIS  # noqa: E402


def load_recs(out):
    recs = []
    for f in sorted(out.glob("*.json")):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if isinstance(d, dict) and "id" in d and "parse" in d:
            recs.append(d)
    return recs


def main():
    recs = load_recs(ANALYSIS)

    with open(ANALYSIS / "rules_index.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["视频id", "时长s", "标题", "市场", "规则名", "前置", "触发", "方向", "止损",
                    "止盈", "仓位", "他的周期", "可移植周期", "移植判定", "证伪方式", "原文"])
        for d in recs:
            p = d["parse"]
            mk = "/".join(p.get("market") or [])
            for r in (p.get("R") or []):
                w.writerow([d["id"], d.get("sec"), (d.get("title") or "")[:60], mk,
                            r.get("name"), r.get("precondition"), r.get("trigger"), r.get("direction"),
                            r.get("stop"), r.get("target"), r.get("risk"),
                            r.get("timeframe_native"), r.get("timeframe_portable"),
                            r.get("port_level"), r.get("falsifiable"), (r.get("quote") or "")[:80]])

    with open(ANALYSIS / "videos_index.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["视频id", "时长s", "字数", "标题", "市场", "W数", "O数", "R数", "E数",
                    "图表类型", "品种", "图表周期", "摘要"])
        for d in recs:
            p = d["parse"]
            ch = p.get("charts") or []
            types = "/".join(sorted({(c.get("chart_type") or "") for c in ch if c.get("chart_type")}))
            sy = "/".join(sorted({(c.get("symbol") or "") for c in ch if c.get("symbol")}))
            tf = "/".join(sorted({(c.get("timeframe") or "") for c in ch if c.get("timeframe")}))
            w.writerow([d["id"], d.get("sec"), d.get("chars"), (d.get("title") or "")[:60],
                        "/".join(p.get("market") or []),
                        len(p.get("W") or []), len(p.get("O") or []), len(p.get("R") or []),
                        len(p.get("E") or []), types, sy, tf, (p.get("summary") or "")[:120]])

    print("rules rows:", sum(1 for _ in open(ANALYSIS / "rules_index.csv")) - 1)
    print("video rows:", len(recs))


if __name__ == "__main__":
    main()
