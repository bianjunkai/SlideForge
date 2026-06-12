# -*- coding: utf-8 -*-
"""阶段 0：从 .pptx 源文件提取真实创建日期 + 匹配到现有 PDF 的 source_file。

输入：01_PPT源文件/*.pptx（以及少数 .ppt）
输出：output/ppt_dates.json

逻辑：
  1. 用 zipfile 打开 .pptx，读 docProps/core.xml 的 <dcterms:created> 和 <dc:creator>
  2. 读 docProps/app.xml 的 <Slides>
  3. 对 .ppt 旧格式回落到文件系统 mtime（PowerPoint 二进制格式无元数据）
  4. 三层文件名匹配：精确 / 归一化（去日期/版本/后缀） / 未匹配
  5. 同一个 PDF 可能有多个 PPT 版本（1.pptx + 1_3.pptx），全部保留，dedup 阶段取最新
"""

import json
import logging
import re
import zipfile
from datetime import datetime
from pathlib import Path

import xml.etree.ElementTree as ET

from config import BASE_DIR, OUTPUT_DIR, LOG_DIR, LOG_LEVEL

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "00_extract_ppt_dates.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

PPTX_SOURCE_DIR = BASE_DIR / "01_PPT源文件"
PDF_REF_DIR = BASE_DIR / "02_PDF中间件"
OUT_FILE = OUTPUT_DIR / "ppt_dates.json"
UNMATCHED_FILE = OUTPUT_DIR / "ppt_dates_unmatched.json"

# 命名空间
NS = {
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    "app": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
}

# 归一化模式
NORM_PATTERNS = [
    re.compile(r"^\d{8}"),                          # 20230515 前缀
    re.compile(r"^v\d+(\.\d+)*"),                    # v2.1 / v3
    re.compile(r"\(\d+\)$"),                        # 末尾 (1) (2)
    re.compile(r"_\d+$"),                           # 末尾 _2 _3
    re.compile(r"^\d{4}[-./]\d{1,2}[-./]\d{1,2}"),  # 2023-05-15 前缀
    re.compile(r"^\d{6}$"),                          # 202305 前缀（YYYYMM）
]


# ---------- 1) 元数据读取 ----------

def read_pptx_meta(pptx_path: Path) -> dict:
    """从 .pptx 读 dcterms:created / dc:creator / Slides 数。失败返回部分字段。"""
    meta = {
        "created": None,
        "modified": None,
        "creator": None,
        "last_modified_by": None,
        "slide_count": None,
        "app_name": None,
    }
    try:
        with zipfile.ZipFile(pptx_path, "r") as z:
            names = z.namelist()

            if "docProps/core.xml" in names:
                with z.open("docProps/core.xml") as f:
                    root = ET.fromstring(f.read())
                el = root.find("dcterms:created", NS)
                if el is not None and el.text:
                    meta["created"] = el.text.strip()
                el = root.find("dcterms:modified", NS)
                if el is not None and el.text:
                    meta["modified"] = el.text.strip()
                el = root.find("dc:creator", NS)
                if el is not None and el.text:
                    meta["creator"] = el.text.strip()
                el = root.find("cp:lastModifiedBy", NS)
                if el is not None and el.text:
                    meta["last_modified_by"] = el.text.strip()

            if "docProps/app.xml" in names:
                with z.open("docProps/app.xml") as f:
                    root = ET.fromstring(f.read())
                el = root.find("app:Slides", NS)
                if el is not None and el.text:
                    try:
                        meta["slide_count"] = int(el.text)
                    except ValueError:
                        pass
                el = root.find("app:Application", NS)
                if el is not None and el.text:
                    meta["app_name"] = el.text.strip()
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        logger.warning("无法解析 %s 的元数据: %s", pptx_path.name, e)
    return meta


def read_ppt_fallback_mtime(ppt_path: Path) -> dict:
    """旧 .ppt 二进制格式无元数据，使用文件 mtime 兜底。"""
    mtime = datetime.fromtimestamp(ppt_path.stat().st_mtime)
    return {
        "created": mtime.isoformat() + "Z",
        "modified": mtime.isoformat() + "Z",
        "creator": None,
        "last_modified_by": None,
        "slide_count": None,
        "app_name": "PowerPoint (binary, no metadata)",
    }


def to_date(created_iso: str | None) -> datetime | None:
    """ISO 8601 字符串 → naive datetime。失败返回 None。"""
    if not created_iso:
        return None
    try:
        s = created_iso.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except (ValueError, TypeError):
        return None


# ---------- 2) 文件名匹配 ----------

def normalize_stem(stem: str) -> str:
    """去掉常见日期/版本/后缀，保留核心名字用于模糊匹配。"""
    s = stem
    changed = True
    while changed:
        changed = False
        for pat in NORM_PATTERNS:
            new_s = pat.sub("", s, count=1).strip(" -_.")
            if new_s != s:
                s = new_s
                changed = True
    return s


def build_pdf_index() -> dict[str, str]:
    """返回 {normalized_or_original_stem: original_stem} 用于反查 PDF 主名。"""
    pdfs = list(PDF_REF_DIR.glob("*.pdf"))
    idx: dict[str, str] = {}
    for p in pdfs:
        stem = p.stem
        idx[stem] = stem
        norm = normalize_stem(stem)
        if norm and norm not in idx:
            idx[norm] = stem
    logger.info("PDF 索引: %d 文件，归一化后 %d 唯一键", len(pdfs), len(idx))
    return idx


def match_pptx_to_pdf(stem: str, pdf_index: dict[str, str]) -> tuple[str | None, str]:
    """三层匹配：精确 → 归一化 → 未匹配。"""
    if stem in pdf_index:
        return pdf_index[stem], "exact"
    norm = normalize_stem(stem)
    if norm and norm in pdf_index:
        return pdf_index[norm], "normalized"
    return None, "unmatched"


# ---------- 3) 主流程 ----------

def collect_pptx_meta():
    """返回 (result_dict, unmatched_list, stats)。

    result_dict 结构：
      {
        "<pdf_source_stem 或 pptx_stem>": {
          "matched_pdf": str | None,         # 是否匹配到 PDF
          "match_status": "exact"/"normalized"/"unmatched",
          "pptx_versions": [                # 所有匹配到此的 PPT
            {
              "stem": "1_3",
              "pptx_path": "/abs/path/1_3.pptx",
              "created": "ISO",
              "created_dt": "naive ISO",
              "modified": "ISO",
              "creator": "...",
              "last_modified_by": "...",
              "slide_count": 10,
              "app_name": "...",
              "date_source": "pptx_core_xml" 或 "filesystem_mtime" 或 "no_metadata",
            },
            ...
          ],
          "newest_created_dt": "naive ISO",  # 选 pptx_versions 中最新的
          "newest_pptx_stem": "...",
        }
      }
    """
    if not PPTX_SOURCE_DIR.exists():
        logger.error("源目录不存在: %s", PPTX_SOURCE_DIR)
        return {}, [], {"error": "source dir missing"}

    pptx_files = sorted(PPTX_SOURCE_DIR.glob("*.pptx"))
    ppt_files = sorted(PPTX_SOURCE_DIR.glob("*.ppt"))
    logger.info("发现 %d 份 .pptx + %d 份 .ppt", len(pptx_files), len(ppt_files))

    pdf_index = build_pdf_index()

    result: dict[str, dict] = {}
    unmatched: list[dict] = []
    n_exact = n_norm = n_unmatched = n_no_date = 0

    def add_version(key: str, version: dict, matched_pdf: str | None, match_status: str):
        nonlocal n_exact, n_norm
        if key not in result:
            result[key] = {
                "matched_pdf": matched_pdf,
                "match_status": match_status,
                "pptx_versions": [],
            }
        result[key]["pptx_versions"].append(version)
        if match_status == "exact":
            n_exact += 1
        elif match_status == "normalized":
            n_norm += 1

    for pptx_path in pptx_files:
        meta = read_pptx_meta(pptx_path)
        source_stem = pptx_path.stem
        matched_pdf, match_status = match_pptx_to_pdf(source_stem, pdf_index)

        if match_status == "unmatched":
            n_unmatched += 1
            unmatched.append({
                "pptx": pptx_path.name,
                "stem": source_stem,
                "normalized_stem": normalize_stem(source_stem),
            })

        created_dt = to_date(meta.get("created"))
        if created_dt is None:
            n_no_date += 1

        version = {
            "stem": source_stem,
            "pptx_path": str(pptx_path),
            "created": meta.get("created"),
            "created_dt": created_dt.isoformat() if created_dt else None,
            "modified": meta.get("modified"),
            "creator": meta.get("creator"),
            "last_modified_by": meta.get("last_modified_by"),
            "slide_count": meta.get("slide_count"),
            "app_name": meta.get("app_name"),
            "date_source": "pptx_core_xml" if meta.get("created") else "no_metadata",
        }

        # key: PDF 主名（如果匹配到），否则用 pptx 主名
        key = matched_pdf if matched_pdf else source_stem
        add_version(key, version, matched_pdf, match_status)

    # 旧 .ppt 格式（mtime 兜底）
    for ppt_path in ppt_files:
        meta = read_ppt_fallback_mtime(ppt_path)
        source_stem = ppt_path.stem
        matched_pdf, match_status = match_pptx_to_pdf(source_stem, pdf_index)

        if match_status == "unmatched":
            n_unmatched += 1
            unmatched.append({
                "ppt": ppt_path.name,
                "stem": source_stem,
                "normalized_stem": normalize_stem(source_stem),
            })

        version = {
            "stem": source_stem,
            "pptx_path": str(ppt_path),
            "created": meta.get("created"),
            "created_dt": to_date(meta.get("created")).isoformat() if meta.get("created") else None,
            "modified": meta.get("modified"),
            "creator": meta.get("creator"),
            "slide_count": meta.get("slide_count"),
            "app_name": meta.get("app_name"),
            "date_source": "filesystem_mtime",
        }
        key = matched_pdf if matched_pdf else source_stem
        add_version(key, version, matched_pdf, match_status)

    # 给每个 entry 选 newest
    for key, entry in result.items():
        versions = entry["pptx_versions"]
        with_dt = [v for v in versions if v.get("created_dt")]
        if with_dt:
            newest = max(with_dt, key=lambda v: v["created_dt"])
        else:
            newest = versions[0]
        entry["newest_created_dt"] = newest.get("created_dt")
        entry["newest_pptx_stem"] = newest.get("stem")
        entry["newest_pptx_path"] = newest.get("pptx_path")
        entry["newest_creator"] = newest.get("creator")
        entry["newest_slide_count"] = newest.get("slide_count")
        entry["n_pptx_versions"] = len(versions)

    return result, unmatched, {
        "n_exact": n_exact,
        "n_norm": n_norm,
        "n_unmatched": n_unmatched,
        "n_no_date": n_no_date,
    }


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    result, unmatched, stats = collect_pptx_meta()

    OUT_FILE.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    UNMATCHED_FILE.write_text(
        json.dumps(unmatched, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\n{'='*60}")
    print(f"  Phase 0 Complete")
    print(f"  匹配到 PDF: 精确 {stats['n_exact']} | 归一化 {stats['n_norm']} | 未匹配 {stats['n_unmatched']}")
    print(f"  缺日期元数据: {stats['n_no_date']}")
    print(f"  输出条目: {len(result)} (key=PDF 主名 或 孤立 PPT 主名)")
    print(f"  输出文件: {OUT_FILE}")
    print(f"  未匹配清单: {UNMATCHED_FILE}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
