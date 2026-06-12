# -*- coding: utf-8 -*-
"""MCP Server: 基于 VLM 标签 + CSV 的 PPT 单页检索 + 合并

数据源:
  - output/page_tags.json: 2,776 张权威页的 VLM 标签(ocr_text, summary, topics, chart_type)
  - output/remaining_pages_v3_no_covers.csv (filter is_authority=True): 2,821 行元数据

工具:
  - list_ppts: 列出所有源 PPT + 各自首页 summary(给 LLM 鸟瞰 corpus)
  - search_by_keyword: 在 ocr_text 上做关键词匹配
  - search_by_topic: 主题标签过滤
  - search_by_chart_type: 图表类型过滤
  - search_combined: 三种条件组合
  - get_page_detail: 取单页完整信息(含图片路径供 LLM 视觉读图)
  - merge_presentation: 把选中的页合并成 PDF
"""

import json
import csv
import logging
import sys
import re
from io import BytesIO
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF
from PIL import Image
from mcp.server.fastmcp import FastMCP

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / "scripts"))
from config import OUTPUT_DIR  # noqa: E402

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("csv-mcp")

mcp = FastMCP("PPT CSV Search & Merge")

# ── 数据加载(进程级缓存) ──────────────────────────────────────
_page_tags: dict = {}         # key "src|pg" → {ocr_text, summary, topics, chart_type}
_page_meta: dict = {}         # key "src|pg" → {source_file, page_num, filename, image_path, ppt_created}
_ppt_first_page: dict = {}    # source_file → first authority page key
_ppt_date: dict = {}          # source_file → ppt_created date


def _load_data() -> None:
    global _page_tags, _page_meta, _ppt_first_page, _ppt_date

    tag_path = OUTPUT_DIR / "page_tags.json"
    if not tag_path.exists():
        log.error("找不到 %s，请先跑 09g_extract_page_tags.py", tag_path)
        return
    _page_tags = json.loads(tag_path.read_text(encoding="utf-8"))
    log.info("加载 %d 条 VLM 标签", len(_page_tags))

    csv_path = OUTPUT_DIR / "remaining_pages_v3_no_covers.csv"
    with csv_path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("is_authority") != "True":
                continue
            key = f"{r['this_source']}|{r['this_page']}"
            _page_meta[key] = {
                "source_file": r["this_source"],
                "page_num": int(r["this_page"]),
                "filename": r["this_filename"],
                "image_path": r["this_image"],
                "ppt_created": r.get("authority_ppt_created", ""),
            }
            src = r["this_source"]
            pg = int(r["this_page"])
            if src not in _ppt_first_page or pg < _page_meta[_ppt_first_page[src]]["page_num"]:
                _ppt_first_page[src] = key
            _ppt_date[src] = r.get("authority_ppt_created", "")
    log.info("加载 %d 行权威页元数据", len(_page_meta))


_load_data()


# ── 工具:格式化 ──────────────────────────────────────────────
def _format_hit(key: str, with_ocr: bool = False) -> dict:
    meta = _page_meta.get(key, {})
    tag = _page_tags.get(key, {})
    out = {
        "key": key,
        "source_file": meta.get("source_file", ""),
        "page_num": meta.get("page_num", 0),
        "image_path": meta.get("image_path", ""),  # LLM 用 Read 读这张图
        "summary": tag.get("summary", ""),
        "topics": tag.get("topics", []),
        "chart_type": tag.get("chart_type", "其他"),
        "ppt_created": meta.get("ppt_created", ""),
    }
    if with_ocr:
        out["ocr_text"] = tag.get("ocr_text", "")
    return out


# ── 工具:list_ppts ───────────────────────────────────────────
@mcp.tool()
def list_ppts(keyword: str = "", limit: int = 50) -> str:
    """列出所有源 PPT + 各自首页的 summary(给 LLM 鸟瞰 corpus)。

    keyword: 可选,模糊匹配 source_file 名称(空 = 全部)
    limit: 最多返回多少个 PPT
    """
    if not _ppt_first_page:
        return json.dumps({"error": "数据未加载"}, ensure_ascii=False)

    items = []
    for src, key in _ppt_first_page.items():
        if keyword and keyword not in src:
            continue
        meta = _page_meta[key]
        tag = _page_tags.get(key, {})
        items.append({
            "source_file": src,
            "ppt_created": meta.get("ppt_created", ""),
            "first_page": meta.get("page_num", 1),
            "summary": tag.get("summary", "(无标签)"),
            "topics": tag.get("topics", []),
            "n_authority_pages": sum(1 for k, m in _page_meta.items() if m["source_file"] == src),
        })

    items.sort(key=lambda x: x.get("ppt_created", ""), reverse=True)

    if limit > 0:
        items = items[:limit]

    return json.dumps({
        "count": len(items),
        "total_ppts": len(_ppt_first_page),
        "ppts": items,
    }, ensure_ascii=False, indent=2)


# ── 工具:search_by_keyword ──────────────────────────────────
@mcp.tool()
def search_by_keyword(text: str, limit: int = 20) -> str:
    """在 VLM 提取的 ocr_text 上做关键词匹配。

    text: 关键词或短语(支持空格分多个词 = AND)
    limit: 最多返回多少结果

    返回: 含 summary + topics + image_path 的命中列表(LLM 可调 Read 读图)
    """
    if not text.strip():
        return json.dumps({"error": "text 不能为空"}, ensure_ascii=False)

    terms = [t.lower() for t in text.split() if t.strip()]
    hits = []
    for key, tag in _page_tags.items():
        ocr = (tag.get("ocr_text") or "").lower()
        summary = (tag.get("summary") or "").lower()
        all_text = ocr + " " + summary
        if all(t in all_text for t in terms):
            hit = _format_hit(key, with_ocr=False)
            hit["matched_text"] = ocr[:200]
            hits.append(hit)
            if len(hits) >= limit:
                break

    return json.dumps({
        "query": text,
        "count": len(hits),
        "results": hits,
    }, ensure_ascii=False, indent=2)


# ── 工具:search_by_topic ─────────────────────────────────────
@mcp.tool()
def search_by_topic(topic: str, limit: int = 20) -> str:
    """按 VLM 主题标签过滤。

    topic: 主题词(模糊匹配,例如 'GCP机构' 'SOP' '产品架构')
    """
    if not topic.strip():
        return json.dumps({"error": "topic 不能为空"}, ensure_ascii=False)

    t = topic.lower()
    hits = []
    for key, tag in _page_tags.items():
        topics = [str(x).lower() for x in tag.get("topics", [])]
        if any(t in tp for tp in topics):
            hits.append(_format_hit(key, with_ocr=False))
            if len(hits) >= limit:
                break

    return json.dumps({
        "topic": topic,
        "count": len(hits),
        "results": hits,
    }, ensure_ascii=False, indent=2)


# ── 工具:search_by_chart_type ───────────────────────────────
@mcp.tool()
def search_by_chart_type(chart_type: str, limit: int = 20) -> str:
    """按 VLM 识别的图表类型过滤。

    chart_type: 流程图|架构图|组织架构图|数据表|柱状图|折线图|饼图|纯文字|封面|封底|示意图|其他
    """
    valid = {"流程图", "架构图", "组织架构图", "数据表", "柱状图", "折线图", "饼图",
             "纯文字", "封面", "封底", "示意图", "其他"}
    if chart_type not in valid:
        return json.dumps({"error": f"chart_type 必须是: {sorted(valid)}"}, ensure_ascii=False)

    hits = []
    for key, tag in _page_tags.items():
        if tag.get("chart_type") == chart_type:
            hits.append(_format_hit(key, with_ocr=False))
            if len(hits) >= limit:
                break

    return json.dumps({
        "chart_type": chart_type,
        "count": len(hits),
        "results": hits,
    }, ensure_ascii=False, indent=2)


# ── 工具:search_combined ────────────────────────────────────
@mcp.tool()
def search_combined(
    keyword: str = "",
    topic: str = "",
    chart_type: str = "",
    limit: int = 20,
) -> str:
    """组合过滤: keyword(在 ocr_text) + topic + chart_type 都匹配。

    任一为空则不应用该过滤。
    """
    terms = [t.lower() for t in keyword.split() if t.strip()] if keyword else []
    t = topic.lower() if topic else ""
    hits = []
    for key, tag in _page_tags.items():
        if t:
            topics = [str(x).lower() for x in tag.get("topics", [])]
            if not any(t in tp for tp in topics):
                continue
        if chart_type and tag.get("chart_type") != chart_type:
            continue
        if terms:
            all_text = ((tag.get("ocr_text") or "") + " " + (tag.get("summary") or "")).lower()
            if not all(t_ in all_text for t_ in terms):
                continue
        hits.append(_format_hit(key, with_ocr=False))
        if len(hits) >= limit:
            break

    return json.dumps({
        "filters": {"keyword": keyword, "topic": topic, "chart_type": chart_type},
        "count": len(hits),
        "results": hits,
    }, ensure_ascii=False, indent=2)


# ── 工具:get_page_detail ────────────────────────────────────
@mcp.tool()
def get_page_detail(source_file: str, page_num: int) -> str:
    """取单页完整信息(含完整 ocr_text 和 image_path)。

    LLM 可以:
    1. 拿 image_path 用 Read 工具读图,亲眼看页面长什么样
    2. 拿 ocr_text 做精细关键词搜索
    """
    key = f"{source_file}|{page_num}"
    if key not in _page_meta:
        return json.dumps({"error": f"未找到 {key}"}, ensure_ascii=False)
    return json.dumps(_format_hit(key, with_ocr=True), ensure_ascii=False, indent=2)


# ── 工具:merge_presentation ─────────────────────────────────
# 单页 PDF 画布尺寸(像素)。16:9 比例(标准 PPT),用 1280×720 = 720p,清晰度足够。
PAGE_W_PX = 1280
PAGE_H_PX = 720


def _png_to_pdf_page(png_path: Path) -> fitz.Document:
    """把单张 PNG 转成 1 页 PDF。PNG 等比缩放,留白填充,黑边背景。"""
    img = Image.open(png_path).convert("RGB")
    w, h = img.size
    scale = min(PAGE_W_PX / w, PAGE_H_PX / h)
    new_w, new_h = int(w * scale), int(h * scale)
    img_resized = img.resize((new_w, new_h), Image.LANCZOS)

    canvas = Image.new("RGB", (PAGE_W_PX, PAGE_H_PX), (0, 0, 0))
    canvas.paste(img_resized, ((PAGE_W_PX - new_w) // 2, (PAGE_H_PX - new_h) // 2))

    buf = BytesIO()
    canvas.save(buf, format="PDF", resolution=150.0)
    buf.seek(0)
    return fitz.open(stream=buf.getvalue(), filetype="pdf")


@mcp.tool()
def merge_presentation(slide_keys: str, output_name: str) -> str:
    """把选中的 PPT 单页合并成一个新的 PDF。

    slide_keys: 逗号分隔的 key 列表(每个 key = "source_file|page_num",顺序即合并顺序)
    output_name: 输出文件名(不含路径,如 "我的汇报.pdf")

    实现:直接用 PNG 渲染图(无需 02_PDF中间件/ 源 PDF),每张 PNG 等比缩放到
    16:9 画布(1280×720),逐页拼成新 PDF。

    返回: 输出 PDF 路径 + 用了哪些源文件
    """
    keys = [s.strip() for s in slide_keys.split(",") if s.strip()]
    if not keys:
        return json.dumps({"error": "slide_keys 为空"}, ensure_ascii=False)

    tasks = []
    for key in keys:
        meta = _page_meta.get(key)
        if not meta:
            return json.dumps({"error": f"未找到 {key},可能不是权威页"}, ensure_ascii=False)
        png_path = Path(meta["image_path"])
        if not png_path.exists():
            return json.dumps({"error": f"找不到图片 {png_path}"}, ensure_ascii=False)
        tasks.append((key, meta["source_file"], meta["page_num"], png_path))

    out_dir = OUTPUT_DIR / "merged"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / output_name

    merged = fitz.open()
    sources_used = []
    for key, src, pg, png_path in tasks:
        try:
            single_pdf = _png_to_pdf_page(png_path)
            merged.insert_pdf(single_pdf)
            single_pdf.close()
        except Exception as e:
            merged.close()
            return json.dumps({"error": f"处理 {png_path} 失败: {e}"}, ensure_ascii=False)
        if str(png_path) not in sources_used:
            sources_used.append(str(png_path))

    merged.save(str(out_path))
    merged.close()

    return json.dumps({
        "output": str(out_path),
        "pages": len(tasks),
        "sources": sources_used,
    }, ensure_ascii=False, indent=2)


# ═══════════════ 入口 ═══════════════
if __name__ == "__main__":
    mcp.run(transport="stdio")
