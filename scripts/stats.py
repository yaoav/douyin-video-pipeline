#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全量解析结果的统计与质检，输出 analysis/stats.json。"""
import collections
import json
import os
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import ANALYSIS as OUT  # noqa: E402


def main():
    files = []
    for f in sorted(OUT.glob("*.json")):
        if f.name in ("strategies.json", "patterns_raw.json", "stats.json"):
            continue
        files.append(f)

    ok, bad = [], []
    for f in files:
        try:
            d = json.load(open(f))
            if not isinstance(d, dict) or "parse" not in d:
                continue
            if not (d.get("parse") or {}).get("summary"):
                bad.append((str(f), "empty summary"))
            else:
                ok.append(d)
        except Exception as e:
            bad.append((str(f), str(e)[:60]))

    print("== 覆盖 ==")
    print("文件 %d / 合法 %d / 坏 %d" % (len(files), len(ok), len(bad)))

    we = collections.Counter()
    pl = collections.Counter()
    ct = collections.Counter()
    sym = 0
    nrules = 0
    withsym = []
    for d in ok:
        p = d["parse"]
        for k in ("W", "O", "R", "E"):
            if p.get(k):
                we[k] += 1
        nrules += len(p.get("R") or [])
        for r in (p.get("R") or []):
            pl[r.get("port_level") or "空"] += 1
        for c in (p.get("charts") or []):
            ct[c.get("chart_type") or "空"] += 1
        s = [c.get("symbol") for c in (p.get("charts") or []) if (c.get("symbol") or "").strip()]
        if s:
            sym += 1
            withsym.append((d["id"], s[0], (p.get("charts") or [{}])[0].get("timeframe")))

    print("\n== 四层非空率（分母 %d）==" % len(ok))
    for k in ("W", "O", "R", "E"):
        print("  %s: %d (%.1f%%)" % (k, we[k], we[k] * 100.0 / max(1, len(ok))))
    print("R 层规则条目合计: %d" % nrules)
    print("\n== port_level 分布 ==")
    for k, v in pl.most_common():
        print("  %-6s %d" % (k, v))
    print("\n== chart_type 分布 ==")
    for k, v in ct.most_common():
        print("  %-12s %d" % (k, v))
    print("\n== charts 读到品种的视频数: %d / %d = %.1f%% ==" % (sym, len(ok), sym * 100.0 / max(1, len(ok))))
    print("前 15 个:")
    for x in withsym[:15]:
        print("  %s  %s  %s" % x)

    cost = 0.0
    n = pt = ctn = 0
    if (OUT / "cost.jsonl").exists():
        for line in open(OUT / "cost.jsonl"):
            try:
                j = json.loads(line)
                cost += float(j.get("credit") or 0)
                pt += int(j.get("pt") or 0)
                ctn += int(j.get("ct") or 0)
                n += 1
            except Exception:
                pass
    print("\n== 成本 ==")
    print("记录 %d 条, 累计 credit %.2f, 均值 %.3f" % (n, cost, cost / max(1, n)))
    print("prompt %d, completion %d, 合计 %d" % (pt, ctn, pt + ctn))

    if bad:
        print("\n== 坏文件前 10 ==")
        for f, e in bad[:10]:
            print("  %s  %s" % (os.path.basename(f), e))

    json.dump({"ok": len(ok), "bad": len(bad), "rules": nrules, "sym": sym,
               "cost": cost, "pt": pt, "ct": ctn,
               "port": dict(pl), "chart": dict(ct)},
              open(OUT / "stats.json", "w"), ensure_ascii=False, indent=1)
    print("\nstats.json 已写")


if __name__ == "__main__":
    main()
