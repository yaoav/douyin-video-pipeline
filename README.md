# 抖音视频解析流水线（douyin-video-pipeline）

把指定抖音博主的公开视频批量转成可检索、可分析的结构化知识：

**抓作品列表 → 下载视频 → 抽取 16k 音频 → 中文 ASR 转写 → 规则分类/聚类 → 抽关键帧 → LLM 四层结构化提取 → 策略模式归并 → 导出 CSV。**

项目是纯脚本流水线，无数据库、无常驻服务；每一步都可断点续跑、先小样本试跑。已在 450+ 条中文口播视频、约 36GB 原始数据的规模上实际跑通。

> ⚠️ 仅用于个人学习与研究。请遵守抖音用户协议与著作权规定，不要批量转载、传播下载的视频或转写文本。

---

## 目录

- [流水线结构](#流水线结构)
- [仓库结构](#仓库结构)
- [环境要求](#环境要求)
- [安装](#安装)
- [配置（环境变量）](#配置环境变量)
- [使用步骤](#使用步骤)
- [输出与数据格式](#输出与数据格式)
- [脱敏说明](#脱敏说明)
- [常见问题](#常见问题)
- [合规声明](#合规声明)
- [License](#license)

---

## 流水线结构

```
博主主页 (sec_user_id)
   │  scripts/fetch_aweme_urls.py      Playwright + 登录态 state.json
   ▼
state/aweme_urls.json  ──►  state/dl_queue.json（按时长/收藏筛选候选）
   │  pipeline.py --stage dl          多线程下载 mp4 + ffmpeg 抽 16k wav
   ▼
data/videos/*.mp4  +  data/audio/*.wav
   │  pipeline.py --stage asr         sherpa-onnx paraformer 中文模型，30s 分段
   ▼
data/text/*.txt  +  data/meta/*.json  （纯文本转写 + 元数据）
   │
   ├─ scripts/taxonomy.py            主题 × 可量化度 × 可移植性 三层规则分类
   ├─ scripts/extract_clips.py       关键词窗口片段抽取（可选）
   └─ scripts/cluster.py             TF-IDF + KMeans 话题聚类（可选）
   ▼
data/taxonomy.json
   │  scripts/frames.py              等间隔抽 3~8 张关键帧
   ▼
data/frames/<视频id>/*.jpg
   │  scripts/llm_parse.py           文本 + 截图一次调用，输出四层 JSON（幂等）
   ▼
analysis/<视频id>.json  （summary / market / W / O / R / E / charts）
   │  scripts/summarize.py           分批合并 → 最终 ≤30 个策略模式
   ▼
analysis/strategies.json
   │  scripts/export_csv.py / stats.py
   ▼
analysis/rules_index.csv  analysis/videos_index.csv  analysis/stats.json
```

四层结构（`llm_parse.py` 输出的核心字段）：

| 字段 | 含义 |
|---|---|
| `W` | 因果断言（claim / mechanism / observable / 可用什么代理数据观测 / 如何证伪） |
| `O` | 可观测特征（feature / definition / data_need / where） |
| `R` | 交易规则（name / precondition / trigger / direction / stop / target / risk / 周期 / 可移植判定 / 证伪方式 / 原文） |
| `E` | 硬/软约束条目（rule / value / type） |
| `charts` | 逐张截图识别（图表类型 / 品种 / 周期 / 说明） |

---

## 仓库结构

```
douyin-video-pipeline/
├── common.py                 # 统一路径与 LLM 配置（全部由环境变量驱动）
├── pipeline.py               # 下载 + ASR 主流程
├── requirements.txt
├── LICENSE
├── .gitignore
├── scripts/
│   ├── login_douyin.py       # Playwright 登录，保存 state/state.json
│   ├── fetch_aweme_urls.py   # 抓博主全量作品 + 生成候选下载队列
│   ├── taxonomy.py           # 三层规则分类
│   ├── extract_clips.py      # 关键词片段抽取（可选）
│   ├── cluster.py            # TF-IDF + KMeans 聚类（可选）
│   ├── frames.py             # 等间隔抽帧
│   ├── llm_parse.py          # 四层结构化解析
│   ├── summarize.py          # 策略模式归并
│   ├── export_csv.py         # 导出 CSV
│   └── stats.py              # 解析结果统计与质检
└── examples/
    ├── sample_parse.json     # 单条解析结果示例（虚构数据）
    └── sample_config.env     # 环境变量模板
```

运行时数据默认写在 `./workspace/`（已加入 `.gitignore`，不会进版本库）：

```
workspace/
├── state/      # state.json（登录态）、aweme_urls.json、dl_queue.json、code.txt、二维码截图等
├── data/
│   ├── videos/ audio/ text/ meta/ frames/ models/
├── analysis/   # 每条视频的 JSON、cost.jsonl、strategies.json、CSV、stats.json
└── logs/
```

---

## 环境要求

- Python **3.10+**
- `ffmpeg`（命令行可直接执行，用于抽音频与抽帧）
- 磁盘空间：450 条约 30~40GB（视频 320MB + 音频 + 模型 + 结果，视博主视频量而定）
- 内存：ASR 建议 ≥4GB
- 能访问抖音网页、视频 CDN 与所选的 LLM 接口

系统依赖（Ubuntu/Debian）：

```bash
sudo apt-get update && sudo apt-get install -y ffmpeg python3-venv python3-pip
```

---

## 安装

```bash
git clone https://github.com/Yaoav/douyin-video-pipeline.git
cd douyin-video-pipeline

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Playwright 浏览器
python3 -m playwright install chromium
# 若系统缺依赖: python3 -m playwright install --with-deps chromium

# 中文 ASR 模型（sherpa-onnx paraformer，约 230MB）
mkdir -p workspace/data/models/sherpa-onnx-paraformer-zh
# 方式一：HuggingFace
pip install -U huggingface_hub
huggingface-cli download pengzhendong/sherpa-onnx-paraformer-zh \
  --local-dir workspace/data/models/sherpa-onnx-paraformer-zh
# 方式二：手动从 ModelScope / HuggingFace 下载后放入该目录
# 确保目录下存在：model.int8.onnx 与 tokens.txt
```

如果模型放在别处，设置 `ASR_MODEL_DIR=/path/to/model-dir`（目录内同样需要 `model.int8.onnx` 与 `tokens.txt`）。

---

## 配置（环境变量）

复制模板并按需修改：

```bash
cp examples/sample_config.env .env
# 编辑 .env 后加载
set -a; source .env; set +a
```

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DT_HOME` | `./workspace` | 运行数据根目录；`state/ data/ analysis/ logs/` 都在其下 |
| `DOUYIN_PHONE` | 空 | 抖音登录手机号，仅 `login_douyin.py` 使用；也可用 `--phone` 传入 |
| `LLM_API_URL` | `https://copilot.tencent.com/v2/chat/completions` | OpenAI 兼容的 SSE 对话接口地址 |
| `LLM_MODEL` | `glm-5.3-flash` | 模型名 |
| `LLM_API_KEY` | 空 | LLM 接口密钥，**只从环境变量读取**，不落盘、不进仓库 |
| `ASR_MODEL_DIR` | `workspace/data/models/sherpa-onnx-paraformer-zh` | paraformer 模型目录 |

不同服务商的鉴权头可能不同：`common.py` 默认发送 `X-API-Key`，若你的接口用 `Authorization: Bearer`，改 `common.py` 里的 `llm_headers()` 即可。

---

## 使用步骤

以下命令均在项目根目录执行。

### 1. 登录抖音，保存登录态

```bash
export DOUYIN_PHONE=你的手机号
python3 scripts/login_douyin.py
# 本机有桌面环境时可用窗口模式，直接扫码更直观：
# python3 scripts/login_douyin.py --headed
```

流程：

1. 脚本打开抖音首页并点击「登录」，填入手机号并点击「获取验证码」；
2. 把收到的 6 位验证码写入 `workspace/state/code.txt`（脚本每 2 秒轮询）；
3. 提交后如出现「使用原设备扫码」，二维码会保存到 `workspace/state/qr_verify.png`（无头模式需另开窗口查看该文件），用抖音 App 扫码确认；
4. 检测到 `sessionid` 等登录 cookie 后，写入 `workspace/state/state.json`（约 150KB，含 cookies），并打印 `LOGIN_OK`。

> `state/state.json` 等同于登录态，**不要提交、不要外传**；过期后重新执行本步骤即可。

### 2. 抓取博主作品列表

在博主主页 URL `https://www.douyin.com/user/<SEC_UID>` 中取 `SEC_UID`：

```bash
python3 scripts/fetch_aweme_urls.py \
  --user-url 'https://www.douyin.com/user/<SEC_UID>' \
  --top 12 --min-sec 300
```

- 输出 `workspace/state/aweme_urls.json`：全量作品（id / 描述 / 时长 / 互动数 / 视频直链）。
- 输出 `workspace/state/dl_queue.json`：`时长 ≥ min-sec` 且带直链的作品，按收藏数取前 `--top` 条，作为下载队列。

### 3. 下载并转写

```bash
# 先小样本验证链路
python3 pipeline.py --stage dl --workers 4 --limit 3
python3 pipeline.py --stage asr --limit 3

# 全量
python3 pipeline.py --stage dl --workers 4
python3 pipeline.py --stage asr --chunk 30
```

- `dl`：多线程下载 `data/videos/<id>.mp4`，ffmpeg 抽 16k 单声道 `data/audio/<id>.wav`；已存在且大小达标自动跳过。
- `asr`：`sherpa-onnx` paraformer 模型按 30 秒分段转写，写 `data/text/<id>.txt` 与 `data/meta/<id>.json`；已存在自动跳过。
- 也可只跑某一阶段：`--stage dl` 或 `--stage asr`。

### 4. 规则分类 / 片段抽取 / 聚类（可选）

```bash
python3 scripts/taxonomy.py          # -> data/taxonomy.json
python3 scripts/extract_clips.py     # -> data/text/clips.json
python3 scripts/cluster.py --k 10    # -> data/clusters.json
```

`taxonomy.py` 从三个维度给每条视频打分：主题（黄金/加密/美股/宏观/心态/盘口）、可量化度（D1 数字密集 / D2 少量数字 / D3 纯理念）、可移植性（P1 可直接编码 / P2 高频不可移植 / P3 需盘口数据），并按「入场+风控+周期」是否同窗出现给出 R0~R1 规则等级与综合分。

### 5. 抽帧 + LLM 四层解析

```bash
export LLM_API_KEY=你的密钥
python3 scripts/llm_parse.py --limit 5          # 先试 5 条，确认接口可用
python3 scripts/llm_parse.py --workers 4 --budget 400
```

- 先跑 `scripts/frames.py` 也可预抽帧（`llm_parse.py` 也会按需自动抽帧）；
- 每条视频调用一次：转写文本（截取末 12000 字）+ 3~8 张关键帧，输出 `analysis/<id>.json`；
- 幂等：已存在且可解析的 JSON 自动跳过；失败记 `analysis/failed.jsonl`；每次花费记 `analysis/cost.jsonl`；
- `--budget` 为累计额度上限（读取接口返回的 `usage.credit`），达到后停止提交新任务。

### 6. 归并策略模式 + 导出

```bash
python3 scripts/summarize.py --batches 8         # -> analysis/strategies.json（≤30 个模式）
python3 scripts/export_csv.py                    # -> rules_index.csv / videos_index.csv
python3 scripts/stats.py                         # -> analysis/stats.json
```

### 一条龙命令

```bash
set -a; source .env; set +a
python3 scripts/login_douyin.py
python3 scripts/fetch_aweme_urls.py --user-url "$PROFILE_URL" --top 12 --min-sec 300
python3 pipeline.py --stage all --workers 4
python3 scripts/taxonomy.py
python3 scripts/extract_clips.py
python3 scripts/cluster.py --k 10
python3 scripts/frames.py
python3 scripts/llm_parse.py --workers 4 --budget 400
python3 scripts/summarize.py --batches 8
python3 scripts/export_csv.py
python3 scripts/stats.py
```

---

## 输出与数据格式

| 文件 | 说明 |
|---|---|
| `workspace/state/aweme_urls.json` | 博主全量作品数组：`id / desc / sec / create_time / digg / collect / comment / share / play / urls[]` |
| `workspace/state/dl_queue.json` | 候选下载队列（子集） |
| `workspace/data/text/<id>.txt` | ASR 转写纯文本 |
| `workspace/data/meta/<id>.json` | 视频元数据 + 转写字数 |
| `workspace/data/taxonomy.json` | 每条视频的 `topic / quant / port / rule / score / hits / density` |
| `workspace/data/clusters.json` | 每簇 `size / keywords / rule_mix / reps` |
| `workspace/data/frames/<id>/*.jpg` | 关键帧截图（文件名即秒数） |
| `workspace/analysis/<id>.json` | 单条视频四层解析结果（结构见 `examples/sample_parse.json`） |
| `workspace/analysis/strategies.json` | 归并后的策略模式库（`patterns[]` + `src_rules`） |
| `workspace/analysis/rules_index.csv` | 规则级明细表（每条规则一行，UTF-8-SIG） |
| `workspace/analysis/videos_index.csv` | 视频级总表（每条视频一行） |
| `workspace/analysis/stats.json` | 覆盖数、四层非空率、移植判定分布、成本统计 |

---

## 脱敏说明

本仓库只包含代码与虚构示例，**不包含任何真实抓取数据**。发布前已做如下处理：

| 项目 | 处理方式 |
|---|---|
| 真实博主 `sec_user_id` | 已从源码移除，改为 `--sec-uid` / `--user-url` 参数传入 |
| 登录手机号 | 已从登录脚本移除，改为 `DOUYIN_PHONE` 环境变量 / `--phone` 参数 |
| 登录 cookies / 浏览器 profile | `state/` 全目录不入库（`.gitignore`），仓库无 `state.json` |
| 验证码、二维码截图、登录日志 | 不入库（`state/` 与 `*.log` 均被忽略） |
| LLM API Key | 原脚本读取本地密钥文件，现改为只读环境变量 `LLM_API_KEY`，无默认密钥 |
| 原始视频 / 音频 / 转写文本 / 解析结果 | 共约 36GB，全部排除，未进入仓库 |
| 本地绝对路径 | 统一改为 `DT_HOME`（默认 `./workspace`），路径由环境变量派生 |
| 历史排查脚本（登录 v1~v7、探针、截图等） | 未收入仓库，只保留最终可用的干净版本 |
| 第三方下载器目录 `douk/` | 未收入（含其 `.git`、`.venv`），与主流程无关 |

如果要在自己的机器上运行，请自建 `.env` 并确保 `workspace/`、`state/` 始终被 `.gitignore` 排除；提交前可用下述命令自检：

```bash
git grep -nEi 'sessionid|passport_assist|ghp_|sk-[A-Za-z0-9]|手机号' || echo "clean"
```

---

## 常见问题

**Q: `login_douyin.py` 一直停在等待验证码？**
确认验证码已按 6 位数字写入 `workspace/state/code.txt`（只写数字，不要带空格/换行以外的内容）。无头模式下扫码需要打开 `workspace/state/qr_verify.png` 用抖音 App 扫；有桌面环境建议 `--headed`。

**Q: `fetch_aweme_urls.py` 返回 0 条？**
登录态过期（重新执行登录脚本），或页面结构/接口参数有变化（抖音前端更新）。先在浏览器确认能正常打开该博主主页并看到作品列表；必要时调整 `FETCH_JS` 中的 `version_code` 等参数。

**Q: 下载大量失败（403/超时）？**
视频直链有时效性，重新跑一次 `fetch_aweme_urls.py` 刷新 `urls` 后再下载；降低 `--workers`，避免触发限流。请克制并发与请求频率。

**Q: ASR 报模型文件不存在？**
确认 `ASR_MODEL_DIR`（默认 `workspace/data/models/sherpa-onnx-paraformer-zh`）下直接有 `model.int8.onnx` 和 `tokens.txt` 两个文件。若用 `huggingface-cli download` 后目录多了一层 `snapshots/master/`，把这两个文件移动到/软链到模型目录，或把 `ASR_MODEL_DIR` 指向实际目录。

**Q: LLM 调用返回 HTTP 4xx？**
检查 `LLM_API_KEY`、`LLM_API_URL`、`LLM_MODEL` 是否匹配你的服务；若服务要求 `Authorization: Bearer`，改 `common.py` 的 `llm_headers()`。可先用 `--limit 1` 看 `analysis/failed.jsonl` 中的错误摘要。

**Q: 视频太多，磁盘/费用扛不住？**
先用 `fetch_aweme_urls.py --top 12 --min-sec 300` 只取长视频候选；`pipeline.py --limit N` 控制条数；`llm_parse.py --budget` 控制额度。`pipeline.py` 下载保留原 mp4，如只需文本可在确认转写完成后自行清理 `data/videos/`。

**Q: 可以换别的 ASR / 转写工具吗？**
可以。只要把转写结果保存为 `workspace/data/text/<id>.txt`（UTF-8），后续分类、抽帧、解析、导出都不依赖具体 ASR 实现。

---

## 合规声明

- 本项目仅用于个人学习、研究与技术演示，不提供任何数据下载服务。
- 使用时请遵守目标平台的服务条款、`robots.txt` 与当地法律法规；仅抓取你有权访问的公开内容。
- 不要绕过验证码、风控或访问控制；不要高频请求；不要将下载的视频、音频、转写文本或解析结果用于商业转载、二次分发或侵犯他人著作权。
- 登录须使用你本人的账号，并自行妥善保管 `state/state.json` 等凭据。
- 因使用本项目产生的任何数据合规、账号或法律风险由使用者自行承担。

---

## License

[MIT](LICENSE)
