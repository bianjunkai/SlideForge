# -*- coding: utf-8 -*-
"""阶段 9b v3：最小去重 — MD5 + pHash 双信号 + PPT 真实创建日期权威选择。

输入：
  - output/pages_index.csv（全量渲染索引）
  - output/ppt_dates.json（.pptx 元数据真实创建日期）

算法：
  1. MD5 完全相同 → 强制合并为同一簇
  2. pHash 汉明距离 < THRESHOLD → 近似合并
  3. 并查集 Union-Find 聚类
  4. 每簇选权威页：PPT 创建日期最新的赢；同日期 → 图像大赢；同质 → 页号小赢

输出：
  - output/phase9b_v3_dedup.csv
  - output/phase9b_v3_state.json

无 DB 依赖，无 CLIP/OCR 依赖。
"""

import csv
import json
import logging
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import imagehash
from tqdm import tqdm

from config import OUTPUT_DIR, LOG_DIR, LOG_LEVEL

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "09b_v3_dedup.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

# ── 阈值 ──
PHASH_THRESHOLD = 8  # pHash 汉明距阈值

OUT_CSV = OUTPUT_DIR / "phase9b_v3_dedup.csv"
OUT_STATE = OUTPUT_DIR / "phase9b_v3_state.json"


class UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[ra] = rb


def load_pages() -> tuple[list[dict], list]:
    """返回 (rows, phash_objects)。"""
    with open(OUTPUT_DIR / "pages_index.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    phashes = [imagehash.hex_to_hash(r["phash"]) for r in rows]
    return rows, phashes


def load_ppt_dates() -> dict[str, dict]:
    with open(OUTPUT_DIR / "ppt_dates.json", encoding="utf-8") as f:
        return json.load(f)


def get_ppt_date(src: str, ppt_dates: dict) -> datetime:
    info = ppt_dates.get(src, {})
    dt_str = info.get("newest_created_dt")
    if dt_str:
        try:
            return datetime.fromisoformat(dt_str)
        except (ValueError, TypeError):
            pass
    return datetime(1970, 1, 1)


def main():
    t0 = time.perf_counter()

    logger.info("加载 pages_index.csv ...")
    rows, phashes = load_pages()
    n = len(rows)
    logger.info("  %d 页", n)

    logger.info("加载 ppt_dates.json ...")
    ppt_dates = load_ppt_dates()

    # ── 1. MD5 合并 ──
    logger.info("[1/3] MD5 精确合并 ...")
    md5_to_idx: dict[str, list[int]] = defaultdict(list)
    for i, r in enumerate(rows):
        md5_to_idx[r["md5"]].append(i)

    uf = UnionFind(n)
    md5_dup_count = 0
    for indices in md5_to_idx.values():
        if len(indices) > 1:
            primary = indices[0]
            for j in indices[1:]:
                uf.union(primary, j)
                md5_dup_count += 1
    logger.info("  MD5 重复对: %d", md5_dup_count)

    # ── 2. pHash 合并 ──
    logger.info("[2/3] pHash 汉明距扫描 (threshold < %d) ...", PHASH_THRESHOLD)
    # 先按 MD5 去重：同 MD5 的只保留一个代表参与 pHash 比对
    representatives: dict[int, int] = {}
    for i in range(n):
        root = uf.find(i)
        if root not in representatives:
            representatives[root] = i

    rep_indices = list(representatives.values())
    logger.info("  代表页: %d (去 MD5 重后)", len(rep_indices))

    phash_dup_count = 0
    for a_idx in tqdm(range(len(rep_indices)), desc="pHash scan"):
        i = rep_indices[a_idx]
        for b_idx in range(a_idx + 1, len(rep_indices)):
            j = rep_indices[b_idx]
            dist = phashes[i] - phashes[j]
            if dist < PHASH_THRESHOLD:
                uf.union(i, j)
                phash_dup_count += 1

    logger.info("  pHash 重复对: %d", phash_dup_count)

    # ── 3. 构建簇 + 权威选择 ──
    logger.info("[3/3] 构建簇 + 权威选择 ...")

    clusters: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        clusters[uf.find(i)].append(i)

    n_clusters = len(clusters)
    n_with_dup = sum(1 for v in clusters.values() if len(v) > 1)
    logger.info("  簇数: %d, 含重复: %d", n_clusters, n_with_dup)

    rows_out = []
    n_auth = 0
    n_dup_marked = 0
    cross_ppt_clusters = 0

    for cid, (root, members) in enumerate(clusters.items()):
        def auth_key(idx: int):
            r = rows[idx]
            d = get_ppt_date(r["source_file"], ppt_dates)
            return (
                -d.toordinal(),
                -(int(r.get("image_width", 0)) * int(r.get("image_height", 0))),
                int(r.get("page_num", 1)),
            )
        auth_idx = min(members, key=auth_key)
        auth = rows[auth_idx]
        distinct_srcs = sorted({rows[k]["source_file"] for k in members})
        is_cross = len(distinct_srcs) >= 2
        if is_cross and len(members) > 1:
            cross_ppt_clusters += 1

        auth_date = get_ppt_date(auth["source_file"], ppt_dates)
        dup_files = [rows[k]["filename"] for k in members if k != auth_idx]

        for k in members:
            r = rows[k]
            is_auth = (k == auth_idx)
            if is_auth:
                n_auth += 1
            else:
                n_dup_marked += 1
            rows_out.append({
                "is_authority": is_auth,
                "cluster_id": cid,
                "cluster_size": len(members),
                "n_source_files": len(distinct_srcs),
                "is_cross_ppt": is_cross,
                "this_filename": r["filename"],
                "this_source": r["source_file"],
                "this_page": r["page_num"],
                "this_md5": r["md5"],
                "this_image": r["image_path"],
                "authority_filename": auth["filename"],
                "authority_source": auth["source_file"],
                "authority_page": auth["page_num"],
                "authority_md5": auth["md5"],
                "authority_image": auth["image_path"],
                "all_source_files": " | ".join(distinct_srcs),
                "all_duplicates": " | ".join(dup_files),
                "authority_ppt_created": auth_date.date().isoformat(),
                "authority_pptx_stem": ppt_dates.get(
                    auth["source_file"], {}
                ).get("newest_pptx_stem", ""),
            })

    # ── 写出 ──
    fields = list(rows_out[0].keys())
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows_out)

    dedup_rate = round(n_dup_marked / n * 100, 1)
    state = {
        "threshold": PHASH_THRESHOLD,
        "signal": "MD5 + pHash",
        "authority_strategy": "newest_ppt_created_dt",
        "total_pages": n,
        "n_clusters": n_clusters,
        "n_clusters_with_dup": n_with_dup,
        "n_cross_ppt_clusters": cross_ppt_clusters,
        "unique_authorities": n_auth,
        "duplicates_marked": n_dup_marked,
        "dedup_rate": dedup_rate,
        "md5_dup_pairs": md5_dup_count,
        "phash_dup_pairs": phash_dup_count,
        "elapsed_sec": round(time.perf_counter() - t0, 1),
    }
    OUT_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    elapsed = time.perf_counter() - t0
    print(f"\n{'='*60}")
    print(f"  Phase 9b v3 Complete ({elapsed:.1f}s)")
    print(f"  总页数:       {n}")
    print(f"  簇数:         {n_clusters} (含重复: {n_with_dup}, 跨 PPT: {cross_ppt_clusters})")
    print(f"  权威页:       {n_auth}")
    print(f"  副本:         {n_dup_marked}  ({dedup_rate}%)")
    print(f"  MD5 重复对:   {md5_dup_count}")
    print(f"  pHash 重复对: {phash_dup_count}")
    print(f"  报告:         {OUT_CSV}")
    print(f"  状态:         {OUT_STATE}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
