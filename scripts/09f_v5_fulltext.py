# -*- coding: utf-8 -*-
"""封面封底 v5：PyMuPDF 全量文字 + EasyOCR 补扫无声页面。

策略：
  1. PyMuPDF 扫所有源 PDF 的全部页文字层（毫秒级）
  2. 文字层为空或过短的页 → EasyOCR 补扫
  3. 关键词 + 簇 MD5 传播
"""

import csv, json
from collections import defaultdict
from pathlib import Path
import fitz

from config import OUTPUT_DIR

DEDUP_CSV = OUTPUT_DIR / "phase9b_v3_dedup.csv"
PDF_DIR = OUTPUT_DIR.parent / "02_PDF中间件"
OUT_TAGGED = OUTPUT_DIR / "remaining_pages_v3_tagged.csv"
OUT_NO_COVERS = OUTPUT_DIR / "remaining_pages_v3_no_covers.csv"

BACK_KW = [
    "谢谢", "感谢", "Thank", "THANKS", "Q&A", "Q & A", "敬请", "致谢",
    "再见", "结束", "谢幕", "联系方式", "二维码",
    "期待合作", "恭候", "聆听", "批评指正", "感恩",
    "感谢聆听", "感谢观看",
    "简约有价值",
    "简约智慧医疗",
]
COVER_KW = [
    "汇报", "介绍", "方案", "项目", "平台", "系统", "解决方案",
    "演示", "报告", "规划", "建设", "设计", "架构", "产品",
    "科技", "有限", "CEO", "创始人", "服务商",
]

def has_date_pattern(text: str) -> bool:
    """文本中含日期格式 '2024 年 11 月' 等。"""
    import re
    return bool(re.search(r'\d{4}\s*年', text))

def is_back(text: str) -> bool:
    tl = text.lower()
    return any(kw.lower() in tl for kw in BACK_KW)

def is_cover(text: str) -> bool:
    n = len(text.replace(" ", ""))
    if n < 80 and any(kw in text for kw in COVER_KW):
        return True
    if n < 200 and has_date_pattern(text):       # 日期封面字数多(公司名+标题+日期)
        return True
    if n < 15:
        return True
    return False


def main():
    with open(DEDUP_CSV, encoding="utf-8") as f:
        all_rows = list(csv.DictReader(f))
    print(f"全量: {len(all_rows)} 行")

    # 收集每 PPT 的页号
    src_pages: dict[str, set[int]] = defaultdict(set)
    img_by_key: dict[tuple[str, int], str] = {}  # (src, pg) → image_path (for authority pages)
    for r in all_rows:
        src_pages[r["this_source"]].add(int(r["this_page"]))
        if r["is_authority"] == "True":
            img_by_key[(r["this_source"], int(r["this_page"]))] = r["this_image"]

    print(f"source_file: {len(src_pages)}")

    # 阶段 1: PyMuPDF 全量
    print("阶段 1/2: PyMuPDF 全量扫描 ...")
    text_cache: dict[tuple[str, int], str] = {}
    need_ocr: list[tuple[str, int, str]] = []  # (src, pg, image_path)

    for i, (src, pages) in enumerate(src_pages.items()):
        if i % 100 == 0:
            print(f"  {i}/{len(src_pages)} ...")
        pdf_path = PDF_DIR / f"{src}.pdf"
        if not pdf_path.exists():
            continue
        try:
            doc = fitz.open(str(pdf_path))
            for pg in pages:
                if 1 <= pg <= len(doc):
                    text = doc[pg - 1].get_text()
                    text_cache[(src, pg)] = text
                    if len(text.strip()) < 10:  # 文字层太少 → OCR 补
                        img = img_by_key.get((src, pg))
                        if img:
                            need_ocr.append((src, pg, img))
            doc.close()
        except Exception:
            pass

    print(f"OCR 补扫: {len(need_ocr)} 页")

    # 阶段 2: EasyOCR 补扫
    if need_ocr:
        print("阶段 2/2: EasyOCR 补扫 ...")
        import easyocr
        ocr = easyocr.Reader(["ch_sim", "en"], gpu=False, verbose=False)
        for i, (src, pg, img_path) in enumerate(need_ocr):
            if i % 50 == 0:
                print(f"  {i}/{len(need_ocr)} ...")
            try:
                results = ocr.readtext(img_path, detail=0)
                text_cache[(src, pg)] = " ".join(t for t in results if t.strip())
            except Exception:
                pass

    # 关键词打标
    page_tags: dict[tuple[str, str], str] = {}
    for (src, pg), text in text_cache.items():
        key = (src, str(pg))
        if is_back(text):
            page_tags[key] = "封底"
        elif is_cover(text):
            page_tags[key] = "封面"

    print(f"打标: 封面={sum(1 for v in page_tags.values() if v=='封面')} 封底={sum(1 for v in page_tags.values() if v=='封底')}")

    # 簇 MD5 传播
    clusters: dict[str, list[dict]] = defaultdict(list)
    for r in all_rows:
        clusters[r["cluster_id"]].append(r)

    propagated = 0
    for cid, members in clusters.items():
        tags_by_md5: dict[str, str] = {}
        for m in members:
            k = (m["this_source"], m["this_page"])
            if k in page_tags:
                tags_by_md5[m["this_md5"]] = page_tags[k]
        for m in members:
            k = (m["this_source"], m["this_page"])
            if k not in page_tags and m["this_md5"] in tags_by_md5:
                page_tags[k] = tags_by_md5[m["this_md5"]]
                propagated += 1

    print(f"簇传播: +{propagated}")
    print(f"最终: 封面={sum(1 for v in page_tags.values() if v=='封面')} 封底={sum(1 for v in page_tags.values() if v=='封底')}")

    # 写出
    fieldnames = list(all_rows[0].keys()) + ["page_type"]
    with open(OUT_TAGGED, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        w.writeheader()
        for r in all_rows:
            k = (r["this_source"], r["this_page"])
            r["page_type"] = page_tags.get(k, "")
            w.writerow(r)

    no_covers = [r for r in all_rows if r.get("page_type", "") not in ("封面", "封底")]
    with open(OUT_NO_COVERS, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        w.writeheader()
        for r in no_covers:
            w.writerow(r)

    total_auth = sum(1 for r in all_rows if r["is_authority"] == "True")
    no_auth = sum(1 for r in no_covers if r["is_authority"] == "True")
    print(f"权威页: {total_auth} → {no_auth} (移除 {total_auth - no_auth})")
    print(f"→ {OUT_NO_COVERS}")


if __name__ == "__main__":
    main()
