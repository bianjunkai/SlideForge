# 🔥 SlideForge

> **AI-Powered PPT Knowledge Base & Semantic Search Engine**  
> 从 500+ 份临床试验 PPT 中智能提取、去重、标注 2,821 张权威页面，让 AI Agent 自动组合成新的演示文稿

[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![Status](https://img.shields.io/badge/status-production-green.svg)]()

---

## 📖 项目简介

**SlideForge** 是一个专为临床试验/医药领域设计的 PPT 知识库系统。它能：

1. **智能去重**：从 11,855 张页面中去重到 2,821 张权威页（去重率 76%）
2. **VLM 标注**：使用多模态大模型为每张页面生成语义摘要、主题标签、图表类型
3. **语义搜索**：基于分层权重的智能搜索引擎，精准匹配用户需求
4. **自动组合**：AI Agent 从知识库中挑选页面，自动拼合成新 PPT

### 核心数据

| 指标 | 数值 |
|------|------|
| 输入 PPT | 659 份 → 503 份有效 |
| 渲染页面 | 11,855 张 |
| 去重后唯一图片 | 8,886 张 |
| **权威页面** | **2,821 张** |
| VLM 标签覆盖率 | **100%** |
| 涵盖主题 | GCP 机构备案、临床试验管理、医院信息化、数字化解决方案 |

---

## ✨ 核心特性

### 1. 🎯 智能语义搜索 v2.0

**分层权重匹配**：
```
最终得分 = Summary 匹配 × 3.0 + Topics 匹配 × 2.0 + OCR 匹配 × 1.0
           × 时间衰减系数 (0.3 ~ 1.0)
```

**优势**：
- ✅ **OR 默认匹配** - 解决传统 AND 模式召回率低的问题
- ✅ **同义词扩展** - 30+ 组专业术语（GCP ↔ 药物临床试验机构）
- ✅ **时间衰减** - 优先推荐新内容
- ✅ **得分透明** - 每个结果附带详细得分分解

**示例**：
```bash
pdf-vector search "数垚科技 AI 临床试验 全流程"
# 返回 20 个结果，按相关性排序，得分 15+ 表示高度相关
```

### 2. 🤖 AI Agent 自动组合 PPT

通过 **MCP (Model Context Protocol)** 集成，AI Agent 获得 7 个工具：

```python
# Agent 工作流
用户: "做一份关于 GCP 机构备案的汇报，8-10 页"
  ↓
Agent:
  1. list_ppts(keyword="GCP") - 浏览候选 PPT
  2. search_by_keyword("GCP 机构 备案 流程") - 搜索相关页面
  3. get_page_detail() → Read 图片 → 人工判断质量
  4. merge_presentation([...]) → 输出新 PDF
```

### 3. 🏷️ VLM 多维度标注

每张页面包含：
- **ocr_text** - OCR 提取的文字（500-1500 字）
- **summary** - VLM 生成的语义摘要（20-80 字）
- **topics** - 主题标签（1-3 个）
- **chart_type** - 图表类型（流程图、架构图、数据表等 12 种）

**标注模型**：阿里百炼 `qwen3.5-35b-a3b`（多模态）

### 4. 🔍 高效去重算法

**MD5 + pHash 双重检测**：
- MD5 哈希检测完全重复（像素级）
- pHash 检测视觉相似（轻微变化也能识别）
- 自动过滤封面、封底、非内容页

---

## 🚀 快速开始

### 前置要求

- Python 3.12+
- [uv](https://github.com/astral-sh/uv) 或 pip
- 阿里百炼 API Key（用于 VLM 标注）

### 安装

```bash
# 克隆项目
git clone https://github.com/yourusername/slideforge.git
cd slideforge

# 安装依赖
uv sync
# 或
pip install -r requirements.txt

# 配置 API Key
cp .env.example .env
# 编辑 .env，填入 DASHSCOPE_API_KEY
```

### 运行管线

```bash
# 一键运行全流程（5 步）
bash run_pipeline.sh

# 或手动逐步运行
.venv/bin/python scripts/00_extract_ppt_dates.py   # 提取 PPT 创建日期
.venv/bin/python scripts/01b_render_all.py          # 渲染 PDF → PNG
.venv/bin/python scripts/09b_v3_dedup.py            # MD5 + pHash 去重
.venv/bin/python scripts/09f_v5_fulltext.py         # 封面封底检测
.venv/bin/python scripts/09c_v3_pages.py            # 生成权威页清单
.venv/bin/python scripts/09g_extract_page_tags.py   # VLM 标注（~90 分钟）
```

### 启动 MCP Server（与 Claude Code 集成）

```bash
# .mcp.json 已配置，启动 Claude Code 即可
# AI 自动获得 7 个工具操作知识库
```

---

## 📁 项目结构

```
SlideForge/
├── 01_PPT源文件/              # 原始 .pptx（可选，跑完可删）
├── 02_PDF中间件/              # 转换后的 .pdf（可选，已不需要）
├── scripts/                   # 管线脚本
│   ├── 00_extract_ppt_dates.py
│   ├── 01b_render_all.py
│   ├── 09b_v3_dedup.py       # 去重
│   ├── 09g_extract_page_tags.py  # VLM 标注
│   ├── 10_csv_mcp_server.py  # MCP Server
│   └── legacy/               # 废弃脚本（存档）
├── output/                    # 🔥 核心输出
│   ├── page_tags.json        # 2,821 张页面的标签
│   ├── remaining_pages_v3_no_covers.csv
│   ├── images/               # 8,886 张 PNG 渲染图
│   ├── synonyms.json         # 同义词字典
│   └── dedup_gallery_v4.html # 可视化画廊
├── deploy/skill/              # Claude Skill 包（OpenClaw 部署）
│   ├── pdf_vector/
│   │   ├── search.py         # v2.0 语义搜索引擎
│   │   ├── query_rewriter.py # LLM 查询改写
│   │   ├── cli.py            # CLI 工具
│   │   └── ...
│   └── SKILL.md
├── .mcp.json                  # MCP Server 配置
├── run_pipeline.sh
└── README.md
```

---

## 🔧 使用示例

### 1. CLI 搜索

```bash
# 基本搜索（OR 匹配，智能排序）
pdf-vector search "数垚科技 AI 临床试验"

# AND 模式（必须全部匹配）
pdf-vector search "GCP 伦理" --match and

# 调整时间衰减（0=无，2=中等，3=陡）
pdf-vector search "临床试验" --recency-weight 3

# 列出所有 PPT
pdf-vector list --keyword "GCP" --limit 20

# 按主题搜索
pdf-vector search-topic "数垚科技"

# 按图表类型搜索
pdf-vector search-chart "流程图"

# 拼合页面
pdf-vector merge "PPT1|1,PPT2|5,PPT3|10" --output "新汇报.pdf"
```

### 2. Python API

```python
from pdf_vector.search import search_by_keyword_v2
from pdf_vector.merge import merge_presentation

# 搜索
results = search_by_keyword_v2(
    "数垚科技 AI 临床试验",
    limit=10,
    recency_weight=2
)

# 查看结果
for hit in results:
    print(f"{hit.source_file} | 页 {hit.page_num}")
    print(f"  得分: {hit.search_score:.2f}")
    print(f"  摘要: {hit.summary}")
    
# 拼合
merge_presentation(
    keys=["PPT1|1", "PPT2|5"],
    output_name="新汇报.pdf"
)
```

### 3. MCP Server (AI Agent)

在 Claude Code 中：

```
User: "帮我做一份关于数垚科技的智能化临床试验解决方案的 PPT"

Claude Agent:
  → 调用 list_ppts()
  → 调用 search_by_keyword("数垚科技 智能化 临床试验")
  → 读取图片，筛选 10 张最合适的页面
  → 调用 merge_presentation([...], "数垚智能化方案.pdf")
  → 输出 PDF 到 output/merged/
```

---

## 📊 性能指标

### 搜索性能

| 指标 | v1.0（旧版） | v2.0（当前） |
|------|-------------|-------------|
| 召回率 | 低（AND 强制） | 高（OR 默认） |
| 精准度 | 中（字面匹配） | 高（语义匹配） |
| 排序 | 无（插入顺序） | 智能（分层加权） |
| 同义词 | 无 | 30+ 组 |
| 平均响应时间 | <100ms | <150ms |

### 成本估算

| 操作 | 费用 |
|------|------|
| OCR 文字提取 | 免费（PyMuPDF + EasyOCR） |
| VLM 标注（2,821 张） | ¥5-15（阿里百炼） |
| 搜索查询 | 免费（本地） |
| PDF 拼合 | 免费（本地） |

---

## 🎓 技术架构

### 管线流程

```
原始 PPT (659份)
  ↓
PDF 转换 → 11,855 张页面
  ↓
MD5 + pHash 去重 → 8,886 张唯一图片
  ↓
封面封底过滤 → 2,821 张权威页
  ↓
VLM 多维标注 → page_tags.json
  ↓
语义搜索引擎 + MCP Server
  ↓
AI Agent 自动组合 PPT
```

### 核心技术栈

**数据处理**：
- PyMuPDF - PDF 渲染和文字提取
- ImageHash - pHash 视觉相似度
- Pillow - 图片处理

**AI/ML**：
- 阿里百炼 qwen3.5-35b-a3b - VLM 多模态标注
- OpenAI SDK - LLM 查询改写（可选）

**搜索引擎**：
- 自研分层语义匹配算法
- 同义词扩展 + 时间衰减

**Agent 集成**：
- MCP (Model Context Protocol)
- Claude Code / OpenClaw 支持

---

## 🛠️ 高级功能

### 1. 同义词字典管理

编辑 `output/synonyms.json`：

```json
{
  "GCP": ["药物临床试验质量管理规范", "GCP机构"],
  "EDC": ["电子数据采集", "数据采集系统"],
  "数垚": ["数垚科技", "数垚医疗"]
}
```

无需重启，立即生效。

### 2. 增量更新

添加新 PPT：

```bash
# 1. 将新的 .pptx 放入 01_PPT源文件/
# 2. 将对应的 .pdf 放入 02_PDF中间件/
# 3. 运行增量管线
.venv/bin/python scripts/00_extract_ppt_dates.py
.venv/bin/python scripts/01b_render_all.py  # 只渲染新 PDF
.venv/bin/python scripts/09b_v3_dedup.py     # 增量去重
.venv/bin/python scripts/09g_extract_page_tags.py  # 只标注新页
```

### 3. 部署为 Claude Skill（OpenClaw）

```bash
# 1. 打包 skill
cd deploy/skill
tar -czf pdf_vector_skill.tar.gz .

# 2. 上传到 VPS
scp pdf_vector_skill.tar.gz user@vps:/home/user/

# 3. 安装
ssh user@vps
cd ~/pdf_vector
tar -xzf pdf_vector_skill.tar.gz
source .venv/bin/activate
pip install -e .

# 4. 配置 OpenClaw
cp SKILL.md ~/.openclaw/skills/pdf-vector/SKILL.md
export PDF_VECTOR_DATA=~/pdf_vector_data
```

详见 [部署指南](deploy/PDF_VECTOR_V2_DEPLOYMENT_REPORT.md)

---

## 📚 文档

- [搜索引擎 v2.0 使用指南](deploy/skill/SEARCH_V2_GUIDE.md)
- [部署报告](deploy/PDF_VECTOR_V2_DEPLOYMENT_REPORT.md)
- [改进方案对比](deploy/search-improvement-proposal.md)
- [原始需求分析](deploy/pdf-vector-search-design-2026-06-14.md)

---

## 🤝 贡献

欢迎提交 Issue 和 Pull Request！

### 开发指南

```bash
# 安装开发依赖
uv sync --all-extras

# 运行测试
pytest

# 代码格式化
ruff format .
```

---

## 📝 License

MIT License - 详见 [LICENSE](LICENSE) 文件

---

## 🙏 致谢

- 阿里百炼（DashScope）- VLM 标注
- Anthropic Claude - AI Agent 集成
- PyMuPDF - PDF 处理
- OpenClaw - Agent 平台

---

## 📮 联系方式

- Issues: [GitHub Issues](https://github.com/yourusername/slideforge/issues)
- Email: your.email@example.com

---

**Built with ❤️ for Clinical Trial Professionals**
