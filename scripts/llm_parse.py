#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四层解析：文本 + 关键帧一次调用，幂等，可断点续跑。

输入: data/taxonomy.json、data/text/<id>.txt、data/videos/<id>.mp4
输出: analysis/<id>.json（summary/market/W/O/R/E/charts）

用法:
  export LLM_API_KEY=...
  python3 scripts/llm_parse.py --limit 5            # 试跑 5 条
  python3 scripts/llm_parse.py --workers 4          # 全量
  python3 scripts/llm_parse.py --budget 400         # 累计积分超 400 停止
"""
import argparse
import base64
import json
import pathlib
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import (ANALYSIS, DATA, FRAMES, LLM_API_URL, LLM_MODEL, TEXT, VIDEOS,  # noqa: E402
                    llm_headers)

import requests  # noqa: E402

OUT = ANALYSIS
LOG = OUT / "cost.jsonl"
FAIL = OUT / "failed.jsonl"
LOCK = threading.Lock()

SYS = """你是交易内容的结构化提取器。输入是一段口播转写（ASR 可能有同音错字，按语义理解）+ 若干张视频截图。
只输出一个 JSON 对象，不要 markdown 代码块，不要解释。结构：
{"summary":"3~5句中文，说清他讲了什么、核心方法是什么",
 "market":["黄金|加密|美股|外汇|指数|通用"],
 "W":[{"claim":"因果断言","mechanism":"他给的解释","observable":"他说能看到的现象","our_proxy":"我们用K线/成交量/清算数据如何替代观测","test":"怎么证伪:样本+指标+失败阈值"}],
 "O":[{"feature":"特征名","definition":"可计算口径","data_need":"K线可算|需另采|不可得","where":"入场|止损|出场"}],
 "R":[{"name":"规则名","precondition":"前置条件","trigger":"触发","direction":"long|short|both","stop":"止损","target":"止盈","risk":"仓位","timeframe_native":"他做的周期","timeframe_portable":"我们能做的周期或null","port_level":"原生|代理|放弃","falsifiable":"怎么证伪","quote":"原文片段"}],
 "E":[{"rule":"条目","value":"数值或条件","type":"hard|soft"}],
 "charts":[{"t":帧序,"chart_type":"K线|足迹/订单流|盘口深度|无图表|其他","symbol":"","timeframe":"","note":"一句话"}]}
约束：W≤2，O≤4，R≤4，E≤4，charts 按截图数量逐张给。
他没说的填 "" 或 null，禁止编造。图上看不清的填 ""。"""


def b64(p):
    return base64.b64encode(pathlib.Path(p).read_bytes()).decode()


def frames_for(sec):
    return min(8, max(3, round((sec or 0) / 180)))


def ensure_frames(vid, sec):
    src = VIDEOS / (vid + ".mp4")
    if not src.exists():
        return []
    d = FRAMES / vid
    d.mkdir(parents=True, exist_ok=True)
    n = frames_for(sec)
    out = []
    for i in range(n):
        t = int(sec * (i + 0.5) / n)
        p = d / ("%05d.jpg" % t)
        if not (p.exists() and p.stat().st_size > 1000):
            subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(t), "-i", str(src),
                            "-frames:v", "1", "-vf", "scale=960:-2", "-q:v", "3",
                            str(p), "-y"], capture_output=True)
        if p.exists() and p.stat().st_size > 1000:
            out.append((t, p))
    return out


def call(model, text, frs, max_tokens=2600, retry=2):
    content = [{"type": "text", "text": SYS + "\n\n正文：\n" + text[-12000:]}]
    for t, p in frs:
        content.append({"type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + b64(p)}})
    body = {"model": model, "stream": True, "max_tokens": max_tokens,
            "temperature": 0.2, "stream_options": {"include_usage": True},
            "messages": [{"role": "user", "content": content}]}
    last = None
    for a in range(retry + 1):
        try:
            r = requests.post(LLM_API_URL, headers=llm_headers(), json=body, stream=True, timeout=300)
            if r.status_code != 200:
                last = "HTTP %d %s" % (r.status_code, r.text[:160])
                time.sleep(3 * (a + 1))
                continue
            out, u = [], None
            for raw in r.iter_lines(decode_unicode=False):
                if not raw:
                    continue
                s = raw.decode("utf-8", "replace")
                if not s.startswith("data:"):
                    continue
                pay = s[5:].strip()
                if pay == "[DONE]":
                    break
                try:
                    j = json.loads(pay)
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
            last = str(e)[:160]
            time.sleep(3 * (a + 1))
    return "", None, last


def parse_json(txt):
    if not txt:
        return None
    t = txt.strip()
    if "```" in t:
        seg = t.split("```")
        for s in seg:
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


def work(x, model, max_tokens, budget_state):
    vid = x["id"]
    dst = OUT / (vid + ".json")
    if dst.exists():
        try:
            json.load(open(dst))
            return ("skip", 0.0, 0)
        except Exception:
            pass
    with LOCK:
        if budget_state["credit"] >= budget_state["limit"]:
            return ("stop", 0.0, 0)
    frs = ensure_frames(vid, x.get("sec") or 0)
    tp = TEXT / (vid + ".txt")
    text = tp.read_text(errors="ignore") if tp.exists() else ""
    t0 = time.time()
    txt, u, err = call(model, text, frs, max_tokens)
    cr = float((u or {}).get("credit") or 0)
    j = parse_json(txt)
    if not j:
        with LOCK:
            open(FAIL, "a").write(json.dumps({"id": vid, "err": err or "json_parse",
                                              "raw_head": txt[:200],
                                              "credit": cr}, ensure_ascii=False) + "\n")
            budget_state["credit"] += cr
        return ("fail", cr, len(frs))
    rec = {"id": vid, "sec": x.get("sec"), "chars": x.get("chars"),
           "title": x.get("title"), "model": model, "frames": len(frs),
           "elapsed": round(time.time() - t0, 1), "usage": u, "parse": j}
    dst.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    with LOCK:
        budget_state["credit"] += cr
        open(LOG, "a").write(json.dumps({"id": vid, "credit": cr,
                                         "pt": (u or {}).get("prompt_tokens"),
                                         "ct": (u or {}).get("completion_tokens"),
                                         "frames": len(frs)}, ensure_ascii=False) + "\n")
    return ("ok", cr, len(frs))


def main():
    global OUT, LOG, FAIL
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=LLM_MODEL)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--budget", type=float, default=420.0)
    ap.add_argument("--max-tokens", type=int, default=2600)
    ap.add_argument("--out", default=None, help="输出目录，默认 analysis/")
    ap.add_argument("--ids-file", default=None, help="只跑该文件里的 id（每行一个）")
    a = ap.parse_args()
    if a.out:
        OUT = pathlib.Path(a.out)
        LOG = OUT / "cost.jsonl"
        FAIL = OUT / "failed.jsonl"
    OUT.mkdir(parents=True, exist_ok=True)
    tax = json.load(open(DATA / "taxonomy.json"))
    if a.ids_file:
        ids = set(x.strip() for x in open(a.ids_file) if x.strip())
        tax = [x for x in tax if x["id"] in ids]
    todo = [x for x in tax if not (OUT / (x["id"] + ".json")).exists()]
    if a.limit:
        todo = todo[:a.limit]
    bs = {"credit": 0.0, "limit": a.budget}
    if LOG.exists():
        for line in open(LOG):
            try:
                bs["credit"] += float(json.loads(line).get("credit") or 0)
            except Exception:
                pass
    print("todo=%d workers=%d model=%s 已花=%.1f 预算=%.0f"
          % (len(todo), a.workers, a.model, bs["credit"], a.budget), flush=True)
    t0 = time.time()
    cnt = {"ok": 0, "fail": 0, "skip": 0, "stop": 0}
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(work, x, a.model, a.max_tokens, bs): x for x in todo}
        for k, f in enumerate(as_completed(futs), 1):
            try:
                st, cr, nf = f.result()
            except Exception:
                st, cr, nf = "fail", 0, 0
            cnt[st] = cnt.get(st, 0) + 1
            if k % 10 == 0 or st != "ok":
                print("[%d/%d] %s credit=%.2f 累计=%.1f 用时=%.0fs"
                      % (k, len(todo), st, cr, bs["credit"], time.time() - t0), flush=True)
    print("DONE", json.dumps(cnt, ensure_ascii=False), "credit=%.1f" % bs["credit"], flush=True)


if __name__ == "__main__":
    main()
