"""阶段 4：智能去重与打标

双重比对去重（CLIP 向量 + OCR 文本 Jaccard）
+ 层级关键词自动打标（ocr_text 正则提取）
"""

import json
import logging
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import psycopg2
from tqdm import tqdm

from config import (
    DB_CONFIG, OUTPUT_DIR, LOG_DIR,
    CLIP_SIM_THRESHOLD, OCR_JACCARD_THRESHOLD,
    LOG_LEVEL,
)

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "04_dedup_tag.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

STATE_FILE = OUTPUT_DIR / "phase4_state.json"


# ---------- 层级主题标签体系 ----------
# 结构：{category: {child_tag: [keywords]}}
# 存储到 DB 时展平为 topics: [child_tag, ...]
TOPIC_CATEGORIES = {
    "临床试验/GCP": {
        "GCP机构": ["GCP机构", "药物临床试验机构", "机构认证", "GCP认证"],
        "研究病房/临床研究电子病历": ["研究病房", "临床研究电子病历", "REMS", "临床研究病房"],
        "试验项目管理": ["试验项目", "立题", "方案设计", "项目管理", "试验设计"],
        "IIT": ["研究者发起的临床", "IIT", "研究者发起的临床试验", "IIT项目"],
        "CRO": ["CRO", "临床监查", "临床运营", "临床研究协调"],
        "SMO": ["SMO", "现场管理", "现场协调", "CRC"],
        "药物警戒": ["药物警戒", "PV", "不良反应", "药物安全", "药物警戒系统"],
        "伦理审查": ["伦理审查", "知情同意", "IRB", "伦理委员会", "知情同意书"],
    },
    "科研/IIT": {
        "科研管理": ["科研项目管理", "研究者", "科研", "学术研究"],
        "EDC": ["电子数据采集", "EDC系统", "临床数据采集", "EDC"],
        "生物样本": ["样本库", "生物样本", "标本", "样本管理", "生物样本库"],
        "专病数据库": ["专病数据库", "专病队列", "患者数据", "专病库", "疾病数据库"],
        "随访管理": ["随访", "队列研究", "患者随访", "随访管理", "随访系统"],
    },
    "医疗信息化/HIT": {
        "HIS/EMR": ["电子病历", "HIS系统", "医院信息系统", "EMR", "智慧医院"],
        "互联互通": ["互联互通", "标准化", "评级测评", "互联互通测评", "HIES"],
        "数据中心/CDR": ["临床数据中心", "CDR", "数据平台", "临床数据", "数据中心"],
        "数据治理": ["数据治理", "主数据", "元数据", "数据管理", "数据标准"],
        "数据安全": ["数据安全", "隐私保护", "脱敏", "安全", "数据脱敏"],
    },
    "特殊类别": {
        "AI/人工智能": ["人工智能", "AI", "辅助诊断", "影像AI", "智能诊断", "AI医疗"],
        "区域协同": ["医联体", "分级诊疗", "区域协同", "专科联盟", "区域健康", "医共体"],
        "患者管理": ["患者管理", "慢病管理", "健康管理", "患者服务"],
        "药研协作": ["药物研发", "上市后研究", "RWE", "真实世界证据", "药物警戒"],
    },
    "系统类": {
        "概览/架构": ["解决方案", "架构图", "产品功能", "系统架构", "整体架构", "平台架构"],
        "封面/目录": ["封面", "目录", "AGENDA", "CONTENTS", "扉页"],
    },
}

# 所有子类标签的扁平列表（用于快速判断）
ALL_TOPIC_TAGS = [child for cat in TOPIC_CATEGORIES.values() for child in cat]

# 图表类型（扁平 7 种，保持不变）
CHART_KEYWORDS = {
    "流程图": ["流程", "流程图", "workflow", "工作流"],
    "架构图": ["架构", "架构图", "architecture", "系统架构", "架构设计"],
    "数据表格": ["列表", "明细", "表格", "清单", "目录", "数据表"],
    "柱状图": ["柱状图", "柱形图", "增长", "对比", "bar chart", "条形图"],
    "饼图": ["占比", "饼图", "比例", "pie chart", "构成比"],
    "折线图": ["趋势", "趋势图", "折线", "line chart", "走势图"],
    "时间轴": ["里程碑", "时间轴", "阶段", "timeline", "进度"],
}

ALL_CHART_TAGS = list(CHART_KEYWORDS.keys())


def jaccard_similarity(text_a: str, text_b: str, n: int = 3) -> float:
    """基于 n-gram 字符重合度的 Jaccard 相似度。"""
    def ngrams(s: str, n: int):
        s = s.lower()
        return set(s[i:i+n] for i in range(len(s) - n + 1))

    agrams = ngrams(text_a or "", n)
    bgrams = ngrams(text_b or "", n)
    if not agrams or not bgrams:
        return 0.0
    intersection = len(agrams & bgrams)
    union = len(agrams | bgrams)
    return intersection / union if union else 0.0


def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    """两个向量的余弦相似度。"""
    norm_a = np.linalg.norm(vec_a)
    norm_b = np.linalg.norm(vec_b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(np.dot(vec_a, vec_b) / (norm_a * norm_b))


def tag_from_ocr(ocr_text: str) -> dict:
    """从 OCR 文本中自动提取 topic（层级）和 chart_type 标签。"""
    ocr_lower = (ocr_text or "").lower()

    topics = []
    for category, children in TOPIC_CATEGORIES.items():
        for child_tag, keywords in children.items():
            if any(kw in ocr_text or kw.lower() in ocr_lower for kw in keywords):
                topics.append(child_tag)
                break  # 每个 category 只选一个 tag（优先匹配靠前的）

    charts = [
        chart for chart, keywords in CHART_KEYWORDS.items()
        if any(kw in ocr_text or kw.lower() in ocr_lower for kw in keywords)
    ]

    return {
        "topics": topics[:5],    # 最多 5 个主题标签
        "chart_types": charts[:2],
    }


def get_connection():
    return psycopg2.connect(**DB_CONFIG)


def fetch_all_with_embedding(conn) -> list[dict]:
    """获取所有有 vision_embedding 的记录。"""
    cur = conn.cursor()
    cur.execute("""
        SELECT id, source_file, page_num, ocr_text, vision_embedding,
               md5_hash, phash, is_duplicate_of
        FROM ppt_pages
        WHERE vision_embedding IS NOT NULL
        ORDER BY source_file, page_num
    """)
    rows = cur.fetchall()
    cur.close()

    records = []
    for r in rows:
        emb_raw = r[4]
        if isinstance(emb_raw, str):
            emb = np.array(json.loads(emb_raw))
        elif hasattr(emb_raw, "__iter__") and not isinstance(emb_raw, str):
            emb = np.array(emb_raw)
        else:
            continue

        records.append({
            "id": str(r[0]),
            "source_file": r[1],
            "page_num": r[2],
            "ocr_text": r[3],
            "vision_embedding": emb,
            "md5_hash": r[5],
            "phash": r[6],
            "is_duplicate_of": str(r[7]) if r[7] else None,
        })
    return records


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"dedup_done": False, "tagging_done": False, "updated": 0}


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def run_dedup(records: list[dict]):
    """双重比对去重：CLIP 相似度 > 阈值 AND OCR Jaccard > 阈值"""
    n = len(records)
    logger.info("Starting dedup among %d records (O(n²) comparison)...", n)

    # 按 MD5 先分组：同 MD5 的直接标记
    md5_groups: dict[str, list[int]] = defaultdict(list)
    for i, rec in enumerate(records):
        md5_groups[rec["md5_hash"]].append(i)

    conn = get_connection()
    cur = conn.cursor()
    marked_as_dup = set()

    # 同 MD5 直接标记
    for md5, indices in md5_groups.items():
        if len(indices) > 1:
            primary = indices[0]
            for dup_idx in indices[1:]:
                marked_as_dup.add(dup_idx)
                cur.execute(
                    "UPDATE ppt_pages SET is_duplicate_of = %s WHERE id = %s",
                    (records[primary]["id"], records[dup_idx]["id"]),
                )

    # 向量 + OCR 双重比对
    for i in tqdm(range(n), desc="Dedup scan"):
        if i in marked_as_dup:
            continue
        for j in range(i + 1, n):
            if j in marked_as_dup:
                continue

            sim = cosine_similarity(
                records[i]["vision_embedding"],
                records[j]["vision_embedding"],
            )
            if sim < CLIP_SIM_THRESHOLD:
                continue

            ocr_sim = jaccard_similarity(
                records[i]["ocr_text"] or "",
                records[j]["ocr_text"] or "",
            )
            if ocr_sim >= OCR_JACCARD_THRESHOLD:
                marked_as_dup.add(j)
                cur.execute(
                    "UPDATE ppt_pages SET is_duplicate_of = %s WHERE id = %s",
                    (records[i]["id"], records[j]["id"]),
                )
                conn.commit()

    # Transitive dedup：传递闭包
    _collapse_transitive(cur, conn)

    conn.commit()
    cur.close()
    conn.close()
    logger.info("Dedup done: %d pages marked as duplicate", len(marked_as_dup))


def _collapse_transitive(cur, conn):
    """传递去重：如果 A→B 且 B→C，则把 C 也标记为 A 的重复。"""
    # 找到所有有上级但上级也有上级的记录，层层向上找根
    cur.execute("""
        WITH RECURSIVE chain AS (
            SELECT id, is_duplicate_of as parent, 1 as depth
            FROM ppt_pages WHERE is_duplicate_of IS NOT NULL
            UNION ALL
            SELECT p.id, c.parent, c.depth + 1
            FROM ppt_pages p
            JOIN chain c ON p.is_duplicate_of = c.id
            WHERE c.depth < 10
        )
        SELECT id, parent FROM chain WHERE depth > 1
    """)
    transitive_updates = cur.fetchall()

    # 对于每个有多级上级的，找到根节点后直接指向根
    root_map = {}
    for row_id, immediate_parent in transitive_updates:
        if row_id not in root_map:
            # 向上遍历找到根
            visited = set()
            current = immediate_parent
            while True:
                if current in visited:
                    break
                visited.add(current)
                cur.execute(
                    "SELECT is_duplicate_of FROM ppt_pages WHERE id = %s",
                    (current,))
                result = cur.fetchone()
                if not result or result[0] is None:
                    root_map[row_id] = current
                    break
                parent = result[0]
                if parent == current:  # self-loop guard
                    break
                current = parent

    for row_id, root in root_map.items():
        cur.execute(
            "UPDATE ppt_pages SET is_duplicate_of = %s WHERE id = %s AND is_duplicate_of != %s",
            (root, row_id, root))
    conn.commit()
    logger.info("Transitive dedup: resolved %d multi-level chains", len(root_map))


def run_tagging(records: list[dict]):
    """基础打标：从 OCR 文本提取主题和图表类型标签，写入 ai_tags。"""
    conn = get_connection()
    cur = conn.cursor()
    tagged = 0

    for rec in tqdm(records, desc="Tagging"):
        tags = tag_from_ocr(rec["ocr_text"] or "")
        if tags["topics"] or tags["chart_types"]:
            cur.execute(
                "UPDATE ppt_pages SET ai_tags = %s WHERE id = %s",
                (json.dumps(tags), rec["id"]),
            )
            tagged += 1

    conn.commit()
    cur.close()
    conn.close()
    logger.info("Tagged %d / %d pages with ai_tags", tagged, len(records))


def main():
    start = time.perf_counter()

    state = load_state()

    conn = get_connection()
    records = fetch_all_with_embedding(conn)
    conn.close()
    logger.info("Loaded %d records with embeddings", len(records))

    if not state["dedup_done"]:
        run_dedup(records)
        state["dedup_done"] = True
        save_state(state)
    else:
        logger.info("Dedup already done — skipping")

    if not state["tagging_done"]:
        run_tagging(records)
        state["tagging_done"] = True
        save_state(state)
    else:
        logger.info("Tagging already done — skipping")

    elapsed = time.perf_counter() - start

    print(f"\n{'='*60}")
    print(f"  Phase 4 Complete ({elapsed:.1f}s)")
    print(f"  Dedup: {state['dedup_done']}, Tagging: {state['tagging_done']}")
    print(f"  Topics: {len(ALL_TOPIC_TAGS)} | Charts: {len(ALL_CHART_TAGS)}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()