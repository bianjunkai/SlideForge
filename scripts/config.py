"""全局配置 — 主流程脚本共用"""

from pathlib import Path

# --- 路径 ---
BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"
IMAGE_DIR = OUTPUT_DIR / "images"
LOG_DIR = OUTPUT_DIR / "logs"

# --- 渲染参数 ---
RENDER_DPI = 150
MAX_IMAGE_DIM = 1024

# --- 去重阈值(由 09b_v3_dedup.py 使用) ---
PHASH_HAMMING_THRESHOLD = 5

# --- OCR ---
OCR_MIN_TEXT_LENGTH = 5

# --- 日志 ---
LOG_LEVEL = "INFO"
