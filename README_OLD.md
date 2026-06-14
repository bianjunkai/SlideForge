# PDF_Vector

临床 / 医药 PPT 知识库:**对 500+ 份 PPT 做单页级去重 → 提取 VLM 标签 → 用大模型自动组合成新汇报 PDF**。

## 最终成果(2026-06-12)

| 指标 | 数值 |
|------|------|
| 输入 PPT | 659 份(.pptx) → 503 份(.pdf 中间件) |
| 渲染单页 | 11,855 张 |
| 唯一图片(MD5) | 8,886 张 |
| **权威页(去重后)** | **3,190 张** |
| **去封面封底后** | **2,821 张(黄金数据)** |
| 去重率 | **73.1%** |
| VLM 标签覆盖 | **2,821 / 2,821 = 100%** |

## 怎么用(2 步)

### 1. 准备数据(用户自带,**不入仓**)

```
01_PPT源文件/  ← 原始 .pptx(可选,仅用于提取创建日期;跑完 00 可删)
02_PDF中间件/  ← 转好的 .pdf(可选,管线已经不用;若不需要重切片可删)
output/images/  ← 8,886 张 PNG 渲染图(必需,合并 PDF 依赖此)
```

**最简配置**:只要 `output/images/`(2GB,自动再生) + `output/*.json/*.csv` 交付物。
原始 PPT 和 PDF 中间件在管线跑完后**都可以删除**,索引已落盘到 `output/`。

### 2. 跑管线(产 2,821 张权威页 + 100% VLM 标签)

```bash
# 一次性
uv sync                # 或 pip install -r requirements
cp .env.example .env   # 填入 DASHSCOPE_API_KEY
bash run_pipeline.sh   # 0/5 → 5/5 全跑完
```

输出关键文件(全部在 `output/`,已入仓):
- `phase9b_v3_dedup.csv` — 11,855 行完整去重报告
- `remaining_pages_v3_no_covers.csv` — 10,438 行(权威+非权威,去封面封底)
- `page_tags.json` / `page_tags.csv` — **2,821 张权威页的 VLM 标签**(ocr_text / summary / topics / chart_type)
- `dedup_gallery_v4.html` — 可视化画廊(双击打开评审)
- `ppt_dates.json` — 各 PPT 的真实创建日期(.pptx 元数据)

## 管线 5 步

| 步骤 | 脚本 | 输入 → 输出 | 耗时 |
|------|------|-------------|------|
| 0 | `00_extract_ppt_dates.py` | 01 PPT → `ppt_dates.json` | 1 分钟 |
| 1 | `01b_render_all.py` | 02 PDF → 8,886 张 PNG + `pages_index.csv` | 5-10 分钟 |
| 2 | `09b_v3_dedup.py` | PNG → MD5/pHash 聚类 → `phase9b_v3_dedup.csv` | 30 秒 |
| 3 | `09f_v5_fulltext.py` | 02 PDF + dedup → 封面/封底检测 → `remaining_pages_v3_tagged.csv` | 1 分钟 |
| 4 | `09c_v3_pages.py` + `09d_v4_gallery.py` | dedup + tags → 权威页清单 + 画廊 HTML | 1 分钟 |
| **5** | **`09g_extract_page_tags.py`** | **2,821 张权威页 → VLM 标签** | **~90 分钟,¥5-15** |

## 大模型自动组合 PPT(MCP)

`.mcp.json` 已配置 `ppt-search` server,启动 Claude Code 后大模型自动获得 7 个工具:

| 工具 | 用途 |
|------|------|
| `list_ppts(keyword)` | 列 PPT 清单(鸟瞰 corpus) |
| `search_by_keyword(text)` | 在 OCR 文字上做关键词搜 |
| `search_by_topic(topic)` | 主题标签过滤(如 "GCP 机构") |
| `search_by_chart_type(chart)` | 图表类型过滤(如 "流程图") |
| `search_combined(keyword, topic, chart)` | 三条件组合 |
| `get_page_detail(source, page)` | 单页完整信息(含 image_path,大模型可 Read 读图) |
| `merge_presentation(keys, name)` | 拼合选中的页 → 输出 PDF |

**典型用法(给 LLM 一句自然语言)**:
> "我要做一份关于 GCP 机构备案的汇报,8-10 页,涵盖流程/信息化/案例"

LLM 工作流:
1. `list_ppts` / `search_*` 找候选
2. `get_page_detail` 拿 `image_path`,自己 Read 看图
3. 选出 8-12 张 → `merge_presentation(...)` → 输出 PDF 到 `output/merged/`

**`merge_presentation` 实现**:直接用 `output/images/` 下的 PNG 渲染图拼成新 PDF,
不再需要 `02_PDF中间件/` 源文件。每张 PNG 等比缩放到 16:9 画布(1280×720)。

## 项目结构

```
PDF_Vector/
├── .env                      # 真实 API key(不入仓)
├── .env.example              # 模板(入仓)
├── .mcp.json                 # MCP server 配置
├── run_pipeline.sh           # 一键跑全管线
├── pyproject.toml
├── uv.lock
│
├── 01_PPT源文件/             # 用户原始 .pptx(可选,跑完 00 可删,9.3 GB)
├── 02_PDF中间件/             # 转好的 .pdf(可选,管线不用了,2.4 GB)
│
├── scripts/
│   ├── config.py             # 全局配置
│   ├── 00_extract_ppt_dates.py
│   ├── 01b_render_all.py
│   ├── 09b_v3_dedup.py        # MD5 + pHash 去重
│   ├── 09f_v5_fulltext.py     # 封面/封底检测
│   ├── 09c_v3_pages.py        # 输出权威页清单
│   ├── 09d_v4_gallery.py      # 生成画廊 HTML
│   ├── 09g_extract_page_tags.py   # ⭐ VLM 标签(2,821 张)
│   ├── 10_csv_mcp_server.py   # ⭐ MCP server(LLM 工具集)
│   └── legacy/                # 老旧脚本(已废弃,保留供考古,主流程不用)
│
└── output/                    # 关键交付物(入仓)
└── output/                    # 关键交付物(入仓)
    ├── page_tags.json         # 2,821 张权威页 VLM 标签
    ├── page_tags.csv          # 扁平版
    ├── remaining_pages_v3_no_covers.csv
    ├── phase9b_v3_dedup.csv
    ├── phase9b_v3_state.json
    ├── phase1b_state.json
    ├── ppt_dates.json
    └── dedup_gallery_v4.html  # 双击打开可视化
```

## 老旧脚本(已移入 `scripts/legacy/`,供考古)

早期用 PostgreSQL/pgvector/Chinese-CLIP/Streamlit/硅基流动 VLM 实现的版本。
当前主流程只用 CSV + 阿里百炼 qwen-vl,**不依赖 torch/transformers/psycopg2/streamlit**。

`scripts/legacy/` 下的脚本:
- `01_render_and_hash.py` — 旧版渲染(被 `01b` 取代)
- `02_extract_features.py` / `02b_reencode.py` — Chinese-CLIP 抽特征(走 DB,已废弃)
- `03_import_to_db.py` — 入库 PG(已废弃)
- `04_dedup_and_tag.py` — CLIP + OCR 去重打标(走 DB,被 `09b` 取代)
- `04_quick_tag.py` — 早期 VLM 试水(被 `09g` 取代)
- `05_search_app.py` — Streamlit 检索(被 MCP server 取代)
- `06_export_obsidian.py` — 导出 Obsidian vault(用户没启用)
- `07_vlm_batch_tag.py` — 硅基流动 VLM(被 `09g` 阿里百炼取代)
- `08_mcp_server.py` — 早期 MCP(走 DB+CLIP,被 `10` 取代)
- `AGENT_ROADMAP.md` — 早期方案文档

## 重新跑管线(增量)

```bash
# 全部断点续跑:已落盘的自动跳过
.venv/bin/python scripts/00_extract_ppt_dates.py
.venv/bin/python scripts/01b_render_all.py
.venv/bin/python scripts/09b_v3_dedup.py
.venv/bin/python scripts/09f_v5_fulltext.py
.venv/bin/python scripts/09g_extract_page_tags.py   # 失败的会自动 retry
```

## 成本汇总

| 操作 | 费用 |
|------|------|
| OCR(本地 EasyOCR) | 免费 |
| PyMuPDF 文字提取 | 免费 |
| **VLM 标签(qwen3.5-35b-a3b)** | **~¥5-15 / 2,821 张** |
| MCP 工具调用 | 免费(本地) |
