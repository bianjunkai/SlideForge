"""阶段 6：导出 Obsidian Vault —— 每页一个 .md + 元数据 + 双链 + 标签

用法：
  uv run python scripts/06_export_obsidian.py
  # 默认输出到 ../PPT_Obsidian_Vault/
  # 可通过 OBSIDIAN_VAULT_DIR 环境变量指定路径
"""

import json
import logging
import os
import shutil
import time
from pathlib import Path

import numpy as np
import psycopg2
from tqdm import tqdm

from config import DB_CONFIG, OUTPUT_DIR, LOG_DIR

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "06_export.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

VAULT_DIR = Path(os.getenv("OBSIDIAN_VAULT_DIR", str(Path(__file__).resolve().parent.parent.parent / "PPT_Obsidian_Vault")))
PAGES_DIR = VAULT_DIR / "pages"
IMAGES_DIR = VAULT_DIR / "images"
TOP_LINKS = 5  # 每页关联多少个相似页面


def get_connection():
    return psycopg2.connect(**DB_CONFIG)


def slugify(text: str, max_len: int = 60) -> str:
    """从 source_file + page_num 生成安全的文件名。"""
    raw = f"{text}_p{max_len}"
    # 保留中文、字母、数字，其他替换为下划线
    chars = []
    for c in raw:
        if c.isalnum() or c in "_-":
            chars.append(c)
        elif c == " ":
            chars.append("_")
        elif ord(c) > 127:
            chars.append(c)
    result = "".join(chars).strip("_")[:max_len]
    return result if result else "untitled"


def export_all():
    start = time.perf_counter()

    VAULT_DIR.mkdir(parents=True, exist_ok=True)
    PAGES_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    conn = get_connection()
    cur = conn.cursor()

    # 获取所有唯一页面
    cur.execute("""
        SELECT id, source_file, page_num, ocr_text, ai_tags, image_path, vision_embedding
        FROM ppt_pages
        WHERE is_duplicate_of IS NULL
        ORDER BY source_file, page_num
    """)
    records = []
    import ast
    for r in cur.fetchall():
        emb_raw = r[6]
        if isinstance(emb_raw, str):
            emb = np.array(ast.literal_eval(emb_raw), dtype=np.float32)
        elif hasattr(emb_raw, "__iter__"):
            emb = np.array(emb_raw, dtype=np.float32)
        else:
            continue
        if emb.shape != (512,):
            logger.warning("Skipping record %s: bad embedding shape %s", r[0], emb.shape)
            continue
        records.append({
            "id": str(r[0]),
            "source_file": r[1],
            "page_num": r[2],
            "ocr_text": r[3] or "",
            "ai_tags": r[4] or {},
            "image_path": r[5],
            "embedding": emb,
        })
    logger.info("Loaded %d unique pages", len(records))

    # 复制所有图片到 vault images 目录
    logger.info("Copying images to vault...")
    image_name_map = {}
    for rec in tqdm(records, desc="Copy images"):
        src = Path(rec["image_path"])
        if src.exists():
            ext = src.suffix or ".png"
            safe_name = slugify(rec["source_file"], 50) + f"_p{rec['page_num']:03d}" + ext
            dest = IMAGES_DIR / safe_name
            if not dest.exists():
                shutil.copy2(src, dest)
            image_name_map[rec["id"]] = safe_name
        else:
            image_name_map[rec["id"]] = None

    # 计算每个页面的 top-5 相似页面（向量搜索）
    logger.info("Computing similarity links (this may take a few minutes)...")
    embeddings = np.array([r["embedding"] for r in records])

    similar_map = {}
    batch_size = 100
    for i in tqdm(range(0, len(embeddings), batch_size), desc="Similarity"):
        batch = embeddings[i : i + batch_size]
        # 计算 batch × all 的余弦相似度矩阵
        sim_matrix = np.dot(batch, embeddings.T)
        # 对角线置为 -1（排除自身）
        for j in range(len(batch)):
            sim_matrix[j, i + j] = -1

        top_indices = np.argsort(-sim_matrix, axis=1)[:, :TOP_LINKS]
        for j, idx in enumerate(range(i, min(i + batch_size, len(embeddings)))):
            similar = []
            for k in range(TOP_LINKS):
                nidx = top_indices[j, k]
                if sim_matrix[j, nidx] > 0.3:  # 相似度阈值
                    similar.append({
                        "id": records[nidx]["id"],
                        "source_file": records[nidx]["source_file"],
                        "page_num": records[nidx]["page_num"],
                        "similarity": float(sim_matrix[j, nidx]),
                    })
            similar_map[records[idx]["id"]] = similar

    # 生成 Markdown 文件
    logger.info("Generating Markdown files...")
    tag_index = {}
    generated = 0

    for rec in tqdm(records, desc="Generate .md"):
        slug = slugify(rec["source_file"], 50) + f"_p{rec['page_num']:03d}"
        md_path = PAGES_DIR / f"{slug}.md"

        tags = rec["ai_tags"].get("topics", []) + rec["ai_tags"].get("chart_types", [])
        for tag in tags:
            tag_index.setdefault(tag, []).append({"slug": slug, "source_file": rec["source_file"], "page_num": rec["page_num"]})

        img_ref = ""
        if image_name_map[rec["id"]]:
            img_ref = f"![[../images/{image_name_map[rec['id']]}|500]]"

        ocr_snippet = rec["ocr_text"][:500] + ("..." if len(rec["ocr_text"]) > 500 else "")

        similar_links = ""
        similar = similar_map.get(rec["id"], [])
        if similar:
            similar_links = "\n## 相似页面\n\n"
            for s in similar:
                s_slug = slugify(s["source_file"], 50) + f"_p{s['page_num']:03d}"
                similar_links += f"- [[{s_slug}|{s['source_file'][:30]} p{s['page_num']}]] (相似度: {s['similarity']:.2f})\n"

        backlinks = ""
        if tags:
            backlinks = "\n## 标签\n\n"
            for tag in tags:
                backlinks += f"- #{tag}\n"

        content = f"""---
source_file: "{rec['source_file']}"
page_num: {rec['page_num']}
tags: {json.dumps(tags, ensure_ascii=False)}
id: "{rec['id'][:8]}"
---

# {rec['source_file']} (第 {rec['page_num']} 页)

{img_ref}

## OCR 文本

{ocr_snippet}
{similar_links}
{backlinks}
"""
        md_path.write_text(content, encoding="utf-8")
        generated += 1

    # 生成标签索引页面
    TAGS_DIR = VAULT_DIR / "tags"
    TAGS_DIR.mkdir(parents=True, exist_ok=True)
    for tag, pages in tag_index.items():
        tag_content = f"""---
tag_name: "{tag}"
page_count: {len(pages)}
---

# {tag}

共 {len(pages)} 个页面带有此标签。

```dataview
TABLE source_file, page_num
FROM #tags OR "pages"
WHERE contains(tags, "{tag}")
SORT source_file ASC
```

## 页面列表

"""
        for p in pages:
            tag_content += f"- [[../pages/{p['slug']}|{p['source_file'][:40]} p{p['page_num']}]]\n"

        tag_path = TAGS_DIR / f"{tag.replace('/', '_')}.md"
        tag_path.write_text(tag_content, encoding="utf-8")

    logger.info("Tag index pages: %d", len(tag_index))
    logger.info("Generated %d page notes", generated)

    cur.close()
    conn.close()

    elapsed = time.perf_counter() - start
    print(f"\n{'='*60}")
    print(f"  Export Complete ({elapsed:.1f}s)")
    print(f"  Vault: {VAULT_DIR}")
    print(f"  Pages: {generated}  |  Tags: {len(tag_index)}")
    print(f"  Open with Obsidian: File → Open Vault → {VAULT_DIR}")
    print(f"{'='*60}")


if __name__ == "__main__":
    export_all()
