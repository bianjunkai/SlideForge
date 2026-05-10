"""阶段 2：双流特征提取 — Chinese-CLIP 视觉向量 + EasyOCR 文本

从 output/images/*.png 读取图片，生成 CLIP 向量并存入 DB（vision_embedding 列），
同时用 EasyOCR 提取文本存入 ocr_text 列。

支持：
  - 增量运行（已处理的图片直接跳过）
  - CPU/GPU 自适应（auto-mps → cuda → cpu）
  - 批量推理 BATCH_SIZE
"""

import io
import json
import logging
import time
from pathlib import Path

import numpy as np
import psycopg2
import torch
import easyocr
from PIL import Image
from tqdm import tqdm
from transformers import AutoModel, AutoProcessor

from config import (
    IMAGE_DIR, OUTPUT_DIR, LOG_DIR, DB_CONFIG,
    CLIP_MODEL_NAME, EMBEDDING_DIM, BATCH_SIZE, OCR_MIN_TEXT_LENGTH,
    LOG_LEVEL,
)

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "02_extract_features.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

STATE_FILE = OUTPUT_DIR / "phase2_state.json"


# ---------- CLIP 加载 ----------
def load_clip_model():
    """加载 Chinese-CLIP 模型，自动选择设备。"""
    device = "cpu"
    if torch.backends.mps.is_available():
        device = "mps"
    elif torch.cuda.is_available():
        device = "cuda"

    logger.info("Using device: %s", device)

    processor = AutoProcessor.from_pretrained(
        CLIP_MODEL_NAME, trust_remote_code=True
    )
    model = AutoModel.from_pretrained(
        CLIP_MODEL_NAME, trust_remote_code=True
    ).to(device)
    model.eval()
    return model, processor, device


def encode_images_clip(model, processor, device, image_paths: list[str]) -> tuple[np.ndarray, list[str]]:
    """批量编码图片为 CLIP 向量（余弦归一化）。跳过损坏的图片，返回 (embeddings, valid_paths)。"""
    images = []
    valid_paths = []
    for p in image_paths:
        try:
            img = Image.open(p).convert("RGB")
            images.append(img)
            valid_paths.append(p)
        except Exception:
            logger.warning("Cannot load image %s — skipping", p)

    if not images:
        return np.empty((0, EMBEDDING_DIM)), []

    inputs = processor(
        images=images,
        return_tensors="pt",
        padding=True,
    ).to(device)

    with torch.no_grad():
        out = model.get_image_features(**inputs)

    emb_tensor = out.pooler_output.float()
    emb_np = emb_tensor.cpu().numpy()
    norms = np.linalg.norm(emb_np, axis=1, keepdims=True)
    embeddings = emb_np / norms
    return embeddings, valid_paths


# ---------- OCR ----------
_reader = None


def get_ocr_reader():
    global _reader
    if _reader is None:
        # Chinese + English，轻量模式
        _reader = easyocr.Reader(["ch_sim", "en"], gpu=False, verbose=False)
    return _reader


def extract_text_ocr(image_path: str) -> str:
    """EasyOCR 提取页面文本，返回拼接字符串。"""
    import os
    if not os.path.exists(image_path):
        logger.warning("Image file missing for OCR: %s", image_path)
        return ""
    try:
        results = get_ocr_reader().readtext(image_path, detail=0)
        text = " ".join(r for r in results if r.strip())
        return text if len(text) >= OCR_MIN_TEXT_LENGTH else ""
    except Exception:
        logger.warning("OCR failed for %s — skipping", image_path)
        return ""


# ---------- DB 操作 ----------
def get_connection():
    return psycopg2.connect(**DB_CONFIG)


def fetch_pending_images(batch_size: int = BATCH_SIZE) -> list[dict]:
    """查询尚未提取 CLIP 向量的记录（排除已知损坏的图片路径）。"""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, image_path
        FROM ppt_pages
        WHERE vision_embedding IS NULL
          AND image_path NOT IN ('BAD_PATH_PLACEHOLDER', 'BAD_PATH_SKIP')
          AND is_duplicate_of IS NULL
        LIMIT %s
        """,
        (batch_size,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return [{"id": r[0], "image_path": r[1]} for r in rows]


def update_records(ids: list[str], embeddings: np.ndarray, ocr_texts: list[str]):
    """批量更新 vision_embedding 和 ocr_text。"""
    import warnings
    warnings.filterwarnings("ignore")

    conn = get_connection()
    cur = conn.cursor()

    for uid, emb, ocr in zip(ids, embeddings, ocr_texts):
        # 确保是 1-D，平铺成 Python list
        flat = emb.flatten().tolist()
        assert len(flat) == EMBEDDING_DIM, f"embedding dim mismatch: {len(flat)} vs {EMBEDDING_DIM}"
        cur.execute(
            """
            UPDATE ppt_pages
            SET vision_embedding = %s::vector, ocr_text = %s
            WHERE id = %s
            """,
            (flat, ocr, str(uid)),
        )
    conn.commit()
    cur.close()
    conn.close()


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"processed": 0, "done": False}


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    start = time.perf_counter()

    logger.info("Loading Chinese-CLIP model...")
    model, processor, device = load_clip_model()
    logger.info("CLIP model loaded")

    state = load_state()
    total_processed = state["processed"]

    if state.get("done"):
        logger.info("Phase 2 already done.")
        print("Phase 2 already complete.")
        return

    batch_size = BATCH_SIZE
    checkpoint_interval = 200  # 每 200 条保存进度

    while True:
        pending = fetch_pending_images(batch_size)
        if not pending:
            break

        image_paths = [p["image_path"] for p in pending]

        logger.info("Extracting CLIP vectors for %d images...", len(image_paths))
        embeddings, valid_paths = encode_images_clip(model, processor, device, image_paths)

        # OCR 只在有效的图片路径上跑
        logger.info("Running OCR on %d images...", len(valid_paths))
        ocr_texts = [extract_text_ocr(p) for p in tqdm(valid_paths, desc="OCR")]

        # 找出有效的 pending 条目（只有图片能读取的才更新）
        valid_pending = [p for p in pending if p["image_path"] in set(valid_paths)]
        invalid_pending = [p for p in pending if p["image_path"] not in set(valid_paths)]
        if invalid_pending:
            # 标记缺失/损坏的图片，避免下次重复抓取
            mark_conn = get_connection()
            mark_cur = mark_conn.cursor()
            for p in invalid_pending:
                logger.warning("Marking missing image as BAD_PATH_SKIP: %s", p["id"])
                mark_cur.execute(
                    "UPDATE ppt_pages SET image_path = 'BAD_PATH_SKIP' WHERE id = %s",
                    (p["id"],),
                )
            mark_conn.commit()
            mark_cur.close()
            mark_conn.close()
            logger.info("Marked %d unreadable images as BAD_PATH_SKIP", len(invalid_pending))

        update_records([p["id"] for p in valid_pending], embeddings, ocr_texts)

        total_processed += len(valid_pending)
        logger.info("Processed %d / ~2918", total_processed)

        # 检查点保存
        if total_processed % checkpoint_interval < batch_size:
            save_state({"processed": total_processed, "done": False})
            logger.info("Checkpoint saved at %d", total_processed)

    save_state({"processed": total_processed, "done": True})
    elapsed = time.perf_counter() - start

    print(f"\n{'='*60}")
    print(f"  Phase 2 Complete ({elapsed:.1f}s)")
    print(f"  Total processed: {total_processed}")
    print(f"  Avg per image: {elapsed / max(total_processed, 1):.2f}s")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
