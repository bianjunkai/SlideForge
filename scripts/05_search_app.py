"""阶段 5：Streamlit 检索引擎

用法：
  uv run python scripts/05_search_app.py
  然后在浏览器打开 http://localhost:8501
"""

import io
import logging
from pathlib import Path

import streamlit as st
import psycopg2
import numpy as np
import torch
from PIL import Image
from transformers import AutoModel, AutoProcessor

from config import (
    DB_CONFIG, IMAGE_DIR, OUTPUT_DIR,
    CLIP_MODEL_NAME, EMBEDDING_DIM,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

st.set_page_config(page_title="PPT 视觉语义检索", layout="wide")
st.title("PPT 视觉语义检索引擎")

# --- 数据库连接 ---
@st.cache_resource
def get_db():
    return psycopg2.connect(**DB_CONFIG)

@st.cache_resource
def load_clip():
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    processor = AutoProcessor.from_pretrained(CLIP_MODEL_NAME, trust_remote_code=True)
    model = AutoModel.from_pretrained(CLIP_MODEL_NAME, trust_remote_code=True).to(device)
    model.eval()
    return model, processor, device


def encode_text(text: str) -> np.ndarray:
    model, processor, device = load_clip()
    inputs = processor(text=[text], return_tensors="pt", padding=True).to(device)
    with torch.no_grad():
        out = model.get_text_features(**inputs)
    # pooler_output = 512-dim cross-modal projection（图文对齐空间）
    emb = out.pooler_output.float().cpu().numpy()
    norms = np.linalg.norm(emb, axis=1, keepdims=True)
    return emb / norms

def search_by_vector(query_emb: np.ndarray, limit: int = 20) -> list[dict]:
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT id, source_file, page_num, ocr_text, ai_tags, image_path,
               (vision_embedding <=> %s::vector) AS distance
        FROM ppt_pages
        WHERE vision_embedding IS NOT NULL
          AND is_duplicate_of IS NULL
        ORDER BY vision_embedding <=> %s::vector
        LIMIT %s
    """, (query_emb.flatten().tolist(), query_emb.flatten().tolist(), limit))
    rows = cur.fetchall()
    cur.close()
    return [
        {
            "id": str(r[0]),
            "source_file": r[1],
            "page_num": r[2],
            "ocr_text": r[3],
            "ai_tags": r[4],
            "image_path": r[5],
            "distance": r[6],
        }
        for r in rows
    ]

def search_by_filters(topics=None, source_file=None, ocr_kw=None, limit: int = 50) -> list[dict]:
    conn = get_db()
    cur = conn.cursor()
    conditions = ["is_duplicate_of IS NULL"]
    params = []
    if topics:
        topic_list = " OR ".join([f"ai_tags->>'topics' LIKE %s" for _ in topics])
        conditions.append(f"({topic_list})")
        for t in topics:
            params.append(f"%{t}%")
    if source_file:
        conditions.append("source_file LIKE %s")
        params.append(f"%{source_file}%")
    if ocr_kw:
        conditions.append("ocr_text LIKE %s")
        params.append(f"%{ocr_kw}%")
    params.append(limit)
    cur.execute(
        f"""
        SELECT id, source_file, page_num, ocr_text, ai_tags, image_path
        FROM ppt_pages
        WHERE {' AND '.join(conditions)}
        LIMIT %s
        """,
        tuple(params),
    )
    rows = cur.fetchall()
    cur.close()
    return [
        {
            "id": str(r[0]),
            "source_file": r[1],
            "page_num": r[2],
            "ocr_text": r[3],
            "ai_tags": r[4],
            "image_path": r[5],
        }
        for r in rows
    ]

def load_thumbnail(image_path: str, max_w: int = 300) -> Image.Image:
    try:
        img = Image.open(image_path).convert("RGB")
        w, h = img.size
        if w > max_w:
            ratio = max_w / w
            img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
        return img
    except Exception:
        return Image.new("RGB", (300, 200), (200, 200, 200))

def render_tags(tags: dict) -> str:
    topics = tags.get("topics", []) if tags else []
    charts = tags.get("chart_types", []) if tags else []
    all_tags = topics + charts
    if not all_tags:
        return ""
    return " · ".join(
        f'<span style="background:#4F46E5;color:white;padding:2px 8px;border-radius:12px;font-size:12px;margin:2px;display:inline-block">{t}</span>'
        for t in all_tags
    )

# --- Sidebar ---
st.sidebar.header("筛选条件")

topic_options = ["临床试验", "医院信息化", "区域协同", "专病数据库", "数据平台", "药研协作", "概览/架构"]
selected_topics = st.sidebar.multiselect("主题标签", topic_options)
source_file_kw = st.sidebar.text_input("来源文件包含", "")
ocr_kw = st.sidebar.text_input("页面文字包含", "")

st.sidebar.markdown("---")
st.sidebar.markdown("**提示**：搜索框输入自然语言，如「蓝色的架构图」")

# --- Main search ---
query = st.text_input(
    "🔍 自然语言搜索",
    placeholder="例如：临床试验平台架构图、区域协同流程图",
    label_visibility="collapsed",
)

if st.button("搜索", type="primary"):
    if not query.strip():
        st.warning("请输入搜索内容")
    else:
        with st.spinner("正在编码查询..."):
            query_emb = encode_text(query)

        with st.spinner("正在检索..."):
            results = search_by_vector(query_emb)

        st.success(f"找到 {len(results)} 条结果")

        for res in results:
            try:
                img = load_thumbnail(res["image_path"])
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=85)
                buf.seek(0)

                tags_html = render_tags(res["ai_tags"])

                with st.container():
                    col1, col2 = st.columns([1, 3])
                    with col1:
                        st.image(buf, use_container_width=True)
                    with col2:
                        st.markdown(f"**{res['source_file']}** (第 {res['page_num']} 页)")
                        if tags_html:
                            st.markdown(tags_html, unsafe_allow_html=True)
                        ocr = res["ocr_text"] or ""
                        if ocr:
                            st.text(ocr[:300] + ("..." if len(ocr) > 300 else ""))
                        st.markdown(f"相似度距离: `{res['distance']:.4f}`  ·  `ID: {res['id'][:8]}...`")
                    st.divider()
            except Exception as e:
                logger.warning("Failed to render result %s: %s", res["id"], e)

# --- Filter-only search ---
if selected_topics or source_file_kw or ocr_kw:
    st.divider()
    st.subheader("筛选结果")
    results = search_by_filters(
        topics=selected_topics,
        source_file=source_file_kw or None,
        ocr_kw=ocr_kw or None,
    )
    st.success(f"筛选出 {len(results)} 条结果")
    for res in results:
        try:
            img = load_thumbnail(res["image_path"])
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
            buf.seek(0)
            tags_html = render_tags(res["ai_tags"])
            with st.container():
                col1, col2 = st.columns([1, 3])
                with col1:
                    st.image(buf, use_container_width=True)
                with col2:
                    st.markdown(f"**{res['source_file']}** (第 {res['page_num']} 页)")
                    if tags_html:
                        st.markdown(tags_html, unsafe_allow_html=True)
                    ocr = res["ocr_text"] or ""
                    if ocr:
                        st.text(ocr[:200] + ("..." if len(ocr) > 200 else ""))
                st.divider()
        except Exception as e:
            logger.warning("Failed to render result %s: %s", res["id"], e)
