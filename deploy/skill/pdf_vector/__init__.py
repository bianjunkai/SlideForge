"""pdf_vector skill — Claude skill 库

独立模块,不依赖 PDF_Vector 仓库主代码 (scripts/)。
直接读 PDF_VECTOR_DATA 目录下的 page_tags.json + remaining_pages_v3_no_covers.csv + images/。
"""
from .corpus import load, PageHit, list_ppts, get_page_detail
from .search import (
    search_by_keyword,
    search_by_topic,
    search_by_chart_type,
    search_combined,
)
from .merge import merge_presentation

__all__ = [
    "load",
    "PageHit",
    "list_ppts",
    "get_page_detail",
    "search_by_keyword",
    "search_by_topic",
    "search_by_chart_type",
    "search_combined",
    "merge_presentation",
]
