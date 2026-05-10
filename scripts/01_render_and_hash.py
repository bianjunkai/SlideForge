"""阶段 1：PDF 渲染 + MD5 物理去重 + pHash 感知去重（增量可恢复版）

特性：
  - 支持中断后从上次进度继续（state 文件）
  - pHash 比对改为每次新增页面只与已确认"唯一"的页面比较（O(n*m)）
  - 输出 pages_index.csv 和 duplicates_report.csv
"""

import hashlib
import io
import json
import logging
import re
import time
from pathlib import Path

import imagehash
import fitz
from PIL import Image
from tqdm import tqdm

from config import (
    SLICED_PDF_DIR, IMAGE_DIR, OUTPUT_DIR, LOG_DIR,
    RENDER_DPI, MAX_IMAGE_DIM, PHASH_HAMMING_THRESHOLD,
    LOG_LEVEL,
)

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "01_render.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

FILENAME_RE = re.compile(r"^(.+)_P(\d+)\.pdf$", re.IGNORECASE)
STATE_FILE = OUTPUT_DIR / "phase1_state.json"


def parse_filename(filename: str) -> tuple[str, int] | None:
    m = FILENAME_RE.match(filename)
    if not m:
        return None
    return m.group(1), int(m.group(2))


def render_pdf_page(pdf_path: Path) -> Image.Image | None:
    try:
        doc = fitz.open(str(pdf_path))
        page = doc[0]
        zoom = RENDER_DPI / 72.0
        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat)
        doc.close()

        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        w, h = img.size
        if max(w, h) > MAX_IMAGE_DIM:
            ratio = MAX_IMAGE_DIM / max(w, h)
            img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
        return img
    except Exception:
        logger.exception("Failed to render %s", pdf_path.name)
        return None


def compute_hashes(img: Image.Image) -> tuple[str, str]:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    md5 = hashlib.md5(buf.getvalue()).hexdigest()
    phash = str(imagehash.phash(img))
    return md5, phash


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"records": [], "processed_files": [], "done": False}


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    start = time.perf_counter()

    pdf_files = sorted(SLICED_PDF_DIR.glob("*.pdf"))
    logger.info("Found %d PDF files", len(pdf_files))

    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    state = load_state()
    records = state["records"]
    processed = set(state["processed_files"])

    # 过滤还未处理的文件
    todo = [p for p in pdf_files if p.name not in processed]
    logger.info("Already processed: %d, remaining: %d", len(processed), len(todo))

    if not todo:
        logger.info("Nothing to do — all files already processed")
        done = True
    else:
        for pdf_path in tqdm(todo, desc="Rendering PDFs"):
            parsed = parse_filename(pdf_path.name)
            if not parsed:
                logger.warning("Cannot parse filename: %s", pdf_path.name)
                continue

            source_file, page_num = parsed
            img = render_pdf_page(pdf_path)
            if img is None:
                continue

            md5, phash = compute_hashes(img)

            img_path = IMAGE_DIR / f"{md5}.png"
            if not img_path.exists():
                img.save(img_path, format="PNG", optimize=True)

            records.append({
                "filename": pdf_path.name,
                "source_file": source_file,
                "page_num": page_num,
                "md5": md5,
                "phash": phash,
                "image_path": str(img_path),
                "image_width": img.width,
                "image_height": img.height,
                "file_size_kb": round(pdf_path.stat().st_size / 1024, 1),
            })
            processed.add(pdf_path.name)

            # 每 100 页保存一次进度（增量）
            if len(records) % 100 == 0:
                save_state({"records": records, "processed_files": sorted(processed), "done": False})
                logger.info("Checkpoint saved: %d records", len(records))

        done = True

    state["done"] = done
    state["records"] = records
    state["processed_files"] = sorted(processed)
    save_state(state)
    logger.info("Final state saved: %d records", len(records))

    # ========== 去重分析 ==========
    # MD5 去重
    md5_map: dict[str, list[int]] = {}
    for i, rec in enumerate(records):
        md5_map.setdefault(rec["md5"], []).append(i)

    md5_dup_groups = {md5: indices for md5, indices in md5_map.items() if len(indices) > 1}
    logger.info("MD5 duplicate groups: %d", len(md5_dup_groups))

    # pHash 去重：只比较 MD5 唯一（即每组只取第一张）的页面
    unique_indices = []
    for md5, indices in md5_map.items():
        unique_indices.append(indices[0])
    unique_records = [records[i] for i in unique_indices]

    logger.info("Scanning pHash similarity among %d unique images...", len(unique_records))

    phash_dups = []
    # 构建现有 pHash 查找索引（增量方式：已有 pHash → index）
    existing_phashes: dict[str, int] = {}

    for i, rec in enumerate(tqdm(unique_records, desc="pHash scan")):
        rec_phash = imagehash.hex_to_hash(rec["phash"])
        for stored_phash_str, stored_idx in existing_phashes.items():
            dist = rec_phash - imagehash.hex_to_hash(stored_phash_str)
            if dist <= PHASH_HAMMING_THRESHOLD:
                phash_dups.append({
                    "page_a": records[stored_idx]["filename"],
                    "page_b": rec["filename"],
                    "md5_a": records[stored_idx]["md5"],
                    "md5_b": rec["md5"],
                    "phash_dist": int(dist),
                    "type": "phash",
                })
        existing_phashes[rec["phash"]] = unique_indices[i]

    # 合并 MD5 重复
    md5_dups = []
    for md5, indices in md5_dup_groups.items():
        for dup_idx in indices[1:]:
            md5_dups.append({
                "page_a": records[indices[0]]["filename"],
                "page_b": records[dup_idx]["filename"],
                "md5_a": md5,
                "md5_b": md5,
                "phash_dist": 0,
                "type": "md5",
            })

    all_duplicates = md5_dups + phash_dups

    # 写入 CSV
    import csv

    index_path = OUTPUT_DIR / "pages_index.csv"
    with open(index_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)
    logger.info("Page index saved: %s", index_path)

    dup_path = OUTPUT_DIR / "duplicates_report.csv"
    fieldnames = ["page_a", "page_b", "md5_a", "md5_b", "phash_dist", "type"]
    with open(dup_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_duplicates if all_duplicates else [])

    elapsed = time.perf_counter() - start
    total_pdf = len(pdf_files)
    total_rendered = len(records)

    print(f"\n{'='*60}")
    print(f"  Phase 1 Complete ({elapsed:.1f}s)")
    print(f"  Total PDFs:           {total_pdf}")
    print(f"  Successfully rendered: {total_rendered}")
    print(f"  MD5 duplicate pages:  {len(md5_dups)}")
    print(f"  pHash duplicate pages: {len(phash_dups)}")
    print(f"  Unique pages:         {total_rendered - len(md5_dups) - len(phash_dups)}")
    print(f"  Index: {index_path}")
    print(f"  Duplicates report: {dup_path}")
    print(f"  State: {STATE_FILE}  (删除可重新运行)")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
