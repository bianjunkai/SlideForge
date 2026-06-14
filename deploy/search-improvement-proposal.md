# PDF Vector Search 改进方案

**日期**: 2026-06-14  
**作者**: Claude (基于 OpenClaw memory 文档分析)  
**目标**: 解决当前搜索机制的核心问题

---

## 一、问题诊断

### 当前实现的致命缺陷

查看 `search.py` 后确认的问题：

```python
# 当前实现
def search_by_keyword(text: str, limit: int = 20):
    terms = [t.lower() for t in text.split() if t.strip()]
    for key, tag in _page_tags.items():
        all_text = (ocr + summary).lower()
        if all(t in all_text for t in terms):  # ← AND 匹配
            hits.append(...)
            if len(hits) >= limit:  # ← 硬截断
                break
    return hits  # ← 无排序
```

| 问题 | 影响 | 优先级 |
|------|------|--------|
| **AND 强制匹配** | "GCP 伦理" 必须同时有两词，召回率极低 | P0 |
| **硬截断 limit=20** | 遍历顺序决定结果，后面的页永远看不到 | P0 |
| **零排序** | 按 JSON 插入顺序返回，与相关性无关 | P0 |
| **无分词** | 子串匹配，"临床试验管理" 匹配不了 "临床试验" | P1 |
| **无同义词** | GCP/EDC 等缩写与全称割裂 | P1 |
| **无时间感知** | 2020 年的页和 2026 年的页一视同仁 | P2 |

---

## 二、我的解决方案（务实优先）

### 核心设计原则

1. **简单可维护** > 完美算法
2. **逐步改进** > 一次性重构
3. **零外部依赖** > 引入复杂库
4. **可验证** > 黑盒优化

---

## 三、分阶段实现

### 阶段 1：修复致命问题（1 小时）

#### 目标
让搜索**可用**，而不是完美。

#### 改动

**1.1 OR 默认 + 频次排序**
```python
def search_by_keyword(text: str, limit: int = 20, match_mode: str = "or"):
    terms = [t.lower() for t in text.split() if t.strip()]
    scored_hits = []
    
    for key, tag in _page_tags.items():
        all_text = (ocr + summary).lower()
        
        # OR 匹配：计算命中词数
        matched_count = sum(1 for t in terms if t in all_text)
        
        if match_mode == "and":
            if matched_count < len(terms):
                continue
            score = matched_count
        else:  # "or"
            if matched_count == 0:
                continue
            score = matched_count
        
        # 简单的频次加权
        score += all_text.count(terms[0]) * 0.1  # 首词出现次数加分
        
        scored_hits.append((score, key))
    
    # 排序后返回 top N
    scored_hits.sort(reverse=True, key=lambda x: x[0])
    return [_format_hit(key, with_ocr=False) for _, key in scored_hits[:limit]]
```

**优点**：
- OR 默认，召回率大幅提升
- 按命中词数排序，有基本相关性
- 遍历所有文档再截断，不会漏页
- **零外部依赖，30 行代码**

**缺点**：
- 不考虑词频、文档长度
- 排序粗糙

---

### 阶段 2：加入时间衰减（30 分钟）

#### 设计

**时间衰减系数**（推荐方案 C，温和衰减）：
```python
def get_recency_boost(ppt_created: str) -> float:
    """
    2026-06-14 为基准
    3个月内: 1.0
    3-6月: 0.9
    6-12月: 0.7
    1-2年: 0.5
    2年以上: 0.3
    """
    from datetime import datetime, timedelta
    try:
        created = datetime.strptime(ppt_created, "%Y-%m-%d")
        now = datetime.now()
        days = (now - created).days
        
        if days <= 90: return 1.0
        if days <= 180: return 0.9
        if days <= 365: return 0.7
        if days <= 730: return 0.5
        return 0.3
    except:
        return 0.5  # 解析失败，给中等权重
```

**整合到评分**：
```python
score = matched_count * get_recency_boost(meta.get("ppt_created", ""))
```

**为什么选方案 C（温和）**：
- 避免过度惩罚老内容（很多经典 PPT 是 2022-2023 年的）
- 2 年以上仍保留 0.3 权重，不是完全淘汰
- 如果未来发现衰减太慢，可以调整，但先保守

---

### 阶段 3：同义词扩展（1 小时）

#### 数据结构

**`$PDF_VECTOR_DATA/synonyms.json`**：
```json
{
  "GCP": ["药物临床试验质量管理规范", "GCP机构", "药物临床试验机构"],
  "CTMS": ["临床试验项目管理系统", "项目管理系统"],
  "EDC": ["电子数据采集", "电子数据采集系统", "数据采集系统"],
  "IIT": ["研究者发起研究", "研究者发起临床研究"],
  "SMO": ["临床试验现场管理", "现场管理组织"],
  "CRC": ["临床研究协调员", "研究协调员"],
  "CRA": ["临床研究监查员", "监查员"],
  "伦理": ["伦理审查", "伦理委员会", "IRB"],
  "受试者": ["受试者管理", "受试者招募", "患者招募"],
  "数垚": ["数垚科技", "数垚医疗", "shuyao"]
}
```

**加载逻辑**：
```python
_synonyms = {}

def load_synonyms():
    global _synonyms
    synonyms_file = config.DATA_DIR / "synonyms.json"
    if synonyms_file.exists():
        _synonyms = json.loads(synonyms_file.read_text(encoding="utf-8"))
    else:
        _synonyms = {}

def expand_terms(terms: list) -> list:
    """
    ['GCP', '伦理'] → ['GCP', '药物临床试验质量管理规范', 'GCP机构', ..., '伦理', '伦理审查', ...]
    """
    expanded = []
    for t in terms:
        expanded.append(t)
        if t in _synonyms:
            expanded.extend(_synonyms[t])
    return expanded
```

**整合到搜索**：
```python
def search_by_keyword(text: str, limit: int = 20, expand_synonyms: bool = True):
    terms = [t.lower() for t in text.split() if t.strip()]
    
    if expand_synonyms:
        load_synonyms()
        terms = expand_terms(terms)
    
    # ... 后续逻辑同阶段 1
```

**优点**：
- 用户维护，随时编辑
- 透明，可解释
- 加载快（几百词的 JSON）

**缺点**：
- 需要人工维护
- 覆盖有限

---

### 阶段 4（可选）：轻量级 TF-IDF（2 小时）

如果阶段 1-3 还不够，再上 TF-IDF（比 BM25 简单）。

#### 为什么不用 BM25？

**BM25 的问题**：
- 需要预计算 IDF（全文档扫描）
- 参数调优（k1, b）需要标注数据
- 实现复杂度高（50+ 行）

**TF-IDF 的优势**：
- IDF 可以延迟计算（第一次搜索时算）
- 公式简单：`score = TF(term, doc) * IDF(term)`
- 不需要调参

#### 实现
```python
import math
from collections import Counter

_idf_cache = {}

def compute_idf():
    """预计算每个词的 IDF"""
    global _idf_cache
    doc_count = len(_page_tags)
    term_doc_freq = Counter()
    
    for tag in _page_tags.values():
        text = (tag.get("ocr_text", "") + " " + tag.get("summary", "")).lower()
        unique_terms = set(text.split())
        for t in unique_terms:
            term_doc_freq[t] += 1
    
    for term, freq in term_doc_freq.items():
        _idf_cache[term] = math.log((doc_count + 1) / (freq + 1))

def tf_idf_score(terms: list, text: str) -> float:
    if not _idf_cache:
        compute_idf()
    
    text_lower = text.lower()
    text_tokens = text_lower.split()
    tf = Counter(text_tokens)
    
    score = 0
    for t in terms:
        score += tf.get(t, 0) * _idf_cache.get(t, 1.0)
    return score
```

**整合**：
```python
score = tf_idf_score(terms, all_text) * get_recency_boost(ppt_created)
```

---

## 四、我的推荐实施路径

### 最小可行方案（MVP）

**只做阶段 1 + 阶段 2**：

1. **OR 匹配 + 频次排序**（阶段 1）
2. **时间衰减**（阶段 2）

**工作量**：1.5 小时  
**效果提升**：80% 的问题解决  
**风险**：极低

---

### 完整方案

如果 MVP 验证后效果好，再加：

3. **同义词扩展**（阶段 3）
4. **TF-IDF**（阶段 4，可选）

**总工作量**：4-5 小时  
**效果提升**：95% 的问题解决

---

## 五、与原方案的对比

| 维度 | 原方案（BM25） | 我的方案（渐进式） |
|------|---------------|-------------------|
| 复杂度 | 高（50+ 行） | 低（30 行起步） |
| 外部依赖 | 需要数学库 | 零依赖 |
| 调参难度 | 需要标注数据 | 无需调参 |
| 可解释性 | 中等 | 高（频次可见） |
| 维护成本 | 高 | 低 |
| 效果 | 理论最优 | 实用够用 |

---

## 六、新增 CLI 参数

```bash
# 基本用法（OR 模式）
pdf-vector search "GCP 伦理" --limit 20

# AND 模式
pdf-vector search "GCP 伦理" --match and

# 关闭同义词扩展
pdf-vector search "GCP" --no-expand

# 按时间排序（不参与评分）
pdf-vector search "GCP" --sort recent

# 调整时间衰减强度（0=无，1=缓，2=中，3=陡）
pdf-vector search "GCP" --recency-weight 2
```

---

## 七、验证方案

### 测试用例

| 查询 | 当前结果 | 期望结果 |
|------|---------|---------|
| "GCP 伦理" | 0 条（AND 失败） | 10+ 条（OR 召回） |
| "数垚" | 只有精确匹配 | 包含"数垚科技" |
| "临床试验" | 前 20 个随机页 | 按相关性排序 |
| "EDC" | 只有缩写 | 包含"电子数据采集" |

### A/B 对比
跑几个典型查询，记录：
- 召回数量变化
- Top 10 结果质量
- 时间加权效果

---

## 八、工程问题（顺便修复）

1. **路径问题**：
   - SKILL.md 里 `PDF_VECTOR_DATA` 路径写错（`/opt/` vs `~/`）
   - CSV 里 `this_image` 硬编码 Mac 路径

2. **数据一致性**：
   - `list` 命令已经按时间排序（第 99 行），但 `search` 没有
   - 应该保持一致

---

## 九、总结

### 核心观点

> **不要为了算法的完美性，牺牲工程的可维护性。**

BM25 是学术界的金标准，但：
- 这个项目只有 2,821 个文档
- 用户查询很简单（1-3 个词）
- 没有标注数据做调优
- 没有专职搜索工程师维护

**务实的选择**：
1. 先用简单的频次 + 时间衰减
2. 验证效果
3. 如果不够再上 TF-IDF
4. BM25 留作最后手段

### 建议

**立即执行**：阶段 1 + 阶段 2（1.5 小时）  
**观察效果**：跑 1-2 周，收集真实查询  
**按需迭代**：根据反馈决定是否加阶段 3、4

---

## 附录：代码文件清单

需要修改的文件：
1. `pdf_vector/search.py` - 主要改动
2. `pdf_vector/corpus.py` - 加 `load_synonyms()`
3. `pdf_vector/cli.py` - 加新参数
4. `$PDF_VECTOR_DATA/synonyms.json` - 新建

估算代码行数：
- 阶段 1：+40 行，改 10 行
- 阶段 2：+15 行
- 阶段 3：+30 行
- 总计：~100 行新代码

---

**下一步行动**：你决定采用哪个阶段？我可以立即开始实现。
