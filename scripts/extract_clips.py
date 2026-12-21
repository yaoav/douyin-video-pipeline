#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从纯文本转写稿中定位「可量化规则」片段（关键词前后窗口），输出 data/text/clips.json。

用法:
  python3 scripts/extract_clips.py
"""
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import STATE, TEXT  # noqa: E402

OUT = TEXT / "clips.json"

KW = {
    "入场": r"(入场|进场|开仓|做多|做空|买入|卖出|下单|建仓|进场位)",
    "出场": r"(出场|离场|平仓|止盈|止损|减仓|加仓|保本|移动止损|推止损)",
    "参数": r"(\d+\s*(根|条|个点|美元|美金|倍|%|分钟|小时|天)|百分之|一成|两成|三分之一|一半)",
    "结构": r"(均线|EMA|MA|ATR|RSI|MACD|布林|斐波那契|支撑|阻力|前高|前低|通道|颈线|斜率|箱体)",
    "量价": r"(成交量|放量|缩量|盘口|挂单|吃单|订单流|delta|流动性|插针|假突破|扫单)",
    "条件": r"(如果|只要|当.*时候|一旦|必须|前提|才|别|不要|千万)",
}
PAT = {k: re.compile(v, re.I) for k, v in KW.items()}

WIN = 110


def main():
    q_path = STATE / "dl_queue.json"
    q = {}
    if q_path.exists():
        q = {x["id"]: x for x in json.loads(q_path.read_text())}
    out = []
    for f in sorted(TEXT.glob("*.txt")):
        aid = f.stem
        text = f.read_text(encoding="utf-8")
        if len(text) < 50:
            continue
        spans = []
        for m in PAT["参数"].finditer(text):
            a = max(0, m.start() - WIN)
            b = min(len(text), m.end() + WIN)
            spans.append((a, b, "参数"))
        for k in ("入场", "出场", "量价", "结构"):
            for m in PAT[k].finditer(text):
                a = max(0, m.start() - WIN // 2)
                b = min(len(text), m.end() + WIN)
                spans.append((a, b, k))
        spans.sort()
        merged = []
        for a, b, k in spans:
            if merged and a <= merged[-1][1] + 30:
                merged[-1] = (merged[-1][0], max(b, merged[-1][1]),
                              merged[-1][2] + "/" + k if k not in merged[-1][2] else merged[-1][2])
            else:
                merged.append((a, b, k))
        picks = [{"tag": k, "text": text[a:b]} for a, b, k in merged[:30]]
        meta = q.get(aid, {})
        out.append({"id": aid, "desc": meta.get("desc", ""), "sec": meta.get("sec", 0),
                    "chars": len(text), "n_span": len(merged),
                    "n_param": len([1 for _, _, k in merged if "参数" in k]),
                    "clips": picks})
    OUT.write_text(json.dumps({"videos": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"videos={len(out)}")
    for v in sorted(out, key=lambda x: -x["n_param"]):
        print(f"  {v['id']} {v['sec']:>5}s chars={v['chars']:>5} spans={v['n_span']:>3} "
              f"param={v['n_param']:>2} {v['desc'][:28]}")


if __name__ == "__main__":
    main()
