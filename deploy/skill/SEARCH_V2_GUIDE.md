# PDF Vector Skill - 改进后的搜索功能使用指南

## 改进内容总结

### 核心改进

1. **分层语义匹配**：
   - Summary 权重 × 3.0（VLM 理解的核心语义）
   - Topics 权重 × 2.0（结构化标签）
   - OCR 权重 × 1.0（细节文本）

2. **LLM 查询改写**：
   - 将自然语言转为结构化查询
   - 提取关键词、必须包含/排除的主题
   - 推断偏好的图表类型

3. **同义词扩展**：
   - GCP ↔ 药物临床试验质量管理规范
   - EDC ↔ 电子数据采集系统
   - 数垚 ↔ 数垚科技 / 数垚医疗
   - 等 30+ 组同义词

4. **时间衰减**：
   - 越新的 PPT 权重越高
   - 可调节衰减强度（0/1/2/3）

5. **OR 默认匹配**：
   - 解决原有 AND 强制匹配召回率低的问题

---

## 新增 CLI 参数

### 基本用法

```bash
# 最简单的用法（使用所有默认设置，包括 LLM 改写）
pdf-vector search "数垚科技的AI临床试验解决方案"

# 禁用 LLM（使用简单分词）
pdf-vector search "数垚 临床试验 AI" --no-llm

# AND 匹配模式（必须包含所有关键词）
pdf-vector search "GCP 伦理" --match and

# 调整时间衰减强度
pdf-vector search "临床试验" --recency-weight 3  # 陡峭衰减，更偏好新内容
pdf-vector search "临床试验" --recency-weight 0  # 无衰减，只看相关性
```

### 参数说明

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--limit N` | 20 | 返回结果数量 |
| `--match {or,and}` | or | 匹配模式 |
| `--no-llm` | False | 禁用 LLM 查询改写 |
| `--recency-weight {0,1,2,3}` | 2 | 时间衰减：0=无, 1=缓, 2=中, 3=陡 |

---

## 使用场景对比

### 场景 1：用户自然语言描述

**输入**：
```
"帮我做一份关于数垚科技的智能化临床试验全流程解决方案的PPT，
重点突出AI赋能和降本增效，要有架构图和流程图"
```

**推荐命令**：
```bash
pdf-vector search "数垚科技的智能化临床试验全流程解决方案，AI赋能和降本增效" --limit 10
```

**工作流程**：
1. LLM 理解意图并提取：
   - keywords: ["数垚科技", "智能化", "临床试验", "全流程", "AI赋能", "降本增效"]
   - must_have_topics: ["数垚产品", "AI赋能"]
   - exclude_topics: ["痛点分析", "竞品对比"]
   - prefer_chart_types: ["架构图", "流程图"]

2. 同义词扩展：
   - "数垚" → ["数垚科技", "数垚医疗"]
   - "AI" → ["人工智能", "智能化", "AI赋能"]
   - "降本增效" → ["降低成本", "提高效率"]

3. 分层匹配：
   - 优先匹配 Summary 中的"数垚科技...全流程...AI"
   - 再匹配 Topics 中的相关标签
   - 最后补充 OCR 细节

4. 结果排序：
   - 综合得分 × 时间衰减
   - 有架构图/流程图的页面额外加分 20%

---

### 场景 2：快速关键词搜索

**输入**：快速找 GCP 相关页面

**推荐命令**：
```bash
pdf-vector search "GCP" --no-llm --limit 20
```

**工作流程**：
1. 简单分词：["GCP"]
2. 同义词扩展：["GCP", "药物临床试验质量管理规范", "GCP机构"]
3. 分层匹配
4. 按得分排序

**优点**：
- 无 LLM 调用，速度快
- 仍有同义词扩展和分层匹配

---

### 场景 3：精确匹配

**输入**：必须同时包含"伦理"和"知情同意"

**推荐命令**：
```bash
pdf-vector search "伦理 知情同意" --match and --limit 10
```

**工作流程**：
1. LLM 改写（如果启用）
2. 同义词扩展：
   - "伦理" → ["伦理审查", "伦理委员会", "IRB"]
   - "知情同意" → ["电子知情", "知情同意书", "ICF"]
3. **AND 模式**：必须命中所有扩展后的关键词之一
4. 排序返回

---

## 配置 LLM API

### 方法 1：使用 OpenAI 兼容 API

在 VPS 上设置环境变量：

```bash
# 添加到 ~/.bashrc 或 ~/pdf_vector/setup.sh
export OPENAI_API_KEY="your-api-key"
export OPENAI_BASE_URL="https://api.openai.com/v1"  # 或其他转发服务
export OPENAI_MODEL="gpt-4o-mini"  # 推荐用 mini，便宜快速
```

### 方法 2：使用阿里百炼（DashScope）

修改 `query_rewriter.py` 添加 DashScope 支持（可选）。

### 方法 3：完全不用 LLM

所有命令加 `--no-llm` 参数，或修改默认值：

```python
# pdf_vector/search.py 第 16 行
use_llm: bool = False  # 改为 False
```

---

## 搜索结果解读

### 返回的 JSON 格式

```json
{
  "query": "数垚 AI 临床试验",
  "count": 3,
  "results": [
    {
      "key": "四川省人民医院临床试验一体化平台介绍|10",
      "source_file": "四川省人民医院临床试验一体化平台介绍",
      "page_num": 10,
      "image_path": "/home/ubuntu/pdf_vector_data/images/xxx.png",
      "summary": "该页介绍了数垚科技的五大核心竞争优势...",
      "topics": ["数垚科技", "核心优势", "竞争力"],
      "chart_type": "纯文字",
      "ppt_created": "2024-08-15",
      "search_score": 13.16,
      "score_breakdown": {
        "summary_score": 3.9,
        "topics_score": 1.3,
        "ocr_score": 4.5,
        "recency_boost": 0.9
      }
    }
  ]
}
```

### 得分解读

- **search_score**：最终综合得分（越高越相关）
- **summary_score**：Summary 匹配得分（权重 × 3）
- **topics_score**：Topics 匹配得分（权重 × 2）
- **ocr_score**：OCR 匹配得分（权重 × 1）
- **recency_boost**：时间衰减系数（0.1 ~ 1.0）

---

## 性能对比

### 原有搜索 vs 改进搜索

| 维度 | 原有搜索 | 改进搜索 |
|------|---------|---------|
| 匹配模式 | AND 强制 | OR 默认（可选 AND） |
| 排序 | 无（插入顺序） | 分层加权排序 |
| 同义词 | 无 | 30+ 组 |
| 时间感知 | 无 | 可调节衰减 |
| 语义理解 | 字面匹配 | Summary 优先 |
| LLM 增强 | 无 | 可选 |
| 召回率 | 低 | 高 |
| 精准度 | 中 | 高 |

### 实际测试案例

**查询**：`"数垚 AI 临床试验"`

**原有搜索**：
- 返回 0-2 条结果（AND 匹配失败）
- 无排序，随机顺序

**改进搜索**：
- 返回 10+ 条结果
- 按相关性排序
- Summary 包含"数垚科技...AI...临床试验"的页面排在前面

---

## 同义词字典维护

### 文件位置

```
$PDF_VECTOR_DATA/synonyms.json
```

VPS 上：`/home/ubuntu/pdf_vector_data/synonyms.json`

### 添加新同义词

编辑 JSON 文件：

```json
{
  "新词": ["同义词1", "同义词2", "同义词3"]
}
```

**无需重启**，下次搜索自动生效。

### 常见场景

- 缩写 ↔ 全称：`"EDC": ["电子数据采集", "电子数据采集系统"]`
- 中英文：`"AI": ["人工智能", "智能化"]`
- 公司名：`"数垚": ["数垚科技", "数垚医疗"]`
- 业务术语：`"降本增效": ["降低成本", "提高效率"]`

---

## 部署到 VPS

### 步骤 1：上传新代码

```bash
# 本地打包
cd /Users/bianjunkai/Documents/Develop/PDF_Vector/deploy/skill
tar -czf /tmp/pdf_vector_skill_v2.tar.gz .

# 上传
scp -i ~/.ssh/id_rsa /tmp/pdf_vector_skill_v2.tar.gz ubuntu@101.35.31.184:/tmp/

# VPS 上解压
ssh -i ~/.ssh/id_rsa ubuntu@101.35.31.184
cd ~/pdf_vector
tar -xzf /tmp/pdf_vector_skill_v2.tar.gz
```

### 步骤 2：安装依赖

```bash
cd ~/pdf_vector
source .venv/bin/activate
pip install openai  # 如果使用 LLM 改写
```

### 步骤 3：上传同义词和配置

```bash
# 本地
scp -i ~/.ssh/id_rsa output/synonyms.json ubuntu@101.35.31.184:~/pdf_vector_data/
```

### 步骤 4：配置环境变量

```bash
# VPS 上
echo 'export OPENAI_API_KEY="your-key"' >> ~/.bashrc
echo 'export OPENAI_MODEL="gpt-4o-mini"' >> ~/.bashrc
source ~/.bashrc
```

### 步骤 5：测试

```bash
export PDF_VECTOR_DATA=~/pdf_vector_data
~/pdf_vector/.venv/bin/pdf-vector search "数垚 AI 临床试验" --limit 3
```

---

## 常见问题

### Q1：LLM 改写太慢怎么办？

**A**：使用 `--no-llm` 参数，仍有同义词和分层匹配。

### Q2：搜索结果不准确？

**A**：检查：
1. 同义词字典是否完整
2. 时间衰减是否合理（试试 `--recency-weight 0`）
3. 是否需要 AND 模式（`--match and`）

### Q3：如何调试得分？

**A**：查看返回 JSON 中的 `score_breakdown`，看哪个维度得分低。

### Q4：能否完全关闭时间衰减？

**A**：使用 `--recency-weight 0`

---

## 后续优化方向

1. **向量检索**：引入 embedding 做语义相似度（需要 pgvector 或 FAISS）
2. **用户反馈学习**：记录用户点击的页面，调整权重
3. **多模态搜索**：支持图片示例（"找类似这张图的页面"）
4. **缓存优化**：缓存 LLM 改写结果
5. **A/B 测试**：对比不同权重配置的效果

---

**作者**: Claude  
**日期**: 2026-06-14  
**版本**: v2.0
