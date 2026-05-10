"""阶段 3：入库 — 建表、创建向量索引、批量导入数据

前置依赖：01_render_and_hash.py（已生成 output/pages_index.csv）
"""

import csv
import logging
import time
from pathlib import Path

import psycopg2
from psycopg2.extras import execute_values
from tqdm import tqdm

from config import (
    OUTPUT_DIR, LOG_DIR, DB_CONFIG, EMBEDDING_DIM,
    LOG_LEVEL,
)

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "03_import.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS ppt_pages (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    source_file     VARCHAR(500)    NOT NULL,
    page_num        INTEGER         NOT NULL,
    image_path      VARCHAR(1000)   NOT NULL,
    vision_embedding vector({dim}),
    ocr_text        TEXT,
    md5_hash        VARCHAR(32)     NOT NULL,
    phash           VARCHAR(16)     NOT NULL,
    ai_tags         JSONB,
    is_duplicate_of UUID,
    created_at      TIMESTAMP       DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_vision_embedding
    ON ppt_pages USING ivfflat (vision_embedding vector_cosine_ops)
    WITH (lists = 100);

CREATE INDEX IF NOT EXISTS idx_source_file
    ON ppt_pages (source_file);

CREATE INDEX IF NOT EXISTS idx_md5
    ON ppt_pages (md5_hash);
""".format(dim=EMBEDDING_DIM)

INSERT_SQL = """
INSERT INTO ppt_pages
    (source_file, page_num, image_path, vision_embedding, ocr_text, md5_hash, phash)
VALUES %s
ON CONFLICT (id) DO NOTHING
"""


def get_connection(autocommit=False):
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = autocommit
    return conn


def init_db():
    """建表"""
    conn = get_connection(autocommit=True)
    cur = conn.cursor()
    cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
    cur.execute(CREATE_TABLE_SQL)
    cur.close()
    conn.close()
    logger.info("DB schema initialised")


def load_index() -> list[dict]:
    """读取 pages_index.csv"""
    path = OUTPUT_DIR / "pages_index.csv"
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def import_rows(rows: list[dict], batch_size: int = 100):
    """批量插入（vision_embedding 暂填 NULL，阶段 2 再更新）"""
    conn = get_connection()
    cur = conn.cursor()

    values = []
    for r in rows:
        values.append((
            r["source_file"],
            int(r["page_num"]),
            r["image_path"],
            None,          # vision_embedding — 阶段 2 更新
            "",            # ocr_text — 阶段 2 更新
            r["md5"],
            r["phash"],
        ))

    for i in tqdm(range(0, len(values), batch_size), desc="Inserting rows"):
        batch = values[i : i + batch_size]
        execute_values(cur, INSERT_SQL, [tuple(v) for v in batch])
        conn.commit()

    cur.close()
    conn.close()
    logger.info("Imported %d rows", len(values))


def count_records() -> int:
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM ppt_pages")
    n = cur.fetchone()[0]
    cur.close()
    conn.close()
    return n


def main():
    start = time.perf_counter()

    init_db()

    n_existing = count_records()
    if n_existing > 0:
        logger.info("DB already has %d records — skipping import", n_existing)
        print(f"Already have {n_existing} records in DB, nothing to import.")
        return

    rows = load_index()
    logger.info("Loaded %d records from CSV", len(rows))

    import_rows(rows)

    n_total = count_records()
    elapsed = time.perf_counter() - start

    print(f"\n{'='*60}")
    print(f"  Phase 3 Complete ({elapsed:.1f}s)")
    print(f"  Total rows in DB: {n_total}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
