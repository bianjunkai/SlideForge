"""数据加载 — 进程内单例"""
import csv
import json
import logging
from dataclasses import dataclass
from typing import Optional

from . import config

log = logging.getLogger("pdf-vector-skill")

_page_tags: dict = {}
_page_meta: dict = {}
_ppt_first_page: dict = {}
_loaded = False


@dataclass
class PageHit:
    key: str
    source_file: str
    page_num: int
    image_path: str
    summary: str
    topics: list
    chart_type: str
    ppt_created: str
    ocr_text: str = ""
    matched_text: str = ""
    search_score: float = 0.0
    score_breakdown: dict = None


def load() -> None:
    global _page_tags, _page_meta, _ppt_first_page, _loaded
    if _loaded:
        return
    if not config.TAGS_JSON.exists():
        raise FileNotFoundError(
            f"找不到 {config.TAGS_JSON}。请先跑 PDF_Vector 的 09g_extract_page_tags.py 生成。"
        )
    if not config.PAGES_CSV.exists():
        raise FileNotFoundError(f"找不到 {config.PAGES_CSV}。")

    _page_tags = json.loads(config.TAGS_JSON.read_text(encoding="utf-8"))
    log.info("加载 %d 条 VLM 标签", len(_page_tags))

    _page_meta.clear()
    _ppt_first_page.clear()
    with config.PAGES_CSV.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("is_authority") != "True":
                continue
            key = f"{r['this_source']}|{r['this_page']}"
            _page_meta[key] = {
                "source_file": r["this_source"],
                "page_num": int(r["this_page"]),
                "image_path": r["this_image"],
                "ppt_created": r.get("authority_ppt_created", ""),
            }
            src = r["this_source"]
            pg = int(r["this_page"])
            if src not in _ppt_first_page or pg < _page_meta[_ppt_first_page[src]]["page_num"]:
                _ppt_first_page[src] = key
    log.info("加载 %d 行权威页元数据", len(_page_meta))
    _loaded = True


def _format_hit(key: str, with_ocr: bool = False) -> PageHit:
    meta = _page_meta.get(key, {})
    tag = _page_tags.get(key, {})
    return PageHit(
        key=key,
        source_file=meta.get("source_file", ""),
        page_num=meta.get("page_num", 0),
        image_path=meta.get("image_path", ""),
        summary=tag.get("summary", ""),
        topics=list(tag.get("topics", [])),
        chart_type=tag.get("chart_type", "其他"),
        ppt_created=meta.get("ppt_created", ""),
        ocr_text=tag.get("ocr_text", "") if with_ocr else "",
    )


def list_ppts(keyword: str = "", limit: int = 50) -> list:
    load()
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
            "n_authority_pages": sum(1 for m in _page_meta.values() if m["source_file"] == src),
        })
    items.sort(key=lambda x: x.get("ppt_created", ""), reverse=True)
    if limit > 0:
        items = items[:limit]
    return items


def get_page_detail(source_file: str, page_num: int) -> Optional[PageHit]:
    load()
    key = f"{source_file}|{page_num}"
    if key not in _page_meta:
        return None
    return _format_hit(key, with_ocr=True)
