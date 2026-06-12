# -*- coding: utf-8 -*-
"""阶段 1b：全量渲染 505 份 PDF → 单页图像 + MD5 + pHash

输入：02_PDF中间件/*.pdf（505 份多页原始 PDF）
输出：
  - output/images/{md5}.png（每页一张，MD5 去重避免重复存储）
  - output/pages_index.csv（全量索引）
  - output/phase1b_state.json（增量 checkpoint，中断可恢复）

跳过 CLIP、OCR 等重型步骤。只做渲染 + 哈希。
"""

import csv
import hashlib
import io
import json
import logging
import time
from pathlib import Path

import fitz
import imagehash
from PIL import Image
from tqdm import tqdm

from config import OUTPUT_DIR, LOG_DIR, LOG_LEVEL

# 渲染参数
RENDER_DPI = 150
MAX_DIM = 1024  # 长边最大像素
CHECKPOINT_EVERY = 200  # 每处理一整个 PDF 保存一次

PDF_DIR = OUTPUT_DIR.parent / "02_PDF中间件"
IMAGE_DIR = OUTPUT_DIR / "images"
STATE_FILE = OUTPUT_DIR / "phase1b_state.json"
INDEX_CSV = OUTPUT_DIR / "pages_index.csv"

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "01b_render_all.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


def render_page_to_image(doc: fitz.Document, page_num: int) -> Image.Image | None:
    """渲染单页为 PIL Image。"""
    try:
        page = doc[page_num]
        zoom = RENDER_DPI / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        w, h = img.size
        if max(w, h) > MAX_DIM:
            ratio = MAX_DIM / max(w, h)
            img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
        return img
    except Exception:
        return None


def compute_hashes(img: Image.Image) -> tuple[str, str]:
    """MD5 + pHash。"""
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    md5 = hashlib.md5(buf.getvalue()).hexdigest()
    phash = str(imagehash.phash(img))
    return md5, phash


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, KeyError):
            logger.warning("State file corrupted, starting fresh")
    return {"processed_pdfs": [], "total_pages": 0}


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def append_csv(rows: list[dict]):
    """增量追加 CSV。"""
    exists = INDEX_CSV.exists() and INDEX_CSV.stat().st_size > 0
    with open(INDEX_CSV, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[
            "filename", "source_file", "page_num", "md5", "phash",
            "image_path", "image_width", "image_height", "file_size_kb",
        ])
        if not exists:
            w.writeheader()
        w.writerows(rows)


def main():
    t0 = time.perf_counter()
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    pdf_files = sorted(PDF_DIR.glob("*.pdf"))
    logger.info("发现 %d 份 PDF", len(pdf_files))

    state = load_state()
    processed = set(state["processed_pdfs"])
    todo = [p for p in pdf_files if p.name not in processed]
    logger.info("已处理: %d, 待处理: %d", len(processed), len(todo))

    if not todo:
        logger.info("所有 PDF 均已处理")
        print(f"\n已完成 — {len(processed)} 份 PDF 共 {state['total_pages']} 页")
        return

    total_pages = state["total_pages"]
    images_saved = 0

    for pdf_path in tqdm(todo, desc="Rendering PDFs"):
        source_stem = pdf_path.stem
        batch_rows = []

        try:
            doc = fitz.open(str(pdf_path))
        except Exception:
            logger.warning("无法打开 %s — 跳过", pdf_path.name)
            processed.add(pdf_path.name)
            continue

        for pg in range(len(doc)):
            img = render_page_to_image(doc, pg)
            if img is None:
                logger.warning("%s P%d 渲染失败 — 跳过", source_stem, pg + 1)
                continue

            md5, phash = compute_hashes(img)
            img_path = IMAGE_DIR / f"{md5}.png"

            if not img_path.exists():
                img.save(img_path, format="PNG", optimize=True)
                images_saved += 1

            batch_rows.append({
                "filename": f"{source_stem}_P{pg + 1:02d}.pdf",
                "source_file": source_stem,
                "page_num": pg + 1,
                "md5": md5,
                "phash": phash,
                "image_path": str(img_path),
                "image_width": img.width,
                "image_height": img.height,
                "file_size_kb": round(pdf_path.stat().st_size / 1024, 1),
            })
            total_pages += 1

        doc.close()
        processed.add(pdf_path.name)

        # 每 PDF 处理完追加 CSV + 保存状态
        if batch_rows:
            append_csv(batch_rows)
            state["processed_pdfs"] = sorted(processed)
            state["total_pages"] = total_pages
            save_state(state)

    state["processed_pdfs"] = sorted(processed)
    state["total_pages"] = total_pages
    state["done"] = True
    save_state(state)

    elapsed = time.perf_counter() - start
    print(f"\n{'='*60}")
    print(f"  Phase 1b Complete ({elapsed:.1f}s)")
    print(f"  PDF 文件:       {len(processed)}")
    print(f"  渲染总页数:     {total_pages}")
    print(f"  新增图片:       {images_saved}")
    print(f"  索引:           {INDEX_CSV}")
    print(f"  状态:           {STATE_FILE}")
    print(f"{'='*60}")


if __name__ == "__main__":
    start = time.perf_counter()
    main()
