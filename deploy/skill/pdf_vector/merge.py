"""合并 — PNG → 单页 PDF → 拼合"""
from io import BytesIO
from pathlib import Path

import fitz
from PIL import Image

from . import config
from .corpus import load

PAGE_W_PX = 1280
PAGE_H_PX = 720


def _png_to_pdf_page(png_path: Path) -> fitz.Document:
    img = Image.open(png_path).convert("RGB")
    w, h = img.size
    scale = min(PAGE_W_PX / w, PAGE_H_PX / h)
    new_w, new_h = int(w * scale), int(h * scale)
    img_resized = img.resize((new_w, new_h), Image.LANCZOS)
    canvas = Image.new("RGB", (PAGE_W_PX, PAGE_H_PX), (0, 0, 0))
    canvas.paste(img_resized, ((PAGE_W_PX - new_w) // 2, (PAGE_H_PX - new_h) // 2))
    buf = BytesIO()
    canvas.save(buf, format="PDF", resolution=150.0)
    buf.seek(0)
    return fitz.open(stream=buf.getvalue(), filetype="pdf")


def merge_presentation(slide_keys: list, output_name: str) -> dict:
    """slide_keys: ["source_file|page_num", ...]"""
    load()
    if not slide_keys:
        raise ValueError("slide_keys 不能为空")

    from . import corpus
    tasks = []
    for key in slide_keys:
        meta = corpus._page_meta.get(key)
        if not meta:
            raise ValueError(f"未找到 {key}(可能不是权威页)")
        png_path = Path(meta["image_path"])
        if not png_path.exists():
            raise FileNotFoundError(f"找不到图片 {png_path}")
        tasks.append((key, meta["source_file"], meta["page_num"], png_path))

    out_dir = config.ensure_merged_dir()
    out_path = out_dir / output_name

    merged = fitz.open()
    sources = []
    for key, src, pg, png in tasks:
        single = _png_to_pdf_page(png)
        merged.insert_pdf(single)
        single.close()
        if str(png) not in sources:
            sources.append(str(png))
    merged.save(str(out_path))
    merged.close()

    return {"output": str(out_path), "pages": len(tasks), "sources": sources}
