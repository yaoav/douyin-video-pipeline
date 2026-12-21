"""统一配置与路径。

所有路径都从环境变量 DT_HOME 派生（默认：项目目录下的 workspace/）。
这样源码目录与运行数据完全分离，方便开源时只提交代码、不提交任何抓取数据。
"""
import os
from pathlib import Path

ROOT = Path(os.environ.get("DT_HOME", Path(__file__).resolve().parent / "workspace")).expanduser().resolve()

DATA = ROOT / "data"
VIDEOS = DATA / "videos"
AUDIO = DATA / "audio"
TEXT = DATA / "text"
META = DATA / "meta"
FRAMES = DATA / "frames"

STATE = ROOT / "state"
ANALYSIS = ROOT / "analysis"
LOGS = ROOT / "logs"

for _p in (VIDEOS, AUDIO, TEXT, META, FRAMES, STATE, ANALYSIS, LOGS):
    _p.mkdir(parents=True, exist_ok=True)

# ---- LLM 配置 ----
# 默认值对应一份 OpenAI 兼容的 SSE 接口；可按自己使用的服务覆盖。
LLM_API_URL = os.environ.get("LLM_API_URL", "https://copilot.tencent.com/v2/chat/completions")
LLM_MODEL = os.environ.get("LLM_MODEL", "glm-5.3-flash")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")

# ---- ASR 模型目录（sherpa-onnx paraformer 中文模型）----
ASR_MODEL_DIR = Path(
    os.environ.get("ASR_MODEL_DIR", str(DATA / "models" / "sherpa-onnx-paraformer-zh"))
).expanduser()


def llm_headers():
    if not LLM_API_KEY:
        raise SystemExit(
            "未设置 LLM_API_KEY。请先 export LLM_API_KEY=你的密钥（建议写进 .env 后 source）。"
        )
    return {
        "X-API-Key": LLM_API_KEY,
        "Content-Type": "application/json",
        "User-Agent": os.environ.get("LLM_USER_AGENT", "douyin-video-pipeline/1.0"),
        "X-Product": os.environ.get("LLM_X_PRODUCT", "SaaS"),
    }
