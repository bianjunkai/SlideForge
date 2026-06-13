---
name: pdf-vector
description: |
  临床/医药 PPT 单页知识库(2,821 张权威页,100% VLM 标签)。
  根据自然语言需求搜索候选页 → 看图筛选 → 拼合为新汇报 PDF。
triggers:
  - ppt
  - 汇报
  - gcp
  - 临床试验
  - 数垚
  - 演示文稿
  - 幻灯片
  - deck
  - 页面
---

# PDF Vector Skill

## 何时使用

用户说"找一份关于 X 的 PPT 页面"/"做一份关于 X 的汇报"/"演示文稿"等。
**先想**:"我能不能用 ppt-vector 这个 skill 帮用户找现成页面拼起来"。

## 数据规模

- 2,821 张权威单页(去重 + 去封面封底)
- 503 个源 PPT,涵盖 GCP 机构备案 / 临床试验 / 医院信息化 / 数垚科技方案 等
- 每页带 VLM 标签:ocr_text / summary / topics / chart_type

## 工作流(必须按顺序)

### 1. 列 PPT / 关键词搜 → 找候选

```bash
pdf-vector list                          # 鸟瞰 corpus
pdf-vector list --keyword "GCP" --limit 20
pdf-vector search "GCP机构备案"          # OCR 文字模糊匹配
pdf-vector search-topic "SOP"            # 主题标签
pdf-vector search-chart "流程图"          # 图表类型
pdf-vector search-combined --keyword "备案" --topic "GCP" --chart-type "流程图"
```

输出 JSON 含 `results[].image_path` — **用 Read 工具读图看页面长什么样**。

### 2. 拿详情

```bash
pdf-vector detail "0109汇报PPT" 1
```

返回完整 ocr_text(summary 太短时用这个做精细匹配)。

### 3. 拼合

```bash
pdf-vector merge "0109汇报PPT|1,数垚科技简介(研究型医院)|3" --output "GCP机构备案汇报.pdf"
```

输出 PDF 落到 `$PDF_VECTOR_DATA/merged/`。

## CLI 速查

| 命令 | 用途 |
|------|------|
| `pdf-vector list [--keyword K] [--limit N]` | 列 PPT 清单 |
| `pdf-vector search TEXT [--limit N]` | 关键词(在 OCR 文字) |
| `pdf-vector search-topic TOPIC [--limit N]` | 主题 |
| `pdf-vector search-chart CHART_TYPE [--limit N]` | 图表 |
| `pdf-vector search-combined --kw K --topic T --chart C` | 三条件 |
| `pdf-vector detail SOURCE PAGE` | 单页完整信息 |
| `pdf-vector merge "src1|1,src2|2" --output X.pdf` | 拼合 |

## chart_type 可选值

`流程图 / 架构图 / 组织架构图 / 数据表 / 柱状图 / 折线图 / 饼图 / 纯文字 / 封面 / 封底 / 示意图 / 其他`

## 环境

- `PDF_VECTOR_DATA`:数据目录(默认 `/opt/pdf_vector/data`),需含:
  - `page_tags.json`
  - `remaining_pages_v3_no_covers.csv`
  - `images/{md5}.png`

## 不要做

- ❌ 不要调 `pdf-vector add` — 增量入库是用户离线操作
- ❌ 不要假设 source_file 完整路径 — 用 `pdf-vector list` 拿
- ❌ 不要从 filename 推内容(因为已经是单页)

## 用户发送新 PPT + PDF 时:入库流程

**触发条件**:用户发来 `.pptx` + 对应的 `.pdf`(主名必须一致),并说"加入知识库"/"入库"/"添加工具库"等。

**全部在 VPS 上完成**,不需要任何外部机器参与。

### 项目结构(在 VPS 上)

```
/opt/pdf_vector/                  # PDF_Vector 主仓库(也是本 skill 的父目录)
├── 01_PPT源文件/                 # 原始 .pptx(用于提取创建日期)
├── 02_PDF中间件/                 # 已转好的 .pdf(管线渲染的输入)
├── scripts/00~10*.py             # 5 步管线
├── output/                       # ⭐ 数据目录 = $PDF_VECTOR_DATA
│   ├── page_tags.json
│   ├── remaining_pages_v3_no_covers.csv
│   ├── images/{md5}.png
│   └── ...
└── deploy/skill/                 # 本 skill(消费 output/)
```

### Step 1: 落盘到正确位置

agent 拿到用户上传的 `.pptx` + `.pdf`,先放到对应目录:

```bash
PROJECT=/opt/pdf_vector
PPT_NAME="数垚科技介绍"   # 主名(去扩展名)

# .pptx 放 01_PPT源文件/(用 00_extract_ppt_dates.py 提取创建日期)
cp /uploaded/${PPT_NAME}.pptx ${PROJECT}/01_PPT源文件/

# .pdf 放 02_PDF中间件/(用 01b_render_all.py 渲染)
cp /uploaded/${PPT_NAME}.pdf ${PROJECT}/02_PDF中间件/
```

主名必须一致(脚本靠主名做匹配);不一致 → 停下来告诉用户,要求重发或重命名。

### Step 2: 在 VPS 上跑增量管线

```bash
cd /opt/pdf_vector

.venv/bin/python scripts/00_extract_ppt_dates.py    # 追加 ppt_dates.json
.venv/bin/python scripts/01b_render_all.py          # 渲染新 PDF → 新 PNG(增量)
.venv/bin/python scripts/09b_v3_dedup.py            # 跟已有 PNG 去重
.venv/bin/python scripts/09f_v5_fulltext.py         # 判封面封底
.venv/bin/python scripts/09c_v3_pages.py            # 重生权威页清单
.venv/bin/python scripts/09d_v4_gallery.py          # 重生画廊(可选)
.venv/bin/python scripts/09g_extract_page_tags.py   # VLM 标签新页(增量,跳过已有)
```

**关键**:
- VLM 步骤(`09g`)只跑**新加的页**(`page_tags.json` 已有的 key 会跳过),通常 5-30 分钟
- 失败会写到 `output/page_tags_failed.json`,可用 `09g --retry-failed` 重跑

### Step 3: 验证 + 报告

跑完后用 skill 自己验证:

```bash
# 确认新 PPT 进 list
pdf-vector list --keyword "${PPT_NAME}" --limit 5
# → 应看到新 PPT + n_authority_pages > 0

# 确认新页可搜
pdf-vector search "新PPT里的某关键词" --limit 5
# → 应看到新页命中
```

告诉用户:
- 入了多少张权威页(`n_authority_pages`)
- VLM 标了多久 / 花了多少
- 失败的页数(如有,会列在 `output/page_tags_failed.json`)

### 异常处理

| 现象 | 原因 | 处理 |
|------|------|------|
| 跑完 09g 后 `search` 找不到新页 | `page_tags.json` 已更新但 corpus 内存没重载 | `pdf-vector` 重新跑一次(进程退出再启动即重载),或重启 OpenClaw |
| VLM 跑了几小时没完 | 老的 4,000+ 页没跳过(可能是 page_tags.json 损坏) | 删 `output/page_tags_failed.json`,用 `09g --retry-failed` 重跑 |
| merge 拼不出新页的 PDF | images/ 缺图 | 检查 01b 是否真渲染了新 PNG(看 `output/images/` 时间戳) |
| 列表里新 PPT 的 `n_authority_pages = 0` | 整份 PPT 被判成封面封底,或全是非权威 | 看 `output/remaining_pages_v3_no_covers.csv` 该 PPT 的行 |

### agent 自身**不要**做的事

- ❌ **不要**试图把 `.pptx` 转 `.pdf`(用户会发 .pdf;VPS 上没 Office;质量要求是用户的责任)
- ❌ **不要**直接编辑 `$PDF_VECTOR_DATA` 下的 JSON / CSV(应该让管线自动生成)
- ❌ **不要**跳过任何一步(每步都依赖上一步的产物)
- ❌ **不要**在跑管线时同时调 `pdf-vector`(会读到中间态数据)
