#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取指定抖音博主的全量作品，输出候选下载清单。

前置:
  已通过 scripts/login_douyin.py 生成 state/state.json。

用法:
  python3 scripts/fetch_aweme_urls.py --sec-uid <SEC_UID> --top 12 --min-sec 300
  python3 scripts/fetch_aweme_urls.py --user-url https://www.douyin.com/user/<SEC_UID>

输出:
  state/aweme_urls.json  全量作品（含视频地址 urls）
  state/dl_queue.json    候选下载队列（时长 >= min-sec，按收藏数降序取前 top 条）
"""
import argparse
import asyncio
import json
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import STATE  # noqa: E402

from playwright.async_api import async_playwright  # noqa: E402

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


FETCH_JS = """async (sec) => {
  const out = [];
  let cursor = 0, more = 1, guard = 0;
  while (more && guard < 40) {
    const u = `https://www.douyin.com/aweme/v1/web/aweme/post/?device_platform=webapp&aid=6383&channel=channel_pc_web&sec_user_id=${sec}&max_cursor=${cursor}&locate_query=false&show_live_replay_strategy=1&count=20&publish_video_strategy_type=2&version_code=170400&version_name=17.4.0&cookie_enabled=true&screen_width=1440&screen_height=900&browser_language=zh-CN&browser_platform=Win32&browser_name=Chrome&browser_version=131.0.0.0&platform=PC`;
    try {
      const r = await fetch(u, {credentials:'include', headers:{'referer':'https://www.douyin.com/'}});
      const j = await r.json();
      const l = j.aweme_list || [];
      out.push(...l);
      more = j.has_more; cursor = j.max_cursor;
      guard++;
      if (!l.length) break;
      await new Promise(z => setTimeout(z, 400));
    } catch(e) { break; }
  }
  return out;
}"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sec-uid", default="", help="博主 sec_user_id（个人主页 URL 里 /user/ 后面那一段）")
    ap.add_argument("--user-url", default="", help="或直接传主页链接，脚本自动提取 sec_user_id")
    ap.add_argument("--top", type=int, default=12, help="dl_queue 取前多少条（默认 12）")
    ap.add_argument("--min-sec", type=int, default=300, help="候选最短时长秒（默认 300）")
    args = ap.parse_args()

    sec = args.sec_uid.strip()
    if not sec and args.user_url:
        m = re.search(r"/user/([A-Za-z0-9_\-]+)", args.user_url)
        if m:
            sec = m.group(1)
    if not sec:
        raise SystemExit("缺少 --sec-uid（或 --user-url）")
    state_file = STATE / "state.json"
    if not state_file.exists():
        raise SystemExit(f"未找到 {state_file}，请先运行 scripts/login_douyin.py 完成登录")

    url = f"https://www.douyin.com/user/{sec}"
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
        ctx = await b.new_context(
            storage_state=str(state_file),
            viewport={"width": 1440, "height": 1200},
            user_agent=UA)
        pg = await ctx.new_page()
        await pg.goto(url, wait_until="domcontentloaded", timeout=60000)
        await pg.wait_for_timeout(6000)
        items = await pg.evaluate(FETCH_JS, sec)
        log("fetched", len(items))
        await b.close()

    if not items:
        log("FAIL no items")
        return

    seen = {}
    for a in items:
        seen[a.get("aweme_id")] = a
    log("unique", len(seen))

    recs = []
    for aid, a in seen.items():
        v = a.get("video") or {}
        st = a.get("statistics") or {}
        dur = int(v.get("duration") or 0) // 1000
        urls = []
        pa = v.get("play_addr") or {}
        urls += [u for u in (pa.get("url_list") or [])]
        for br in (v.get("bit_rate") or [])[:2]:
            urls += [u for u in ((br.get("play_addr") or {}).get("url_list") or [])]
        recs.append({
            "id": aid, "desc": a.get("desc") or "", "sec": dur,
            "create_time": a.get("create_time"),
            "digg": st.get("digg_count") or 0, "collect": st.get("collect_count") or 0,
            "comment": st.get("comment_count") or 0, "share": st.get("share_count") or 0,
            "play": st.get("play_count") or 0,
            "urls": urls,
        })

    recs.sort(key=lambda x: x.get("create_time") or 0, reverse=True)
    (STATE / "aweme_urls.json").write_text(json.dumps(recs, ensure_ascii=False, indent=1))
    log("saved aweme_urls.json", len(recs), "with_urls", sum(1 for r in recs if r["urls"]))

    cand = [r for r in recs if r["urls"] and r["sec"] >= args.min_sec]
    cand.sort(key=lambda x: x["collect"], reverse=True)
    picked = cand[:args.top]
    log(f"candidates(min{args.min_sec}s)={len(cand)} picked={len(picked)}")
    for r in picked:
        log(f"  {r['id']} {r['sec']}s 藏{r['collect']} 赞{r['digg']} {r['desc'][:40]}")
    (STATE / "dl_queue.json").write_text(json.dumps(picked, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
