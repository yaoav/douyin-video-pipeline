#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三层分类器：主题 × 可量化度 × 可移植性。

输入: data/text/*.txt（ASR 转写）+ state/aweme_urls.json（时长/标题元数据）
输出: data/taxonomy.json

用法:
  python3 scripts/taxonomy.py
  python3 scripts/taxonomy.py --dir data/text --out data/taxonomy.json
"""
import argparse
import collections
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import DATA, STATE, TEXT  # noqa: E402

TOPIC = {
    "黄金": r"黄金|金价|XAU|贵金属|白银|现货金|伦敦金",
    "加密": r"比特币|BTC|比特|以太|ETH|加密|币圈|山寨币|合约|永续|USDT",
    "美股": r"美股|纳斯达克|纳指|标普|道指|英伟达|特斯拉|苹果|财报|盘前|盘后",
    "宏观": r"美联储|加息|降息|CPI|非农|国债|美元指数|利率|缩表|议息|鲍威尔",
    "心态": r"心态|情绪|纪律|爆仓|扛单|认知|贪婪|恐惧|执行力|复盘",
    "盘口": r"盘口|挂单|委托|成交明细|磁带|大单|扫单|sweep|流动性|吃单|撤单|买卖档",
}

CN = "零一二三四五六七八九十百千万两"
NUM = rf"(?:\d+(?:\.\d+)?|[{CN}]{{1,3}})"
QUANT = {
    "百分比": rf"{NUM}%|百分之[{CN}\d]+",
    "倍数": rf"{NUM}倍",
    "手数": rf"{NUM}(?:手|张|股|个合约)",
    "周期": rf"{NUM}(?:分钟|小时|秒)|日线|周线|月线",
    "价位": rf"{NUM}(?:个点|美元|美金|块钱|块|刀)",
    "指标": r"均线|EMA|MA\d+|ATR|MACD|RSI|布林|斐波|VWAP|KDJ|趋势线|颈线",
    "风控": r"止损|止盈|保本|移动止损|盈亏比|亏损上限|风险回报",
    "仓位": r"几成|半仓|满仓|空仓|轻仓|重仓|分批|仓位",
}
BLACK = {"一点", "两点", "三点", "一下", "一半", "一些", "一样", "一直", "一定",
         "一边", "一起", "一旦", "一般", "一句", "一步", "一次", "一种", "一波",
         "一段", "一头", "一天", "一年", "一周", "一月", "一号", "一倍"}

ENTRY = r"突破|回踩|反抽|反转|新高|新低|金叉|死叉|破位|企稳|放量|缩量|吞没|长上影|长下影|收盘价|收线|颈线|趋势线"
RISK = r"止损|止盈|保本|盈亏比|亏损上限|风险回报"
TF = r"分钟|小时|日线|周线|四小时|日线级别"

PORT_HI = r"盘口|挂单簿|委托队列|成交明细|磁带|Level.?2|逐笔|扫单|sweep|撤单|吃单深度"
PORT_HF = r"\d+秒钟|秒级|超短线|秒单|高频|一分钟|1分钟|2分钟|三分钟|3分钟"


def squash(t):
    """去掉 ASR 常见的连续重复片段，压缩空白。"""
    t = re.sub(r"([\u4e00-\u9fa5]{2,6})\1{2,}", r"\1", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def classify(text):
    hits = {}
    for k, v in QUANT.items():
        vals = {x for x in re.findall(v, text) if x not in BLACK}
        if vals:
            hits[k] = len(vals)
    kinds = sum(1 for v in hits.values() if v > 0)
    total = sum(hits.values())
    nchar = max(len(text), 1)
    density = total / nchar * 1000

    if kinds >= 4 and total >= 8:
        q = "D1-数字密集"
    elif kinds >= 2 and total >= 3:
        q = "D2-少量数字"
    else:
        q = "D3-纯理念"

    has = {"entry": bool(re.search(ENTRY, text)), "risk": bool(re.search(RISK, text)),
           "tf": bool(re.search(TF, text))}
    win = 300
    hits_win = 0
    for i in range(0, max(len(text) - win, 1), win // 2):
        seg = text[i:i + win]
        if re.search(ENTRY, seg) and re.search(RISK, seg) and re.search(TF, seg):
            hits_win += 1
    if hits_win >= 2:
        rule = "R1-可编码"
    elif hits_win == 1:
        rule = "R2-单条规则"
    elif sum(has.values()) >= 2:
        rule = "R3-碎片"
    else:
        rule = "R0-无规则"

    if re.search(PORT_HI, text):
        p = "P3-需盘口数据"
    elif re.search(PORT_HF, text):
        p = "P2-高频不可移植"
    else:
        p = "P1-可直接编码"

    topics = [k for k, v in TOPIC.items() if len(re.findall(v, text)) >= 3]
    if not topics:
        topics = [k for k, v in TOPIC.items() if len(re.findall(v, text)) >= 1]
    if not topics:
        topics = ["其他"]

    rw = {"R1-可编码": 1.0, "R2-单条规则": 0.55, "R3-碎片": 0.25, "R0-无规则": 0.05}[rule]
    score = round(density * rw, 2)
    return {"topic": topics, "quant": q, "port": p, "rule": rule, "rule_win": hits_win, "has": has,
            "hits": {k: v for k, v in hits.items() if v}, "density": round(density, 2), "score": score}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(TEXT))
    ap.add_argument("--urls", default=str(STATE / "aweme_urls.json"))
    ap.add_argument("--out", default=str(DATA / "taxonomy.json"))
    a = ap.parse_args()

    urls_path = pathlib.Path(a.urls)
    urls = {}
    if urls_path.exists():
        urls = {str(x["id"]): x for x in json.loads(urls_path.read_text())}
    rows = []
    for p in sorted(pathlib.Path(a.dir).glob("*.txt")):
        aid = p.stem
        raw = p.read_text(errors="ignore")
        t = squash(raw)
        c = classify(t)
        m = urls.get(aid, {})
        rows.append({"id": aid, "sec": m.get("sec"), "title": (m.get("desc") or "")[:60],
                     "chars": len(t), "raw_chars": len(raw), **c})

    rows.sort(key=lambda r: -(r["score"] or 0))
    pathlib.Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1))

    print(f"n={len(rows)}")
    for key in ("rule", "quant", "port"):
        print(f"-- {key} --")
        for k, v in collections.Counter(r[key] for r in rows).most_common():
            print(f"  {k}: {v}")
    print("-- topic --")
    for k, v in collections.Counter(t for r in rows for t in r["topic"]).most_common():
        print(f"  {k}: {v}")
    print("-- top10 by score --")
    for r in rows[:10]:
        print(f"  {r['score']:6.2f} {r['rule'][:4]} {r['quant'][:4]} {r['port'][:4]} {r['sec']}s {r['title'][:26]}")


if __name__ == "__main__":
    main()
