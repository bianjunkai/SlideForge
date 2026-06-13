# PDF Vector Skill(独立 Claude skill 包)

## 它是什么

把 PDF_Vector 项目的 2,821 张权威单页(100% VLM 标签)封装成一个 Claude skill,供 OpenClaw 等 agent 平台调 CLI 检索 + 拼合 PPT。

**完全独立于 PDF_Vector 仓库主代码**(`scripts/`),不引用、不修改。

## 目录结构

```
deploy/skill/
├── SKILL.md           # Claude skill 描述(YAML frontmatter + agent 工作流)
├── pyproject.toml     # 独立包,entry point = pdf-vector CLI
├── README.md          # 本文件
└── pdf_vector/
    ├── __init__.py
    ├── config.py      # PDF_VECTOR_DATA 路径
    ├── corpus.py      # 加载 page_tags.json + CSV
    ├── search.py      # 4 种搜索
    ├── merge.py       # PNG → PDF 拼合
    └── cli.py         # argparse CLI
```

## 本地开发(在本仓库根目录)

```bash
cd deploy/skill
uv venv && source .venv/bin/activate
uv pip install -e .

# 跑一下(读 PDF_Vector 仓库的 output/)
PDF_VECTOR_DATA=/Users/bianjunkai/Documents/Develop/PDF_Vector/output \
    pdf-vector list --limit 5
```

## 部署到 OpenClaw(VPS)

1. **整个 `deploy/skill/` 目录拷到 VPS**(如 `/opt/pdf_vector/skill/`)
2. **装包**:
   ```bash
   cd /opt/pdf_vector/skill
   uv venv && source .venv/bin/activate
   uv pip install -e .
   ```
3. **配数据目录**(把 `output/{page_tags.json,remaining_pages_v3_no_covers.csv,images/}` 复制到 `/opt/pdf_vector/data/`)
4. **配 OpenClaw**(在 OpenClaw 项目内):
   - 把 `SKILL.md` 拷到 `<openclaw>/.claude/skills/pdf-vector/SKILL.md`
   - agent 启动时会自动加载这个 skill
5. **环境变量**:`export PDF_VECTOR_DATA=/opt/pdf_vector/data`(写到 systemd / .bashrc)

## CLI 示例

```bash
# 列 503 个 PPT,只看 GCP 相关
pdf-vector list --keyword "GCP" --limit 20

# 搜"机构备案"页面
pdf-vector search "机构备案" --limit 10

# 找流程图
pdf-vector search-chart "流程图" --limit 5

# 拿单页详细 OCR 文字
pdf-vector detail "0109汇报PPT" 1

# 拼 3 张为新 PDF
pdf-vector merge "0109汇报PPT|1,数垚科技简介|3,数垚科技介绍|2" \
    --output "我的汇报.pdf"
```

## 与 PDF_Vector 主仓库的关系

| 维度 | PDF_Vector 主仓库 | deploy/skill/ |
|------|-------------------|---------------|
| 角色 | 数据生产 + 主线 MCP | 消费方 CLI(skill) |
| 脚本 | `scripts/00~10` | `pdf_vector/` |
| 跑管线 | 完整 5 步 | 不跑,只读产物 |
| 修改 | 用户改 | **冻结,跟随主仓库** |
| 部署 | Mac / VPS | VPS(skill 消费端) |

**升级时**:主仓库数据有变,只需把 `page_tags.json` / `remaining_pages_v3_no_covers.csv` / `images/` 推送到 VPS 的 `PDF_VECTOR_DATA` 目录即可,`deploy/skill/` 代码不动。
