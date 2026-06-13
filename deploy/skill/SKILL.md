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
