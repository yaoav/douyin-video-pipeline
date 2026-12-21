"""抖音视频全量流水线：下载(保留原始 mp4) -> 抽 16k 音频 -> 分段转写 -> 落库。

用法:
  python3 pipeline.py --stage dl  --workers 4
  python3 pipeline.py --stage asr --asr-proc 1
  python3 pipeline.py --stage all

前置:
  state/aweme_urls.json 由 scripts/fetch_aweme_urls.py 生成。
断点续跑：已存在且大小达标的文件自动跳过。
"""
import argparse
import json
import os
import pathlib
import queue
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import wave

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import ASR_MODEL_DIR, AUDIO as AUD, LOGS as LOG, META, STATE, TEXT, VIDEOS as VID

SRC = STATE / "aweme_urls.json"

HDR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://www.douyin.com/",
    "Accept": "*/*",
}

_lock = threading.Lock()


def log(*a):
    msg = " ".join(str(x) for x in (time.strftime("%m-%d %H:%M:%S"),) + a)
    print(msg, flush=True)


def load_items():
    items = json.loads(SRC.read_text())
    items.sort(key=lambda x: -x.get("sec", 0))  # 长视频优先，早出高价值样本
    return items


# ---------------- stage: download ----------------
def dl_one(it):
    aid = str(it["id"])
    mp4 = VID / f"{aid}.mp4"
    wav = AUD / f"{aid}.wav"
    if mp4.exists() and mp4.stat().st_size > 50000:
        if not (wav.exists() and wav.stat().st_size > 10000):
            _to_wav(mp4, wav)
        return "skip", mp4.stat().st_size
    part = VID / f"{aid}.part"
    last = None
    for u in it.get("urls", [])[:8]:
        try:
            req = urllib.request.Request(u, headers=HDR)
            with urllib.request.urlopen(req, timeout=90) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                got = 0
                with open(part, "wb") as f:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                if got < 50000:
                    raise IOError(f"too small {got}")
                if total and got < total * 0.9:
                    raise IOError(f"short {got}/{total}")
            part.replace(mp4)
            _to_wav(mp4, wav)
            return "ok", got
        except Exception as e:
            last = e
            if part.exists():
                part.unlink(missing_ok=True)
            time.sleep(1)
    return "fail", str(last)[:100]


def _to_wav(mp4, wav):
    tmp = wav.with_suffix(".tmp.wav")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4),
           "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", str(tmp)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode == 0 and tmp.exists() and tmp.stat().st_size > 10000:
        tmp.replace(wav)
    elif tmp.exists():
        tmp.unlink(missing_ok=True)


def stage_dl(items, workers):
    q = queue.Queue()
    for it in items:
        q.put(it)
    stat = {"ok": 0, "skip": 0, "fail": 0}
    done = [0]
    t0 = time.time()
    failed = []

    def worker():
        while True:
            try:
                it = q.get_nowait()
            except queue.Empty:
                return
            st, info = dl_one(it)
            with _lock:
                stat[st] = stat.get(st, 0) + 1
                done[0] += 1
                if st == "fail":
                    failed.append({"id": it["id"], "err": info})
                if done[0] % 10 == 0 or st == "fail":
                    el = time.time() - t0
                    rate = done[0] / el * 60 if el else 0
                    log(f"[dl {done[0]}/{len(items)}] ok={stat['ok']} skip={stat['skip']} "
                        f"fail={stat['fail']} {rate:.1f}/min {info}")
            q.task_done()

    ths = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    log(f"[dl DONE] {stat} elapsed={time.time()-t0:.0f}s")
    if failed:
        (LOG / "dl_failed.json").write_text(json.dumps(failed, ensure_ascii=False, indent=1))


# ---------------- stage: asr ----------------
def stage_asr(items, chunk=30):
    import sherpa_onnx
    t0 = time.time()
    log("[asr] loading model ...")
    rec = sherpa_onnx.OfflineRecognizer.from_paraformer(
        paraformer=str(ASR_MODEL_DIR / "model.int8.onnx"),
        tokens=str(ASR_MODEL_DIR / "tokens.txt"),
        num_threads=os.cpu_count() or 2,
        sample_rate=16000,
        feature_dim=80,
        decoding_method="greedy_search",
    )
    log("[asr] model ready", round(time.time() - t0, 1))
    n_ok = n_skip = n_fail = 0
    chars = 0
    for i, it in enumerate(items, 1):
        aid = str(it["id"])
        out = TEXT / f"{aid}.txt"
        if out.exists() and out.stat().st_size > 20:
            n_skip += 1
            continue
        wav = AUD / f"{aid}.wav"
        if not wav.exists() or wav.stat().st_size < 10000:
            n_fail += 1
            continue
        try:
            with wave.open(str(wav)) as wf:
                sr = wf.getframerate()
                audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16) \
                    .astype(np.float32) / 32768.0
            win = chunk * sr
            parts = []
            for j in range(0, len(audio), win):
                seg = audio[j:j + win]
                if len(seg) < sr // 2:
                    continue
                s = rec.create_stream()
                s.accept_waveform(sr, seg)
                rec.decode_stream(s)
                parts.append(s.result.text)
            text = "".join(parts)
            out.write_text(text)
            chars += len(text)
            n_ok += 1
            (META / f"{aid}.json").write_text(json.dumps({
                "id": aid, "sec": it.get("sec"), "desc": it.get("desc"),
                "create_time": it.get("create_time"), "digg": it.get("digg"),
                "collect": it.get("collect"), "comment": it.get("comment"),
                "share": it.get("share"), "chars": len(text),
            }, ensure_ascii=False))
            if i % 10 == 0:
                el = time.time() - t0
                log(f"[asr {i}/{len(items)}] ok={n_ok} skip={n_skip} fail={n_fail} "
                    f"chars={chars} {el/60:.1f}min")
        except Exception as e:
            n_fail += 1
            log(f"[asr] FAIL {aid} {type(e).__name__} {str(e)[:80]}")
    log(f"[asr DONE] ok={n_ok} skip={n_skip} fail={n_fail} chars={chars} "
        f"elapsed={(time.time()-t0)/60:.1f}min")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all", choices=["dl", "asr", "all"])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--chunk", type=int, default=30)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    items = load_items()
    if a.limit:
        items = items[:a.limit]
    log(f"[start] stage={a.stage} items={len(items)} hours={sum(x.get('sec',0) for x in items)/3600:.1f}")
    if a.stage in ("dl", "all"):
        stage_dl(items, a.workers)
    if a.stage in ("asr", "all"):
        stage_asr(items, a.chunk)


if __name__ == "__main__":
    main()
