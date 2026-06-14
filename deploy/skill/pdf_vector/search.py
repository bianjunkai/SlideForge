"""改进的搜索引擎 — 分层语义匹配 + LLM 查询改写"""
import logging
from datetime import datetime
from typing import Optional

from .corpus import _format_hit, load
from . import corpus
from .query_rewriter import rewrite_query, expand_synonyms

log = logging.getLogger("pdf-vector-skill")


def search_by_keyword_v2(
    text: str,
    limit: int = 20,
    match_mode: str = "or",
    use_llm: bool = True,
    recency_weight: int = 2
) -> list:
    """
    改进的关键词搜索（分层语义匹配）

    Args:
        text: 用户查询（自然语言或关键词）
        limit: 返回结果数量
        match_mode: 'or' 或 'and'
        use_llm: 是否使用 LLM 改写查询
        recency_weight: 时间衰减强度 (0=无, 1=缓, 2=中, 3=陡)

    Returns:
        排序后的搜索结果列表
    """
    load()

    # 步骤 1: 查询改写（如果启用 LLM）
    if use_llm:
        query_struct = rewrite_query(text)
        keywords = query_struct.get("keywords", [])
        must_have_topics = query_struct.get("must_have_topics", [])
        exclude_topics = query_struct.get("exclude_topics", [])
        prefer_chart_types = query_struct.get("prefer_chart_types", [])
    else:
        keywords = [t.strip() for t in text.split() if t.strip()]
        must_have_topics = []
        exclude_topics = []
        prefer_chart_types = []

    # 步骤 2: 同义词扩展
    expanded_keywords = expand_synonyms(keywords)
    log.info(f"原始关键词: {keywords}")
    log.info(f"扩展后: {expanded_keywords}")

    # 步骤 3: 分层搜索
    scored_results = []

    for key, tag in corpus._page_tags.items():
        meta = corpus._page_meta.get(key, {})

        # 获取字段
        summary = (tag.get("summary") or "").lower()
        topics = [str(t).lower() for t in tag.get("topics", [])]
        ocr = (tag.get("ocr_text") or "").lower()
        chart_type = tag.get("chart_type", "")

        # 检查排除条件
        if exclude_topics:
            should_exclude = False
            for exc in exclude_topics:
                exc_lower = exc.lower()
                if exc_lower in summary or any(exc_lower in tp for tp in topics):
                    should_exclude = True
                    break
            if should_exclude:
                continue

        # 检查必须包含的主题
        if must_have_topics:
            has_required = False
            for req in must_have_topics:
                req_lower = req.lower()
                if req_lower in summary or any(req_lower in tp for tp in topics):
                    has_required = True
                    break
            if not has_required:
                continue

        # 计算分层得分
        summary_score = _calculate_match_score(expanded_keywords, summary, match_mode)
        topics_score = _calculate_match_score(expanded_keywords, " ".join(topics), match_mode)
        ocr_score = _calculate_match_score(expanded_keywords, ocr, match_mode)

        # 加权求和（Summary 权重最高）
        weighted_score = (
            summary_score * 3.0 +
            topics_score * 2.0 +
            ocr_score * 1.0
        )

        # 图表类型加分
        if prefer_chart_types and chart_type in prefer_chart_types:
            weighted_score *= 1.2

        # 至少有一些匹配才加入结果
        if weighted_score > 0:
            # 时间衰减
            recency_boost = _get_recency_boost(
                meta.get("ppt_created", ""),
                weight_level=recency_weight
            )

            final_score = weighted_score * recency_boost

            scored_results.append({
                "score": final_score,
                "key": key,
                "breakdown": {
                    "summary_score": summary_score,
                    "topics_score": topics_score,
                    "ocr_score": ocr_score,
                    "recency_boost": recency_boost,
                }
            })

    # 排序并返回
    scored_results.sort(key=lambda x: x["score"], reverse=True)

    results = []
    for item in scored_results[:limit]:
        hit = _format_hit(item["key"], with_ocr=False)
        # 附加得分信息（便于调试）
        hit.search_score = item["score"]
        hit.score_breakdown = item["breakdown"]
        results.append(hit)

    log.info(f"搜索 '{text}' 返回 {len(results)} 个结果")
    return results


def _calculate_match_score(keywords: list, text: str, match_mode: str = "or") -> float:
    """
    计算关键词在文本中的匹配得分

    Args:
        keywords: 关键词列表
        text: 待匹配文本
        match_mode: 'or' 或 'and'

    Returns:
        匹配得分
    """
    if not keywords or not text:
        return 0.0

    text_lower = text.lower()
    matched_count = 0
    frequency_score = 0.0

    for kw in keywords:
        kw_lower = kw.lower()
        if kw_lower in text_lower:
            matched_count += 1
            # 词频加分（但上限为3次，避免刷分）
            freq = min(text_lower.count(kw_lower), 3)
            frequency_score += freq * 0.3

    # AND 模式：必须全部匹配
    if match_mode == "and":
        if matched_count < len(keywords):
            return 0.0

    # OR 模式：至少匹配一个
    if matched_count == 0:
        return 0.0

    # 基础分 = 匹配词数，频次分额外加
    base_score = matched_count
    return base_score + frequency_score


def _get_recency_boost(ppt_created: str, weight_level: int = 2) -> float:
    """
    时间衰减系数

    Args:
        ppt_created: PPT创建时间 (YYYY-MM-DD)
        weight_level: 0=无衰减, 1=缓, 2=中, 3=陡

    Returns:
        时间衰减系数 (0.1 ~ 1.0)
    """
    if weight_level == 0:
        return 1.0

    try:
        created = datetime.strptime(ppt_created, "%Y-%m-%d")
        now = datetime.now()
        days = (now - created).days

        # 三种衰减方案
        if weight_level == 1:  # 缓和
            if days <= 180: return 1.0
            if days <= 365: return 0.9
            if days <= 730: return 0.7
            if days <= 1095: return 0.5
            return 0.3

        elif weight_level == 2:  # 中等（推荐）
            if days <= 90: return 1.0
            if days <= 180: return 0.9
            if days <= 365: return 0.7
            if days <= 730: return 0.5
            return 0.3

        else:  # weight_level == 3, 陡峭
            if days <= 90: return 1.0
            if days <= 180: return 0.8
            if days <= 365: return 0.5
            if days <= 730: return 0.3
            return 0.1

    except:
        return 0.5  # 解析失败，给中等权重


# 兼容旧接口
def search_by_keyword(text: str, limit: int = 20) -> list:
    """
    原有接口（保持兼容性）
    现在内部调用 v2 版本
    """
    return search_by_keyword_v2(
        text=text,
        limit=limit,
        match_mode="or",
        use_llm=True,
        recency_weight=2
    )


def search_by_topic(topic: str, limit: int = 20) -> list:
    """按主题标签搜索（保持原逻辑）"""
    load()
    t = topic.lower()
    hits = []
    for key, tag in corpus._page_tags.items():
        topics = [str(x).lower() for x in tag.get("topics", [])]
        if any(t in tp for tp in topics):
            hits.append(_format_hit(key, with_ocr=False))
            if len(hits) >= limit:
                break
    return hits


def search_by_chart_type(chart_type: str, limit: int = 20) -> list:
    """按图表类型搜索（保持原逻辑）"""
    valid = {"流程图", "架构图", "组织架构图", "数据表", "柱状图", "折线图", "饼图",
             "纯文字", "封面", "封底", "示意图", "其他"}
    if chart_type not in valid:
        raise ValueError(f"chart_type 必须是: {sorted(valid)}")
    load()
    hits = []
    for key, tag in corpus._page_tags.items():
        if tag.get("chart_type") == chart_type:
            hits.append(_format_hit(key, with_ocr=False))
            if len(hits) >= limit:
                break
    return hits


def search_combined(keyword: str = "", topic: str = "", chart_type: str = "", limit: int = 20) -> list:
    """
    组合搜索（改用 v2 引擎）

    如果只有 keyword，使用新引擎；
    如果有 topic/chart_type，先过滤再搜索
    """
    load()

    # 如果只有关键词，直接用 v2
    if keyword and not topic and not chart_type:
        return search_by_keyword_v2(keyword, limit=limit)

    # 否则，先按 topic/chart 过滤
    terms = [t.lower() for t in keyword.split() if t.strip()] if keyword else []
    t = topic.lower() if topic else ""
    hits = []

    for key, tag in _page_tags.items():
        # Topic 过滤
        if t:
            topics = [str(x).lower() for x in tag.get("topics", [])]
            if not any(t in tp for tp in topics):
                continue

        # Chart type 过滤
        if chart_type and tag.get("chart_type") != chart_type:
            continue

        # Keyword 匹配（如果有）
        if terms:
            all_text = ((tag.get("ocr_text") or "") + " " + (tag.get("summary") or "")).lower()
            if not all(t_ in all_text for t_ in terms):
                continue

        hits.append(_format_hit(key, with_ocr=False))
        if len(hits) >= limit:
            break

    return hits
