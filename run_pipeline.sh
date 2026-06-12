#!/bin/bash
# PDF_Vector 去重管线 — 从原始 PDF 到干净的权威页清单
# 用法: bash run_pipeline.sh
set -e

cd "$(dirname "$0")"
PY=.venv/bin/python

echo "============================================"
echo "  PDF Vector 去重管线"
echo "  输入: 02_PDF中间件/*.pdf (505 份)"
echo "  输入: 01_PPT源文件/*.pptx (659 份, 元数据)"
echo "============================================"

# Step 0: 提取 PPT 创建日期 (如果 ppt_dates.json 不存在)
if [ ! -f output/ppt_dates.json ]; then
    echo "[0/5] 提取 PPT 元数据 ..."
    $PY scripts/00_extract_ppt_dates.py
else
    echo "[0/5] PPT 元数据已就绪 (跳过)"
fi

# Step 1: 渲染所有 PDF 页面
echo "[1/5] 渲染 505 份 PDF → 图片 + MD5 + pHash ..."
$PY scripts/01b_render_all.py

# Step 2: MD5 + pHash 去重
echo "[2/5] 多信号去重 (MD5 + pHash, 日期权威) ..."
$PY scripts/09b_v3_dedup.py

# Step 3: 封面/封底识别
echo "[3/5] 封面/封底检测 (PyMuPDF + EasyOCR 补扫) ..."
$PY scripts/09f_v5_fulltext.py

# Step 4: 权威页清单
echo "[4/5] 生成权威页清单 ..."
$PY scripts/09c_v3_pages.py

# Step 5: 画廊
echo "[5/5] 生成可视化画廊 ..."
$PY scripts/09d_v4_gallery.py

echo ""
echo "============================================"
echo "  完成!"
echo ""
echo "  最终交付物:"
echo "    output/remaining_pages_v3_no_covers.csv   — 去头尾权威页清单"
echo "    output/remaining_pages_v3_tagged.csv       — 全部权威页(带标签)"
echo "    output/dedup_gallery_v4.html               — 可视化画廊"
echo "    output/pages_index.csv                     — 全量渲染索引"
echo "============================================"
