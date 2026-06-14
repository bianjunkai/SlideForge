# SKILL.md 修正说明

## 问题

Agent 反映：
1. **must_have / exclude 参数缺失** - SKILL.md 说要提取，但 CLI 没有对应参数
2. **search_score 缺少说明** - 返回了得分但没解释含义

## 解决方案

### 1. 简化设计，删除 must_have / exclude

**原因**：
- 这些参数会让 CLI 过于复杂
- Agent 可以通过**多次调用 + 自己过滤**实现相同效果
- 保持 Skill 职责单一：搜索 + 排序

**现在的工作流**：
```
用户: "做数垚科技AI临床试验PPT，不要痛点分析"
  ↓
Agent:
  1. 提取关键词：["数垚科技", "AI", "临床试验"]
  2. 调用：pdf-vector search "数垚科技 AI 临床试验" --limit 20
  3. 读取结果，自己过滤掉包含"痛点分析"的页面
```

### 2. 增加 search_score 说明

**在 SKILL.md 中添加**：

```markdown
#### 搜索结果说明

返回 JSON 包含：
- `search_score`：综合相关性得分（0-30 分，越高越相关）
  - 计算方式：summary匹配×3 + topics匹配×2 + ocr匹配×1，再乘以时间衰减
  - 得分 >15 通常表示高度相关
  - 得分 10-15 表示中等相关
  - 得分 <10 表示弱相关
- `score_breakdown`：得分明细（便于调试）
```

### 3. 更新 CLI 速查表

移除了 `search-combined`，简化为：
- `pdf-vector search` - 主要搜索命令，支持 `--match` 和 `--recency-weight`
- `pdf-vector search-topic` - 按主题精确匹配
- `pdf-vector search-chart` - 按图表类型

## 更新内容

**文件**：`deploy/skill/SKILL.md`

**修改点**：
1. 删除 must_have / exclude 的说明
2. 添加 search_score 计算说明
3. 简化 CLI 速查表
4. 更新工作流示例

**已部署到 VPS**：`~/.openclaw/skills/pdf-vector/SKILL.md`

---

**日期**：2026-06-14  
**状态**：✅ 已修正并部署
