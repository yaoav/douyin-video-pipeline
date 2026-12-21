#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抖音登录（Playwright）：手机号 + 验证码 + 原设备扫码，保存 storage_state 到 state/state.json。

流程:
  1) 打开 douyin.com，点击「登录」
  2) 填入手机号，点击「获取验证码」
  3) 把收到的 6 位验证码写入 state/code.txt（脚本每 2 秒轮询一次）
  4) 提交后出现「使用原设备扫码」时，二维码截图保存到 state/qr_verify.png，用抖音 App 扫码确认
  5) 检测到 sessionid 等登录 cookie 后，写 state/state.json（后续抓取脚本复用）

用法:
  export DOUYIN_PHONE=你的手机号
  python3 scripts/login_douyin.py
  # 本机有桌面环境时建议加上 --headed，直接在窗口里扫码
  python3 scripts/login_douyin.py --headed

注意:
  - 手机号不要写进代码，用环境变量或 --phone 传入。
  - state/ 目录已加入 .gitignore，不要提交 cookies / 截图。
"""
import argparse
import asyncio
import os
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import STATE  # noqa: E402

from playwright.async_api import async_playwright  # noqa: E402

PROFILE = STATE / "profile"
CODE_FILE = STATE / "code.txt"
QR_IMG = STATE / "qr_verify.png"
LIVE = STATE / "live.png"
LOGIN_COOKIES = {
    "sessionid", "sessionid_ss", "sid_guard", "uid_tt", "uid_tt_ss",
    "passport_assist_user", "passport_auth_status", "sid_tt",
}
QR_CLIP = {"x": 545, "y": 388, "width": 180, "height": 180}
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


async def snap_qr(pg, tag=""):
    try:
        data = await pg.screenshot(clip=QR_CLIP)
        QR_IMG.write_bytes(data)
        log("QR_SNAP", tag, len(data), "->", QR_IMG)
        return True
    except Exception as e:
        log("snap err", str(e)[:50])
        return False


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phone", default=os.environ.get("DOUYIN_PHONE", ""), help="抖音账号手机号；默认读 DOUYIN_PHONE")
    ap.add_argument("--headed", action="store_true", help="显示浏览器窗口（本机有桌面时用）")
    ap.add_argument("--timeout", type=int, default=600, help="等待验证码/扫码的秒数")
    a = ap.parse_args()
    phone = a.phone.strip()
    if not phone:
        phone = input("请输入抖音登录手机号: ").strip()
    if not phone:
        raise SystemExit("缺少手机号：请设置 DOUYIN_PHONE 或使用 --phone")

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE), headless=not a.headed,
            viewport={"width": 1280, "height": 900}, device_scale_factor=2,
            user_agent=UA,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
        pg = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await pg.goto("https://www.douyin.com/", wait_until="domcontentloaded", timeout=45000)
        await pg.wait_for_timeout(6000)
        try:
            await pg.get_by_text("登录", exact=True).first.click(timeout=4000, force=True)
        except Exception:
            pass
        await pg.wait_for_timeout(4000)

        await pg.locator("input[placeholder='请输入手机号']").first.fill(phone)
        if CODE_FILE.exists():
            CODE_FILE.unlink()
        for sel in ["text=获取验证码", "text=发送验证码"]:
            try:
                loc = pg.locator(sel).first
                if await loc.count() and await loc.is_visible():
                    await loc.click(timeout=4000)
                    log("SEND", sel)
                    break
            except Exception:
                pass
        await pg.wait_for_timeout(2500)

        deadline = time.time() + a.timeout
        submitted = False
        while time.time() < deadline and not submitted:
            await pg.wait_for_timeout(2000)
            if CODE_FILE.exists():
                code = CODE_FILE.read_text().strip()
                if len(code) == 6 and code.isdigit():
                    log("GOT_CODE")
                    await pg.locator("input[placeholder='请输入验证码']").first.fill(code)
                    await pg.wait_for_timeout(600)
                    await pg.mouse.click(817, 585)
                    submitted = True
                    log("SUBMIT")
        if not submitted:
            log("TIMEOUT waiting code; 请确认已把验证码写入", CODE_FILE)
        await pg.wait_for_timeout(6000)

        try:
            loc = pg.locator("text=使用原设备扫码").first
            if await loc.count() and await loc.is_visible():
                await loc.click(timeout=5000)
                log("DEVICE_SCAN")
        except Exception as e:
            log("scan err", str(e)[:60])
        await pg.wait_for_timeout(4000)
        await snap_qr(pg, "first")
        await pg.screenshot(path=str(LIVE))

        end = time.time() + a.timeout
        last_snap = time.time()
        while time.time() < end:
            await pg.wait_for_timeout(3000)
            try:
                names = {c["name"] for c in await ctx.cookies() if c.get("value")}
            except Exception:
                continue
            if names & LOGIN_COOKIES:
                log("LOGIN_OK", sorted(names & LOGIN_COOKIES))
                await ctx.storage_state(path=str(STATE / "state.json"))
                log("STATE_SAVED", (STATE / "state.json").stat().st_size)
                break
            if time.time() - last_snap > 8:
                if a.headed:
                    await snap_qr(pg, "loop")
                    last_snap = time.time()
                else:
                    try:
                        expired = await pg.evaluate("""() => {
                          const t = document.body.innerText || '';
                          return /已过期|点击刷新|刷新二维码/.test(t) ? (t.includes('点击刷新')?'refresh':'expired') : 'ok';
                        }""")
                        if expired != "ok":
                            log("QR_STATE", expired)
                            for rs in ["text=点击刷新", "text=刷新二维码", "text=刷新"]:
                                try:
                                    rl = pg.locator(rs).first
                                    if await rl.count() and await rl.is_visible():
                                        await rl.click(timeout=2500)
                                        log("REFRESH_CLICK", rs)
                                        break
                                except Exception:
                                    pass
                            await pg.wait_for_timeout(2500)
                    except Exception:
                        pass
                    await snap_qr(pg, "loop")
                    last_snap = time.time()
        await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
