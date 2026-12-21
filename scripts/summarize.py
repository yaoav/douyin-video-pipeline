#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把所有视频的四层解析结果归并成 ≤30 个策略模式。

两阶段：先按语义桶分批（每批内部合并成 ≤6 个模式），再总合并一次。
输入: analysis/*.json（含 parse.R 的视频级结果）
输出: analysis/strategies.json

用法:
  export LLM_API_KEY=...
  python3 scripts/summarize.py --batches 8 --out analysis/strategies.json
"""
import argparse
import collections
import glob
import json
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import ANALYSIS, LLM_API_URL, LLM_MODEL, llm_headers  # noqa: E402

import requests  # noqa: E402

MODEL = LLM_MODEL

SYS1 = """你在合并交易规则。输入是一批从交易教学视频抽出的规则，同一打法常有多种表述。
把它们合并成不超过 6 个策略模式（同一打法不同说法算一个；不同周期/不同入场条件算不同）。
只输出 JSON，不要解释：
{"patterns":[{"name":"模式名(不超过12字)","precondition":"什么条件下才考虑","trigger":"具体触发信号","action":"做什么(方向/入场方式)","stop":"止损放哪","target":"止盈/出场","timeframe":"适用周期","port_level":"原生|代理|放弃","merged_from":"被合并的规则名，用/分隔"}]}
硬要求：每个模式的 merged_from 至少含 2 个输入规则名；输入里没有的信息填 ""；禁止编造。"""

SYS2 = """你在做最终归并。输入是若干批策略模式的合并结果，有重复。
合并成不超过 30 个模式，按"能不能上机"排序：原生在前，代理中间，放弃最后。
只输出 JSON，不要解释：
{"patterns":[{"name":"","precondition":"","trigger":"","action":"","stop":"","target":"","timeframe":"","port_level":"","merged_from":"","source_videos":["视频id"],"falsifiable":"","priority":1}]}
source_videos 必须来自输入里出现过的 id。禁止编造。"""


def call(sys_prompt, user_text, max_tokens=3000, retry=2):
    body = {"model": MODEL, "stream": True, "max_tokens": max_tokens, "temperature": 0.1,
            "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": sys_prompt + "\n\n" + user_text}]}
    last = None
    for a in range(retry + 1):
        try:
            r = requests.post(LLM_API_URL, headers=llm_headers(), json=body, stream=True, timeout=300)
            if r.status_code != 200:
                last = "HTTP %d %s" % (r.status_code, r.text[:120])
                time.sleep(3 * (a + 1))
                continue
            out, u = [], None
            for raw in r.iter_lines(decode_unicode=False):
                if not raw:
                    continue
                s = raw.decode("utf-8", "replace")
                if not s.startswith("data:"):
                    continue
                p = s[5:].strip()
                if p == "[DONE]":
                    break
                try:
                    j = json.loads(p)
                except Exception:
                    continue
                if j.get("usage"):
                    u = j["usage"]
                for c in (j.get("choices") or []):
                    d = c.get("delta") or {}
                    if d.get("content"):
                        out.append(d["content"])
            return "".join(out), u, None
        except Exception as e:
            last = str(e)[:140]
            time.sleep(3 * (a + 1))
    return "", None, last


def parse_json(t):
    if not t:
        return None
    t = t.strip()
    if "```" in t:
        for s in t.split("```"):
            if "{" in s:
                t = s[s.find("{"):]
                break
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(t[i:j + 1])
    except Exception:
        return None


BUCKETS = [
    ("资金仓位", ["风险", "仓位", "马丁", "复利", "加仓", "重仓", "手数", "杠杆", "出金", "资金"]),
    ("回撤熔断", ["回撤", "熔断", "停机", "停手", "降仓", "日亏", "连亏", "连错", "停做", "锁仓"]),
    ("时段规避", ["时段", "开盘", "节点", "RTH", "数据", "变盘", "整点", "收盘", "夜盘"]),
    ("品种筛选", ["流动性", "品种", "黑名单", "平台", "不做", "只做", "点差", "手续费"]),
    ("止损纪律", ["止损", "失效", "改单", "盈亏比", "扛单", "保本", "移损"]),
    ("入场信号", ["突破", "回踩", "反转", "吸收", "POC", "VWAP", "伽马", "背离", "箱体", "挂单",
                  "影线", "K线", "三K", "诱多", "诱空", "扫损", "假突破", "订单流"]),
    ("心态系统", ["心态", "情绪", "换系统", "复盘", "生活", "纪律", "耐心", "等待"]),
]


def bucket_of(r):
    s = str(r.get("name") or "") + str(r.get("trigger") or "") + str(r.get("precondition") or "")
    for name, kws in BUCKETS:
        if any(w in s for w in kws):
            return name
    return "其他"


def cluster_batches(rules, k):
    cap = max(60, len(rules) // max(1, k))
    groups = collections.defaultdict(list)
    for r in rules:
        groups[bucket_of(r)].append(r)
    batches = []
    for name, rs in sorted(groups.items(), key=lambda x: -len(x[1])):
        for i in range(0, len(rs), cap):
            batches.append(rs[i:i + cap])
    return [b for b in batches if b]


def fmt(rules):
    lines = []
    for r in rules:
        lines.append("- id=%s | 名=%s | 前置=%s | 触发=%s | 止损=%s | 周期=%s | 判定=%s"
                     % (r.get("vid", "")[-8:], r.get("name", "")[:28], str(r.get("precondition", ""))[:50],
                        str(r.get("trigger", ""))[:50], str(r.get("stop", ""))[:40],
                        str(r.get("timeframe_portable", ""))[:16], r.get("port_level", "")))
    return "\n".join(lines)


def load_video_records(analysis_dir):
    recs = []
    for f in glob.glob(str(pathlib.Path(analysis_dir) / "*.json")):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if not isinstance(d, dict) or "id" not in d or "parse" not in d:
            continue
        recs.append(d)
    return recs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batches", type=int, default=8)
    ap.add_argument("--out", default=str(ANALYSIS / "strategies.json"))
    a = ap.parse_args()

    rules = []
    for d in load_video_records(ANALYSIS):
        for r in ((d.get("parse") or {}).get("R") or []):
            r = dict(r)
            r["vid"] = d["id"]
            rules.append(r)
    print("规则总数", len(rules), flush=True)
    if not rules:
        raise SystemExit("analysis/ 下没有可用的 parse.R 规则")

    batches = cluster_batches(rules, a.batches)
    print("分批:", [len(b) for b in batches], flush=True)

    credit = 0.0
    part = []
    for i, b in enumerate(batches, 1):
        txt, u, err = call(SYS1, fmt(b), 3000)
        credit += float((u or {}).get("credit") or 0)
        j = parse_json(txt)
        n = len((j or {}).get("patterns") or [])
        print("[批%d] %d 条规则 -> %d 模式 credit=%.2f 累计=%.2f %s"
              % (i, len(b), n, float((u or {}).get("credit") or 0), credit, err or ""), flush=True)
        if j:
            part.append(j)
        time.sleep(1)

    flat = []
    for p in part:
        flat += p.get("patterns") or []
    print("批内合计 %d 个模式，做最终归并" % len(flat), flush=True)
    txt, u, err = call(SYS2, json.dumps(flat, ensure_ascii=False)[:60000], 6000)
    credit += float((u or {}).get("credit") or 0)
    final = parse_json(txt) or {"patterns": flat}
    print("最终 %d 个模式 credit=%.2f" % (len(final.get("patterns") or []), credit), flush=True)

    out = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "credit": round(credit, 2),
           "src_rules": len(rules), "patterns": final.get("patterns") or []}
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("written", a.out, flush=True)


if __name__ == "__main__":
    main()
