# -*- coding: utf-8 -*-
"""阶段 7：VLM 批量打标 — 硅基流动 Qwen-VL 全量重打所有唯一页（可中断恢复）"""

import base64
import json
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import psycopg2
import requests
from tqdm import tqdm

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / "scripts"))
from config import DB_CONFIG, LOG_DIR

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_DIR / "07_vlm_tag.log"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

API_KEY = "sk-trphpecxdudapagzhrbgsumssvyergfkckkceezbvlqplwwg"
BASE_URL = "https://api.siliconflow.cn/v1/chat/completions"
MODEL = "Qwen/Qwen3.6-35B-A3B"
CONCURRENCY = 3
MAX_RETRIES = 3
STATE_FILE = BASE_DIR / "output" / "phase7_state.json"
BATCH_SAVE_INTERVAL = 50

PROMPT = """你是一个医学PPT文档分析助手。分析这张幻灯片图片，输出严格JSON格式，不要多余文字。

topics 从以下列表中选择最匹配的主题标签（最多3个）：
GCP机构, 研究病房/临床研究电子病历, 试验项目管理, IIT, CRO, SMO, 药物警戒, 伦理审查,
科研管理, EDC, 生物样本, 专病数据库, 随访管理,
HIS/EMR, 互联互通, 数据中心/CDR, 数据治理, 数据安全,
AI/人工智能, 区域协同, 患者管理, 药研协作, 概览/架构, 封面/目录

chart_types 从以下列表选择（最多2个，不是这些类型则输出空数组）：
流程图, 架构图, 数据表格, 柱状图, 饼图, 折线图, 时间轴

summary: 用一句话概括幻灯片内容（20字以内）

输出格式：
{"topics":[], "chart_types":[], "summary":""}"""


def encode_image(image_path: str) -> str:
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode()


def call_vlm(image_b64: str) -> dict:
    payload = {
        "model": MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image_b64}},
                {"type": "text", "text": PROMPT},
            ],
        }],
        "max_tokens": 300,
        "enable_thinking": False,
        "temperature": 0.1,
    }
    resp = requests.post(
        BASE_URL,
        headers={"Authorization": "Bearer " + API_KEY, "Content-Type": "application/json"},
        json=payload,
        timeout=120,
    )
    if resp.status_code == 429:
        time.sleep(5)
        return call_vlm(image_b64)

    resp.raise_for_status()
    data = resp.json()
    raw = data["choices"][0]["message"]["content"]
    raw = raw.strip()
    if "```" in raw:
        for block in raw.split("```"):
            block = block.strip()
            if block.startswith("json"):
                block = block[4:].strip()
            if block.startswith("{") and block.endswith("}"):
                raw = block
                break
    # ── JSON 解析 + 截断恢复 ──
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # 尝试修复截断的 JSON（补上结束符）
        for suffix in ['"}]', '"]', '}"]', '"}]}', '"]}', '"]}]', '}]', '"]}]}']:
            try:
                return json.loads(raw + suffix)
            except json.JSONDecodeError:
                pass
        logger.error("JSON解析失败，原始: %s", raw[:300])
        raise


def load_state() -> dict:
    if STATE_FILE.exists() and STATE_FILE.stat().st_size > 0:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"processed_ids": [], "model": MODEL, "total": 0, "error_ids": {}}


def save_state(state: dict):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.rename(STATE_FILE)


def main():
    state = load_state()
    processed_set = set(state["processed_ids"])

    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()
    cur.execute("""
        SELECT id::text, image_path, source_file, page_num
        FROM ppt_pages WHERE is_duplicate_of IS NULL
          AND image_path NOT LIKE '%BAD_PATH%'
        ORDER BY source_file, page_num
    """)
    all_pages = cur.fetchall()
    conn.close()

    total = len(all_pages)
    state["total"] = total
    logger.info("总共 %d 张有效页，已处理 %d 张", total, len(processed_set))

    pending = [r for r in all_pages if r[0] not in processed_set]
    if not pending:
        logger.info("所有页面已处理完毕！")
        return

    logger.info("待处理 %d 张，模型: %s", len(pending), MODEL)

    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()
    pbar = tqdm(total=total, initial=len(processed_set), desc="VLM Tagging")

    while pending:
        batch = pending[:CONCURRENCY]
        pending = pending[CONCURRENCY:]

        with ThreadPoolExecutor(max_workers=CONCURRENCY) as executor:
            def make_task(ip):
                return lambda: call_vlm(encode_image(ip))
            fut_map = {}
            for pid, img_path, src, pg in batch:
                task = make_task(img_path)
                fut = executor.submit(task)
                fut_map[fut] = (pid, img_path, src, pg)

            for fut in as_completed(fut_map):
                pid, img_path, src, pg = fut_map[fut]
                try:
                    result = fut.result()
                    cur.execute(
                        "UPDATE ppt_pages SET ai_tags = %s WHERE id = %s",
                        (json.dumps(result, ensure_ascii=False), pid),
                    )
                    conn.commit()
                    processed_set.add(str(pid))
                    state["processed_ids"].append(str(pid))
                    pbar.update(1)
                except Exception as e:
                    err_msg = str(e)[:120]
                    retried = False
                    for attempt in range(MAX_RETRIES):
                        try:
                            result = call_vlm(encode_image(img_path))
                            cur.execute(
                                "UPDATE ppt_pages SET ai_tags = %s WHERE id = %s",
                                (json.dumps(result, ensure_ascii=False), pid),
                            )
                            conn.commit()
                            processed_set.add(str(pid))
                            state["processed_ids"].append(str(pid))
                            pbar.update(1)
                            retried = True
                            break
                        except Exception:
                            time.sleep(1)
                    if not retried:
                        logger.warning("[%s P%s] 失败: %s", src, pg, err_msg)
                        state["error_ids"][str(pid)] = err_msg
                        processed_set.add(str(pid))
                        state["processed_ids"].append(str(pid))
                        pbar.update(1)

        if len(state["processed_ids"]) % BATCH_SAVE_INTERVAL < CONCURRENCY or not pending:
            save_state(state)

    save_state(state)
    pbar.close()
    cur.close()
    conn.close()
    logger.info("完成！总计 %d / %d 页", len(processed_set), total)
    if state["error_ids"]:
        logger.warning("失败 %d 页", len(state["error_ids"]))


if __name__ == "__main__":
    main()
