"""CLI 入口 — pdf-vector list / search / detail / merge

JSON 输出,便于 LLM agent 直接解析。
"""
import argparse
import json
import sys

from . import (
    list_ppts,
    get_page_detail,
    search_by_keyword,
    search_by_topic,
    search_by_chart_type,
    search_combined,
    merge_presentation,
)


def _hit_to_dict(h):
    return {
        "key": h.key,
        "source_file": h.source_file,
        "page_num": h.page_num,
        "image_path": h.image_path,
        "summary": h.summary,
        "topics": h.topics,
        "chart_type": h.chart_type,
        "ppt_created": h.ppt_created,
        **({"ocr_text": h.ocr_text} if h.ocr_text else {}),
        **({"matched_text": h.matched_text} if h.matched_text else {}),
    }


def cmd_list(args):
    items = list_ppts(keyword=args.keyword, limit=args.limit)
    print(json.dumps({"count": len(items), "ppts": items}, ensure_ascii=False, indent=2))


def cmd_search(args):
    from .search import search_by_keyword_v2
    hits = search_by_keyword_v2(
        args.text,
        limit=args.limit,
        match_mode=getattr(args, 'match', 'or'),
        use_llm=not getattr(args, 'no_llm', False),
        recency_weight=getattr(args, 'recency_weight', 2)
    )
    results = []
    for h in hits:
        result = _hit_to_dict(h)
        # 添加得分信息（便于调试）
        if hasattr(h, 'search_score'):
            result['search_score'] = round(h.search_score, 2)
        if hasattr(h, 'score_breakdown'):
            result['score_breakdown'] = {
                k: round(v, 2) for k, v in h.score_breakdown.items()
            }
        results.append(result)

    print(json.dumps({
        "query": args.text,
        "count": len(hits),
        "results": results,
    }, ensure_ascii=False, indent=2))


def cmd_search_topic(args):
    hits = search_by_topic(args.topic, limit=args.limit)
    print(json.dumps({
        "topic": args.topic,
        "count": len(hits),
        "results": [_hit_to_dict(h) for h in hits],
    }, ensure_ascii=False, indent=2))


def cmd_search_chart(args):
    hits = search_by_chart_type(args.chart_type, limit=args.limit)
    print(json.dumps({
        "chart_type": args.chart_type,
        "count": len(hits),
        "results": [_hit_to_dict(h) for h in hits],
    }, ensure_ascii=False, indent=2))


def cmd_search_combined(args):
    hits = search_combined(
        keyword=args.keyword, topic=args.topic,
        chart_type=args.chart_type, limit=args.limit,
    )
    print(json.dumps({
        "filters": {
            "keyword": args.keyword, "topic": args.topic, "chart_type": args.chart_type,
        },
        "count": len(hits),
        "results": [_hit_to_dict(h) for h in hits],
    }, ensure_ascii=False, indent=2))


def cmd_detail(args):
    h = get_page_detail(args.source, args.page)
    if h is None:
        print(json.dumps({"error": f"未找到 {args.source}|{args.page}"}, ensure_ascii=False))
        sys.exit(1)
    print(json.dumps(_hit_to_dict(h), ensure_ascii=False, indent=2))


def cmd_merge(args):
    keys = [k.strip() for k in args.slide_keys.split(",") if k.strip()]
    result = merge_presentation(keys, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(prog="pdf-vector", description="PPT 单页知识库检索 + 拼合 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="列出所有源 PPT + 首页 summary")
    p_list.add_argument("--keyword", default="")
    p_list.add_argument("--limit", type=int, default=50)
    p_list.set_defaults(func=cmd_list)

    p_search = sub.add_parser("search", help="智能语义搜索（支持 LLM 查询改写）")
    p_search.add_argument("text", help="自然语言查询或关键词")
    p_search.add_argument("--limit", type=int, default=20, help="返回结果数量")
    p_search.add_argument("--match", choices=["or", "and"], default="or",
                         help="匹配模式：or=任一关键词, and=全部关键词（默认：or）")
    p_search.add_argument("--no-llm", action="store_true",
                         help="禁用 LLM 查询改写，使用简单分词")
    p_search.add_argument("--recency-weight", type=int, choices=[0, 1, 2, 3], default=2,
                         help="时间衰减强度：0=无衰减, 1=缓, 2=中, 3=陡（默认：2）")
    p_search.set_defaults(func=cmd_search)

    p_topic = sub.add_parser("search-topic", help="按主题标签搜索")
    p_topic.add_argument("topic")
    p_topic.add_argument("--limit", type=int, default=20)
    p_topic.set_defaults(func=cmd_search_topic)

    p_chart = sub.add_parser("search-chart", help="按图表类型搜索")
    p_chart.add_argument("chart_type")
    p_chart.add_argument("--limit", type=int, default=20)
    p_chart.set_defaults(func=cmd_search_chart)

    p_comb = sub.add_parser("search-combined", help="keyword + topic + chart 组合")
    p_comb.add_argument("--keyword", default="")
    p_comb.add_argument("--topic", default="")
    p_comb.add_argument("--chart-type", default="")
    p_comb.add_argument("--limit", type=int, default=20)
    p_comb.set_defaults(func=cmd_search_combined)

    p_det = sub.add_parser("detail", help="取单页完整信息(含 ocr_text)")
    p_det.add_argument("source")
    p_det.add_argument("page", type=int)
    p_det.set_defaults(func=cmd_detail)

    p_merge = sub.add_parser("merge", help="合并选中的 slide keys 为新 PDF")
    p_merge.add_argument("slide_keys", help='逗号分隔,形如 "src1:1,src2:2"')
    p_merge.add_argument("--output", required=True, help="输出 PDF 文件名")
    p_merge.set_defaults(func=cmd_merge)

    args = parser.parse_args()
    try:
        args.func(args)
    except (FileNotFoundError, ValueError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
