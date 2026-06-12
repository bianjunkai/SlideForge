# -*- coding: utf-8 -*-
"""阶段 9c v3：输出权威页清单。

输入：output/phase9b_v3_dedup.csv
输出：output/remaining_pages_v3.csv + output/remaining_pages_by_ppt_v3.csv
"""

import csv
import logging

from config import OUTPUT_DIR, LOG_DIR, LOG_LEVEL

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "09c_v3.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

IN_CSV = OUTPUT_DIR / "phase9b_v3_dedup.csv"
OUT_CSV = OUTPUT_DIR / "remaining_pages_v3.csv"
OUT_BY_PPT = OUTPUT_DIR / "remaining_pages_by_ppt_v3.csv"


def main():
    if not IN_CSV.exists():
        logger.error("找不到 %s, 请先跑 09b_v3_dedup.py", IN_CSV)
        return

    with open(IN_CSV, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    auth_rows = [r for r in rows if r["is_authority"] == "True"]
    logger.info("权威页: %d / %d", len(auth_rows), len(rows))

    fields_map = {
        "filename": "this_filename",
        "source_file": "this_source",
        "page_num": "this_page",
        "ppt_created": "authority_ppt_created",
        "pptx_stem": "authority_pptx_stem",
        "cluster_id": "cluster_id",
        "cluster_size": "cluster_size",
        "n_source_files": "n_source_files",
        "is_cross_ppt": "is_cross_ppt",
    }
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(fields_map.keys()))
        w.writeheader()
        for r in auth_rows:
            w.writerow({k: r.get(src, "") for k, src in fields_map.items()})

    by_ppt: dict[str, int] = {}
    for r in auth_rows:
        by_ppt[r["this_source"]] = by_ppt.get(r["this_source"], 0) + 1

    with open(OUT_BY_PPT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["source_file", "remaining_pages"])
        w.writeheader()
        for src, cnt in sorted(by_ppt.items(), key=lambda kv: -kv[1]):
            w.writerow({"source_file": src, "remaining_pages": cnt})

    print(f"\n  Phase 9c v3: {len(auth_rows)} 权威页 / {len(by_ppt)} 个 source_file")


if __name__ == "__main__":
    main()
