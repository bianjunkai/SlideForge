"""阶段 2b：重新生成正确的 CLIP 投影向量（pooler_output，512 维）

之前存储的是 last_hidden_state[:,0]（768 维），不是跨模态投影向量。
本次用 pooler_output（512 维）重新覆盖 vision_embedding 列。
"""

import json
import logging
import time

import numpy as np
import psycopg2
import torch
from PIL import Image
from tqdm import tqdm
from transformers import AutoModel, AutoProcessor

from config import (
    IMAGE_DIR, OUTPUT_DIR, LOG_DIR, DB_CONFIG, CLIP_MODEL_NAME, BATCH_SIZE, LOG_LEVEL,
)

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "02b_reencode.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

STATE_FILE = OUTPUT_DIR / "phase2b_state.json"


def load_clip():
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    processor = AutoProcessor.from_pretrained(CLIP_MODEL_NAME, trust_remote_code=True)
    model = AutoModel.from_pretrained(CLIP_MODEL_NAME, trust_remote_code=True).to(device)
    model.eval()
    logger.info("CLIP loaded on %s", device)
    return model, processor, device


def encode_batch(model, processor, device, image_paths: list[str]) -> tuple[np.ndarray, list[str]]:
    images, valid_paths = [], []
    for p in image_paths:
        try:
            img = Image.open(p).convert("RGB")
            images.append(img)
            valid_paths.append(p)
        except Exception:
            pass

    if not images:
        return np.empty((0, 512)), []

    inputs = processor(images=images, return_tensors="pt", padding=True).to(device)
    with torch.no_grad():
        out = model.get_image_features(**inputs)
    # pooler_output = 512 维跨模态投影向量（已归一化）
    emb = out.pooler_output.float().cpu().numpy()
    norms = np.linalg.norm(emb, axis=1, keepdims=True)
    emb_normalized = emb / norms
    return emb_normalized, valid_paths


def get_connection():
    return psycopg2.connect(**DB_CONFIG)


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"updated": 0, "done": False}


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    start = time.perf_counter()
    model, processor, device = load_clip()
    state = load_state()

    if state.get("done"):
        logger.info("Phase 2b already done.")
        print("Already done.")
        return

    conn = get_connection()
    cur = conn.cursor()

    # 找出所有需要更新的记录（image_path 是有效文件）
    cur.execute("""
        SELECT id, image_path
        FROM ppt_pages
        WHERE image_path IS NOT NULL AND image_path != 'BAD_PATH_SKIP'
        ORDER BY id
    """)
    rows = cur.fetchall()
    records = [{"id": str(r[0]), "image_path": r[1]} for r in rows]
    logger.info("Total records to re-encode: %d", len(records))

    batch_size = 32
    updated = state.get("updated", 0)

    for i in tqdm(range(0, len(records), batch_size), desc="Re-encoding"):
        batch = records[i : i + batch_size]
        image_paths = [r["image_path"] for r in batch]
        emb_batch, valid_paths = encode_batch(model, processor, device, image_paths)

        valid_ids = []
        valid_embs = []
        for r, vp in zip(batch, valid_paths):
            valid_ids.append(r["id"])
            valid_embs.append(emb_batch[len(valid_ids) - 1].tolist())

        for uid, emb in zip(valid_ids, valid_embs):
            cur.execute(
                "UPDATE ppt_pages SET vision_embedding = %s::vector WHERE id = %s",
                (emb, uid),
            )
        conn.commit()

        updated += len(valid_ids)
        if updated % 500 == 0:
            save_state({"updated": updated, "done": False})
            logger.info("Checkpoint: %d / %d", updated, len(records))

    save_state({"updated": updated, "done": True})
    conn.commit()
    cur.close()
    conn.close()

    elapsed = time.perf_counter() - start
    print(f"\n{'='*60}")
    print(f"  Phase 2b Complete ({elapsed:.1f}s)")
    print(f"  Re-encoded {updated} vectors (512-dim pooler_output)")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
