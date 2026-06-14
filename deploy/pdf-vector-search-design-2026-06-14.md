# PDF Vector Skill — 搜索机制改造方案

**日期**: 2026-06-14
**触发任务**: 给药企做"数垚科技临床试验数字化产品"PPT
**参与方**: 恺 + 悟空

---

## 1. 当前 skill 能力盘点

### 数据规模
- 2,821 张权威单页（去重 + 去封面封底）
- 503 个源 PPT,涵盖 GCP / 临床试验 / 医院信息化 / 数垚科技方案等
- 每页带 VLM 标签:`ocr_text` / `summary` / `topics` / `chart_type`

### CLI 命令
| 命令 | 用途 |
|------|------|
| `pdf-vector list [--keyword K] [--limit N]` | 列 PPT 清单 |
| `pdf-vector search TEXT [--limit N]` | 关键词(在 OCR 文字) |
| `pdf-vector search-topic TOPIC [--limit N]` | 主题 |
| `pdf-vector search-chart CHART_TYPE [--limit N]` | 图表 |
| `pdf-vector search-combined --kw K --topic T --chart C` | 三条件 |
| `pdf-vector detail SOURCE PAGE` | 单页完整信息 |
| `pdf-vector merge "src1|1,src2|2" --output X.pdf` | 拼合 |

### 数据落点(本次确认)
- `$PDF_VECTOR_DATA` 实际位置:`/home/ubuntu/pdf_vector_data/`(SKILL.md 写的是 `/opt/pdf_vector/data`,错的)
- CSV `remaining_pages_v3_no_covers.csv` 里 `this_image` 列写死的是 Mac 路径(`/Users/bianjunkai/...`),merge 跑不动。已用 `sed` 替换成本地路径,留了 `.bak`
- 这是历史遗留(在 Mac 上做过入库),管线跑在 VPS 上时没自动改

---

## 2. 当前 search 实现的问题

代码:`/home/ubuntu/pdf_vector/pdf_vector/search.py` 的 `search_by_keyword()`

```python
def search_by_keyword(text, limit=20):
    terms = [t.lower() for t in text.split() if t.strip()]
    hits = []
    for key, tag in _page_tags.items():
        ocr = (tag.get("ocr_text") or "").lower()
        summary = (tag.get("summary") or "").lower()
        all_text = ocr + " " + summary
        if all(t in all_text for t in terms):  # ← AND 匹配
            hits.append(_format_hit(...))
            if len(hits) >= limit:  # ← limit=20 硬截断
                break
    return hits
```

### 核心问题

| 问题 | 后果 | 严重度 |
|------|------|--------|
| **AND 匹配** | "GCP 伦理" 命中不了只有 "GCP" 或只有 "伦理" 的页 | 高 |
| **无排序** | 命中按 `page_tags.json` 的插入顺序(等于入库顺序),跟时间/相关性无关 | 高 |
| **`limit=20` 硬截断** | 后面相关页直接被砍掉,没机会被看到 | 高 |
| **不分词/不模糊** | "电子数据采集" 命中不了 "EDC";"病历" 命中不了 "电子病历" | 高 |
| **不搜 source_file / topics** | "产品介绍" 这种元描述不会命中(OCR 里没这词) | 中 |
| **无同义词映射** | GCP ≈ 药物临床试验机构、CTMS ≈ 项目管理系统、EDC ≈ 电子数据采集——不互通 | 高 |
| **无时间加权** | 老的 5 份相关 PPT 会淹没 1 份 2026 年的相关 PPT | 中 |

---

## 3. 恺的偏好(本次讨论确认)

### 明确同意
- ✅ **BM25 排序**(恺问 BM25 是什么,解释后同意)
- ✅ **同义词扩展**
- ✅ **时间加权**(越新越高权重,不是简单排序,是评分加成)
- ✅ **改写查询**(用户自然语言 → 拆词 → 去停用词 → 独立打分)

### 明确否决
- ❌ **文件名匹配**(搜 source_file)——"极容易出错"
- ❌ **AND 默认**(会加大匹配量但精准度下降)——所以默认应该是 OR
- ❌ **LLM 做同义词扩展**——成本/延迟/不可控,回到字典方案

### 偏好
- "越新的 PPT 越高权重"——**加权**不是**排序**(避免老精准页被新勉强页挤掉)

---

## 4. 最终方案(经讨论确定)

### 评分公式
```
final_score = BM25_score × 时间衰减系数 × 同义词扩展命中加成
```

### 各部分细节

#### 4.1 BM25 打分
- 对每页的 `ocr_text + summary` 拼起来的文本打分
- **不搜 `source_file` / `topics` / `chart_type` 字段**(这些只做 filter)
- 公式参数:`k1=1.5, b=0.75`(经典值)
- **自己写 30 行实现**,不引第三方库(避免 venv 装包)

为什么适合:
- PPT 单页 OCR 长度差很大(50~1500 字),不做长度归一化会被长页霸榜
- 稀有词("数垚" 比 "数字化")得分更高
- 先打分全部文档再返回 top N,不会像现在 `limit=20` 截断那样漏命中

#### 4.2 时间衰减
具体数值待定,候选:
- 方案 A:6 个月内 1.0, 6-12 月 0.8, 1-2 年 0.5, 2 年以上 0.3
- 方案 B(更陡):1 年内 1.0, 1-2 年 0.6, 2-3 年 0.3, 3 年以上 0.1
- 方案 C(更缓):3 个月内 1.0, 3-6 月 0.9, 6-12 月 0.7, 1-2 年 0.5, 2 年以上 0.3

恺未确定,需要他自己选。

#### 4.3 同义词字典
放位置:**`$PDF_VECTOR_DATA/synonyms.json`**(跟 corpus 放一起,方便离线编辑)

**结构(草案)**:
```json
{
  "GCP": {
    "type": "synonym",
    "terms": ["药物临床试验质量管理规范", "药物临床试验机构", "GCP机构"]
  },
  "CTMS": {
    "type": "abbreviation",
    "terms": ["临床试验项目管理系统", "项目管理系统"]
  },
  "EDC": {
    "type": "abbreviation",
    "terms": ["电子数据采集", "电子数据采集系统", "电子数据采集工具"]
  },
  "IIT": {
    "type": "abbreviation",
    "terms": ["研究者发起研究", "研究者发起临床研究"]
  },
  "BE": {
    "type": "abbreviation",
    "terms": ["生物等效性", "BE试验"]
  },
  "I期": {
    "type": "abbreviation",
    "terms": ["I期临床试验", "BE/I期", "早期临床试验"]
  },
  "ARO": {
    "type": "abbreviation",
    "terms": ["学术研究组织", "学术临床研究组织"]
  },
  "SMO": {
    "type": "abbreviation",
    "terms": ["临床试验现场管理", "现场管理组织", "数字化SMO"]
  },
  "CRC": {
    "type": "abbreviation",
    "terms": ["临床研究协调员", "研究协调员"]
  },
  "CRA": {
    "type": "abbreviation",
    "terms": ["临床研究监查员", "监查员"]
  },
  "伦理": {
    "type": "synonym",
    "terms": ["伦理审查", "伦理委员会", "伦理管理", "IRB"]
  },
  "电子病历": {
    "type": "synonym",
    "terms": ["EMR", "研究病历", "临床试验电子病历"]
  },
  "受试者": {
    "type": "synonym",
    "terms": ["受试者管理", "受试者招募", "患者招募"]
  },
  "样本": {
    "type": "synonym",
    "terms": ["样本管理", "样本采集", "生物样本"]
  }
}
```

**类型 → 权重**:
- `synonym`(同义):命中加成 1.0
- `abbreviation`(缩写/全称):命中加成 0.8
- `related`(弱相关):命中加成 0.5

字典**不锁死**,运行时加载,改了立即生效。

#### 4.4 查询改写
- 拆词:按空格 / 中文标点分
- 去停用词:加载一份中文停用词表(的、了、是、一、用、在、和、与、等、于、上、下……50 个左右)
- 拆完后每个非停用词独立打分
- **OR 求和**(默认),AND 通过 `--match and` 触发
- 命名实体加权(比如"数垚"作为公司名识别后 ×1.5)——**这步先不做,后续再说**

#### 4.5 CLI 新增参数
- `--sort {relevance|recent}`:默认 `relevance`;`recent` 时强制按时间倒序(不参与打分)
- `--match {or|and}`:默认 `or`
- `--no-expand`:关闭同义词扩展
- `--recency-weight 0/1/2/3`:不同档位(0=无衰减, 1=缓, 2=中, 3=陡)

---

## 5. 不在本期范围

- **不重写 list / detail / merge / topic / chart-type**
- **不重写 pipeline**(09g 那套)
- **不做 LLM 改写查询 / LLM 重排序**
- **不重做 SKILL.md 文档**
- **不解决 CSV 里 Mac 路径的根因**(只是 sed 替换临时解决)

---

## 6. 工作量估计

1. 写 `synonyms.json`(上面草案)+ 停用词表
2. 改 `corpus.py` 加 `load_synonyms()`
3. 重写 `search_by_keyword` 用 BM25 + 时间衰减 + 同义词
4. 改 `cli.py` 加新参数
5. 写单测:对比新旧 search 在几个典型 query 上的 top 10

**估时:2-3 小时**

---

## 7. 待恺确认

1. **时间衰减的档位**选 A/B/C 哪一个?
2. **是否同意 synonyms.json 初版词表**?要加哪些词?
3. **AND/OR 默认值**用 OR 同意吗?
4. **是否同意自己写 BM25**(不引第三方)?

---

## 8. 顺便记下的工程问题(本次发现)

- `PDF_VECTOR_DATA` 真实路径不是 SKILL.md 写的 `/opt/pdf_vector/data`,要更新 SKILL.md
- CSV 里 `this_image` 是 Mac 硬编码路径,merge 在 VPS 跑不通——`sed` 临时修了,根因是管线在 Mac 上跑过
- 缺一个 `list` 按时间倒序的默认排序(目前是插入顺序)
- 没有"按 PPT 类型" / "按 summary 搜"的能力

这些不在本期范围,但值得后续清理。
