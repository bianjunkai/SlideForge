"""路径配置 — 全部走 PDF_VECTOR_DATA 环境变量"""
import os
from pathlib import Path

DATA_DIR = Path(os.getenv("PDF_VECTOR_DATA", "/opt/pdf_vector/data"))
TAGS_JSON = DATA_DIR / "page_tags.json"
PAGES_CSV = DATA_DIR / "remaining_pages_v3_no_covers.csv"
IMAGES_DIR = DATA_DIR / "images"
MERGED_DIR = DATA_DIR / "merged"


def ensure_merged_dir() -> Path:
    MERGED_DIR.mkdir(parents=True, exist_ok=True)
    return MERGED_DIR
