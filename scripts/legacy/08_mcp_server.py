# -*- coding: utf-8 -*-
"""MCP Server：PPT 智能检索 + 幻灯片合并工具"""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF
import numpy as np
import psycopg2
import torch
from mcp.server.fastmcp import FastMCP
from transformers import AutoModel, AutoProcessor

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / "scripts"))
from config import DB_CONFIG, CLIP_MODEL_NAME, IMAGE_DIR

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mcp-ppt-server")

mcp = FastMCP("PPT Search & Merge")

# ── 全局资源（惰性加载）──
_clip = None
_db = None


def get_db():
    global _db
    if _db is None or _db.closed:
        _db = psycopg2.connect(**DB_CONFIG)
    return _db


def get_clip():
    global _clip
    if _clip is None:
        device = "mps" if torch.backends.mps.is_available() else "cpu"
        processor = AutoProcessor.from_pretrained(CLIP_MODEL_NAME, trust_remote_code=True)
        model = AutoModel.from_pretrained(CLIP_MODEL_NAME, trust_remote_code=True).to(device)
        model.eval()
        _clip = (model, processor, device)
    return _clip


def find_source_pdf(source_file: str) -> Optional[Path]:
    """从 02_PDF中间件/ 中匹配 source_file 对应的原始 PDF"""
    pdf_dir = BASE_DIR / "02_PDF中间件"

    # 1) 精确匹配
    exact = pdf_dir / f"{source_file}.pdf"
    if exact.exists():
        return exact

    # 2) 模糊匹配（前缀/子串）
    for pdf in pdf_dir.glob("*.pdf"):
        name = pdf.stem
        if source_file in name or name in source_file:
            return pdf

    return None


# ═══════════════ Tools ═══════════════


@mcp.tool()
def search_slides(
    query: str = "",
    topics: str = "",
    chart_types: str = "",
    limit: int = 20,
) -> str:
    """搜索相关的 PPT 幻灯片页面。

    支持三种搜索方式（可组合）：
    - query: 自然语言语义搜索（如 "临床试验患者招募流程"）
    - topics: 逗号分隔的主题标签过滤（如 "试验项目管理,GCP机构"）
    - chart_types: 逗号分隔的图表类型（如 "流程图,架构图"）

    limit: 返回的最大结果数
    返回 JSON 数组，每项包含 id、source_file、page_num、summary、topics、chart_types
    """
    conn = get_db()
    cur = conn.cursor()

    # ── 解析过滤条件 ──
    topic_filter = [t.strip() for t in topics.split(",") if t.strip()] if topics else []
    chart_filter = [c.strip() for c in chart_types.split(",") if c.strip()] if chart_types else []

    # 基础 SQL（去重 + 排除 BAD_PATH）
    base_where = "WHERE p.is_duplicate_of IS NULL AND p.image_path NOT LIKE '%%BAD_PATH%%'"

    # 标签过滤
    if topic_filter:
        base_where += " AND p.ai_tags->'topics' ?| array[" + ",".join(f"'{t}'" for t in topic_filter) + "]"
    if chart_filter:
        base_where += " AND p.ai_tags->'chart_types' ?| array[" + ",".join(f"'{c}'" for c in chart_filter) + "]"

    # 语义搜索
    if query.strip():
        model, processor, device = get_clip()
        inputs = processor(text=[query], return_tensors="pt", padding=True).to(device)
        with torch.no_grad():
            out = model.get_text_features(**inputs)
        query_vec = out.pooler_output.float().cpu().numpy()
        query_vec = query_vec / np.linalg.norm(query_vec, axis=1, keepdims=True)

        # 向量搜索
        cur.execute(f"""
            SELECT p.id::text, p.source_file, p.page_num, p.ai_tags,
                   (p.vision_embedding <=> %s::vector) AS distance
            FROM ppt_pages p
            {base_where}
              AND p.vision_embedding IS NOT NULL
            ORDER BY distance
            LIMIT {limit}
        """, (query_vec[0].tolist(),))
    else:
        cur.execute(f"""
            SELECT p.id::text, p.source_file, p.page_num, p.ai_tags, NULL AS distance
            FROM ppt_pages p
            {base_where}
            ORDER BY p.source_file, p.page_num
            LIMIT {limit}
        """)

    rows = cur.fetchall()
    cur.close()

    if not rows:
        return json.dumps({"results": [], "message": "没有匹配的幻灯片"}, ensure_ascii=False)

    results = []
    for row in rows:
        pid, src, pg, tags, dist = row
        item = {
            "id": pid,
            "source_file": src,
            "page_num": pg,
            "summary": (tags or {}).get("summary", "") if isinstance(tags, dict) else "",
            "topics": (tags or {}).get("topics", []) if isinstance(tags, dict) else [],
            "chart_types": (tags or {}).get("chart_types", []) if isinstance(tags, dict) else [],
        }
        if dist is not None:
            item["similarity"] = round(float(dist), 4)
        results.append(item)

    return json.dumps({"results": results, "count": len(results)}, ensure_ascii=False, indent=2)


@mcp.tool()
def merge_presentation(slide_ids: str, output_name: str) -> str:
    """将指定的幻灯片页面合并成一个新的 PDF 文件。

    slide_ids: 逗号分隔的幻灯片 ID 列表，按顺序合并（如 "id1,id2,id3"）
    output_name: 输出文件名（不含路径，如 "我的汇报.pdf"）

    返回合并后的 PDF 文件路径
    """
    ids = [s.strip() for s in slide_ids.split(",") if s.strip()]
    if not ids:
        return "错误: slide_ids 为空"

    conn = get_db()
    cur = conn.cursor()

    # 收集来源信息
    tasks = []
    for pid in ids:
        cur.execute(
            "SELECT source_file, page_num FROM ppt_pages WHERE id = %s", (pid,)
        )
        row = cur.fetchone()
        if not row:
            cur.close()
            return f"错误: 未找到幻灯片 {pid}"
        tasks.append((pid, row[0], row[1]))
    cur.close()

    # 打开所有涉及的 PDF
    pdf_map = {}
    page_map = {}  # source_file → origin_pdf_path
    for pid, source, pg in tasks:
        if source not in pdf_map:
            path = find_source_pdf(source)
            if path is None:
                return f"错误: 找不到来源文件 {source} 在 02_PDF中间件/"
            try:
                pdf_map[source] = fitz.open(str(path))
                page_map[source] = str(path)
            except Exception as e:
                return f"错误: 无法打开 {path}: {e}"

    # 创建新 PDF 并插入页面
    merged = fitz.open()
    for pid, source, pg in tasks:
        doc = pdf_map[source]
        if pg < 1 or pg > len(doc):
            return f"错误: {source} 的页码 {pg} 超出范围 (1-{len(doc)})"
        merged.insert_pdf(doc, from_page=pg - 1, to_page=pg - 1)

    # 保存
    output_dir = BASE_DIR / "output" / "merged"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / output_name
    merged.save(str(output_path))
    merged.close()
    for doc in pdf_map.values():
        doc.close()

    sources = list(set(page_map.values()))
    return json.dumps({
        "output": str(output_path),
        "pages": len(tasks),
        "sources": sources,
    }, ensure_ascii=False, indent=2)


# ═══════════════ 入口 ═══════════════

if __name__ == "__main__":
    mcp.run(transport="stdio")
