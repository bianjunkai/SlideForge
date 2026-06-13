"""搜索 — keyword / topic / chart_type / combined"""
from .corpus import _format_hit, load


def search_by_keyword(text: str, limit: int = 20) -> list:
    load()
    terms = [t.lower() for t in text.split() if t.strip()]
    hits = []
    if not terms:
        return hits
    for key, tag in __import__("pdf_vector.corpus", fromlist=["_page_tags"])._page_tags.items():
        ocr = (tag.get("ocr_text") or "").lower()
        summary = (tag.get("summary") or "").lower()
        all_text = ocr + " " + summary
        if all(t in all_text for t in terms):
            hit = _format_hit(key, with_ocr=False)
            hit.matched_text = ocr[:200]
            hits.append(hit)
            if len(hits) >= limit:
                break
    return hits


def search_by_topic(topic: str, limit: int = 20) -> list:
    load()
    t = topic.lower()
    hits = []
    for key, tag in __import__("pdf_vector.corpus", fromlist=["_page_tags"])._page_tags.items():
        topics = [str(x).lower() for x in tag.get("topics", [])]
        if any(t in tp for tp in topics):
            hits.append(_format_hit(key, with_ocr=False))
            if len(hits) >= limit:
                break
    return hits


def search_by_chart_type(chart_type: str, limit: int = 20) -> list:
    valid = {"流程图", "架构图", "组织架构图", "数据表", "柱状图", "折线图", "饼图",
             "纯文字", "封面", "封底", "示意图", "其他"}
    if chart_type not in valid:
        raise ValueError(f"chart_type 必须是: {sorted(valid)}")
    load()
    hits = []
    for key, tag in __import__("pdf_vector.corpus", fromlist=["_page_tags"])._page_tags.items():
        if tag.get("chart_type") == chart_type:
            hits.append(_format_hit(key, with_ocr=False))
            if len(hits) >= limit:
                break
    return hits


def search_combined(keyword: str = "", topic: str = "", chart_type: str = "", limit: int = 20) -> list:
    load()
    terms = [t.lower() for t in keyword.split() if t.strip()] if keyword else []
    t = topic.lower() if topic else ""
    hits = []
    for key, tag in __import__("pdf_vector.corpus", fromlist=["_page_tags"])._page_tags.items():
        if t:
            topics = [str(x).lower() for x in tag.get("topics", [])]
            if not any(t in tp for tp in topics):
                continue
        if chart_type and tag.get("chart_type") != chart_type:
            continue
        if terms:
            all_text = ((tag.get("ocr_text") or "") + " " + (tag.get("summary") or "")).lower()
            if not all(t_ in all_text for t_ in terms):
                continue
        hits.append(_format_hit(key, with_ocr=False))
        if len(hits) >= limit:
            break
    return hits
