"""全局配置 — 所有脚本共用"""

import os
from pathlib import Path

# --- 路径 ---
BASE_DIR = Path(__file__).resolve().parent.parent
SLICED_PDF_DIR = BASE_DIR / "03_单页切片库"
OUTPUT_DIR = BASE_DIR / "output"
IMAGE_DIR = OUTPUT_DIR / "images"
EMBEDDING_DIR = OUTPUT_DIR / "embeddings"
LOG_DIR = OUTPUT_DIR / "logs"

# --- 数据库 ---
DB_CONFIG = {
    "host": os.getenv("PPT_DB_HOST", "localhost"),
    "port": int(os.getenv("PPT_DB_PORT", "5432")),
    "dbname": os.getenv("PPT_DB_NAME", "ppt_db"),
    "user": os.getenv("PPT_DB_USER", "pptuser"),
    "password": os.getenv("PPT_DB_PASSWORD", "pptvector2025"),
}

# --- 渲染参数 ---
RENDER_DPI = 150  # 平衡清晰度与文件大小
MAX_IMAGE_DIM = 1024  # 长边最大像素

# --- CLIP 模型 ---
CLIP_MODEL_NAME = "OFA-Sys/chinese-clip-vit-base-patch16"
EMBEDDING_DIM = 512   # pooler_output 跨模态投影向量 = 512 维
BATCH_SIZE = 16  # 批量推理

# --- 去重阈值（初始值，需通过样本标定） ---
CLIP_SIM_THRESHOLD = 0.95  # CLIP 余弦相似度阈值
OCR_JACCARD_THRESHOLD = 0.7  # OCR 文本 Jaccard 重合度阈值
PHASH_HAMMING_THRESHOLD = 5  # pHash 汉明距离阈值

# --- OCR ---
OCR_MIN_TEXT_LENGTH = 5  # 有效文本最短字符数

# --- 日志 ---
LOG_LEVEL = "INFO"
