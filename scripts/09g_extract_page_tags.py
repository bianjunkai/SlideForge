# -*- coding: utf-8 -*-
"""单页 VLM 理解：对剩余 3,190 张权威页跑 qwen3.5-35b-a3b。

输入：output/remaining_pages_v3_no_covers.csv
输出：
  - output/page_tags.json  (key: "source|page" → {ocr_text, summary, topics, chart_type})
  - output/page_tags.csv   (扁平化)
  - output/logs/09g_failed.json (失败清单)

特性：
  - 5 并发（线程池）
  - 断点续跑（已存在的 key 跳过）
  - 单页失败 3 次重试 + 指数退避
  - 控制台进度条
"""

import os
import sys
import json
import csv
import base64
import time
import logging
import argparse
import threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
sys.path.insert(0, str(BASE_DIR / "scripts"))

from config import OUTPUT_DIR, LOG_DIR  # noqa: E402

# ── 配置 ─────────────────────────────────────────────────────────────
API_KEY = os.getenv("DASHSCOPE_API_KEY")
API_BASE = os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
API_URL = f"{API_BASE}/chat/completions"
MODEL = os.getenv("DASHSCOPE_MODEL", "qwen3.5-35b-a3b")

CONCURRENCY = 5
RETRY_MAX = 3
TIMEOUT = 60
MAX_TOKENS = 1500

CSV_IN = OUTPUT_DIR / "remaining_pages_v3_no_covers.csv"
JSON_OUT = OUTPUT_DIR / "page_tags.json"
CSV_OUT = OUTPUT_DIR / "page_tags.csv"
FAILED_OUT = OUTPUT_DIR / "page_tags_failed.json"
LOG_FILE = LOG_DIR / "09g_extract_page_tags.log"

PROMPT = """你是一个PPT内容理解助手。看这张PPT单页，提取以下信息，以纯JSON格式返回(不要任何其他文字、不要 markdown 代码块包裹):

{
  "ocr_text": "页面主要文字片段(前 250 字以内)，保留关键词供搜索。数据表格只保留表头和前几行代表。",
  "summary": "20-50字描述这一页核心内容(讲什么主题/什么图表/什么数据)，要具体不要空话。",
  "topics": ["主题1", "主题2"],   // 1-3 个中文短词(2-4字)，如 'GCP机构' 'SOP流程' '产品架构'
  "chart_type": "流程图|架构图|组织架构图|数据表|柱状图|折线图|饼图|纯文字|封面|封底|示意图|其他"
}

只返回 JSON 对象本身。"""

CHART_TYPES = {
    "流程图", "架构图", "组织架构图", "数据表", "柱状图",
    "折线图", "饼图", "纯文字", "封面", "封底", "示意图", "其他",
}


# ── 日志 ─────────────────────────────────────────────────────────────
LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("09g")


# ── 解析 ─────────────────────────────────────────────────────────────
def parse_json_response(text: str) -> dict | None:
    """从模型返回里抠出 JSON。容错处理 markdown / 噪声。"""
    if not text:
        return None
    t = text.strip()

    if t.startswith("```"):
        for fence_end in ("```", "\n```"):
            idx = t.find(fence_end, 3)
            if idx > 0:
                inner = t[3:idx].strip()
                if inner.startswith("json"):
                    inner = inner[4:].strip()
                if inner.startswith("{"):
                    t = inner
                    break

    if "{" in t:
        s = t.find("{")
        e = t.rfind("}")
        if s >= 0 and e > s:
            t = t[s:e + 1]

    try:
        return json.loads(t)
    except Exception:
        return None


def normalize_tags(d: dict) -> dict | None:
    """校验 + 归一化模型返回的 dict。"""
    if not isinstance(d, dict):
        return None
    ocr = (d.get("ocr_text") or "").strip()
    summary = (d.get("summary") or "").strip()
    topics = d.get("topics") or []
    if not isinstance(topics, list):
        topics = []
    topics = [str(t).strip() for t in topics if str(t).strip()][:5]
    chart = str(d.get("chart_type") or "").strip()
    if chart not in CHART_TYPES:
        chart = "其他"
    if not summary and not ocr:
        return None
    return {"ocr_text": ocr, "summary": summary, "topics": topics, "chart_type": chart}


# ── 单页调用 ─────────────────────────────────────────────────────────
def encode_image(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode()


def call_once(image_b64: str) -> dict:
    """单次 API 调用，不重试。"""
    payload = {
        "model": MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
            ],
        }],
        "max_tokens": MAX_TOKENS,
        "temperature": 0.2,
    }
    resp = requests.post(
        API_URL,
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        json=payload,
        timeout=TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()


def process_one(row: dict, b64_cache: dict) -> tuple[str, dict | None, str]:
    """返回 (key, result_dict|None, err_msg)。"""
    key = f"{row['this_source']}|{row['this_page']}"
    img_path = Path(row["this_image"])
    if not img_path.exists():
        return key, None, f"image not found: {img_path}"

    if img_path not in b64_cache:
        b64_cache[img_path] = encode_image(img_path)
    b64 = b64_cache[img_path]

    last_err = ""
    for attempt in range(1, RETRY_MAX + 1):
        try:
            data = call_once(b64)
            content = data["choices"][0]["message"]["content"]
            parsed = parse_json_response(content)
            if parsed is None:
                last_err = f"json parse fail: {content[:200]!r}"
                time.sleep(2 ** attempt)
                continue
            normalized = normalize_tags(parsed)
            if normalized is None:
                last_err = f"normalize fail: {parsed!r}"
                time.sleep(2 ** attempt)
                continue
            return key, normalized, ""
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            time.sleep(2 ** attempt)

    return key, None, last_err


# ── 主流程 ───────────────────────────────────────────────────────────
def load_existing() -> dict:
    if JSON_OUT.exists():
        try:
            return json.loads(JSON_OUT.read_text(encoding="utf-8"))
        except Exception:
            log.warning("page_tags.json 损坏，重新开始")
    return {}


def save_results(results: dict, failed: dict, lock: threading.Lock) -> None:
    with lock:
        JSON_OUT.write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        FAILED_OUT.write_text(
            json.dumps(failed, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        with CSV_OUT.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=[
                "source_file", "page_num", "ocr_text", "summary", "topics", "chart_type"
            ])
            w.writeheader()
            for key, v in results.items():
                src, pg = key.split("|", 1)
                w.writerow({
                    "source_file": src,
                    "page_num": pg,
                    "ocr_text": v.get("ocr_text", ""),
                    "summary": v.get("summary", ""),
                    "topics": "|".join(v.get("topics", [])),
                    "chart_type": v.get("chart_type", "其他"),
                })


def main():
    if not API_KEY:
        log.error("DASHSCOPE_API_KEY 未设置，请检查 .env")
        return

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 张（测试用）")
    ap.add_argument("--concurrency", type=int, default=CONCURRENCY)
    ap.add_argument("--force", action="store_true", help="忽略已有结果，从头跑")
    ap.add_argument("--retry-failed", action="store_true", help="只重跑 page_tags_failed.json 里的页")
    args = ap.parse_args()

    if args.retry_failed:
        if not FAILED_OUT.exists():
            log.info("无失败页，无需 retry")
            return
        failed_raw = json.loads(FAILED_OUT.read_text(encoding="utf-8"))
        rows = [v["row"] for v in failed_raw.values()]
        FAILED_OUT.unlink()
        # 不清空 JSON_OUT！已存在的结果保留，只重跑失败的
        log.info("retry-failed: 重新跑 %d 张", len(rows))
    else:
        with CSV_IN.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        rows = [r for r in rows if r.get("is_authority") == "True"]
        log.info("输入(权威页): %d 行", len(rows))

    if args.limit > 0:
        rows = rows[:args.limit]
        log.info("限制: 只跑前 %d 张", len(rows))

    if args.force and JSON_OUT.exists():
        JSON_OUT.unlink()
    results = load_existing() if not args.force else {}
    failed = {}
    if FAILED_OUT.exists() and not args.force:
        try:
            failed = json.loads(FAILED_OUT.read_text(encoding="utf-8"))
        except Exception:
            failed = {}

    todo = [r for r in rows if f"{r['this_source']}|{r['this_page']}" not in results]
    log.info("已缓存: %d，待跑: %d", len(results), len(todo))

    if not todo:
        log.info("无待跑任务，结束")
        return

    save_lock = threading.Lock()
    b64_cache: dict = {}
    counter = {"done": 0, "ok": 0, "fail": 0}
    start = time.time()

    def _run(row):
        key, result, err = process_one(row, b64_cache)
        with save_lock:
            counter["done"] += 1
            if result is not None:
                results[key] = result
                counter["ok"] += 1
            else:
                failed[key] = {"row": row, "error": err}
                counter["fail"] += 1

            # 每 20 条写一次盘
            if counter["done"] % 20 == 0 or counter["done"] == len(todo):
                save_results(results, failed, threading.Lock())
                elapsed = time.time() - start
                rate = counter["done"] / elapsed
                eta = (len(todo) - counter["done"]) / rate if rate > 0 else 0
                log.info(
                    "进度 %d/%d  ok=%d fail=%d  速率 %.1f/s  ETA %.0fs",
                    counter["done"], len(todo), counter["ok"], counter["fail"], rate, eta
                )

    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = [ex.submit(_run, r) for r in todo]
        for f in as_completed(futs):
            f.result()  # 收集异常

    save_results(results, failed, threading.Lock())
    elapsed = time.time() - start
    log.info("完成  total=%d  ok=%d  fail=%d  耗时 %.1fs",
             counter["done"], counter["ok"], counter["fail"], elapsed)


if __name__ == "__main__":
    main()
