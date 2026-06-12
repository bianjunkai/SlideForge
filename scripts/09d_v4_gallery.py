# -*- coding: utf-8 -*-
"""画廊 v4：合并全量 dedup CSV + page_type，过滤封面封底，按 PPT 日期排序。"""

import csv
import json
from collections import defaultdict, Counter
from pathlib import Path

from config import OUTPUT_DIR

DEDUP_CSV = OUTPUT_DIR / "phase9b_v3_dedup.csv"
TAGGED_CSV = OUTPUT_DIR / "remaining_pages_v3_tagged.csv"
PPT_DATES = OUTPUT_DIR / "ppt_dates.json"
OUT_HTML = OUTPUT_DIR / "dedup_gallery_v4.html"


def _img_rel(ap: str) -> str:
    p = Path(ap)
    return f"images/{p.name}" if p.exists() else ""


def main():
    # 1. 加载 page_type 映射（权威页的打标结果）
    page_type: dict[tuple[str, str], str] = {}
    with open(TAGGED_CSV, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            page_type[(r["this_source"], r["this_page"])] = r.get("page_type", "")

    n_cover = sum(1 for v in page_type.values() if v == "封面")
    n_back = sum(1 for v in page_type.values() if v == "封底")
    print(f"封面: {n_cover}  封底: {n_back}")

    # 2. 加载全量 dedup，过滤封面封底
    with open(DEDUP_CSV, encoding="utf-8") as f:
        all_rows = list(csv.DictReader(f))

    # 过滤掉封面封底页
    filtered = []
    for r in all_rows:
        key = (r["this_source"], r["this_page"])
        pt = page_type.get(key, "")
        if pt in ("封面", "封底"):
            # 如果是被标为封面的，剔除（除非它是某个簇的唯一页 → 授权也在该簇内）
            # 直接踢出
            continue
        filtered.append(r)

    print(f"过滤后: {len(filtered)} / {len(all_rows)} 行")

    # 3. 重新算每簇的"内容页"大小
    clusters: dict[str, list[dict]] = defaultdict(list)
    for r in filtered:
        clusters[r["cluster_id"]].append(r)

    rich = [(cid, ms) for cid, ms in clusters.items() if len(ms) > 1]

    def _cluster_date(item):
        _cid, members = item
        auth = next((m for m in members if m["is_authority"] == "True"), members[0])
        return str(auth.get("authority_ppt_created", "1970-01-01"))
    rich.sort(key=lambda kv: _cluster_date(kv), reverse=True)

    cross_clusters = [c for c in rich
                      if len({m["this_source"] for m in c[1]}) >= 2]

    with open(PPT_DATES, encoding="utf-8") as f:
        ppt_dates = json.load(f)

    def get_date(src: str) -> str:
        info = ppt_dates.get(src, {})
        dt = info.get("newest_created_dt", "")[:10]
        return dt if dt else "未知"

    # 4. 渲染
    def render_cards(cluster_list):
        parts = []
        for i, (cid, members) in enumerate(cluster_list, 1):
            auth = next((m for m in members if m["is_authority"] == "True"), members[0])
            dups = [m for m in members if m["is_authority"] != "True"]
            srcs = sorted({m["this_source"] for m in members})
            dates = sorted({get_date(m["this_source"]) for m in members}, reverse=True)
            is_cross = len(srcs) >= 2
            cross_tag = '<span class="tag cross">跨PPT</span>' if is_cross else '<span class="tag same-ppt">同PPT</span>'
            dup_html = "\n".join(
                f'<div class="dup-item"><b>{get_date(d["this_source"])}</b> · {d["this_source"]} · P{d["this_page"]}</div>'
                for d in dups[:12]
            ) if dups else ""

            parts.append(f"""
            <div class="card" data-cross="{1 if is_cross else 0}">
              <div class="thumb-wrap">
                <img class="thumb" loading="lazy" src="{_img_rel(auth['this_image'])}" onerror="this.parentNode.parentNode.style.display='none'">
                <span class="badge">×{len(members)}</span>
                <span class="badge-src">{len(srcs)} 份PPT</span>
                <span class="badge-date">📅 {get_date(auth['this_source'])}</span>
              </div>
              <div class="meta">
                <div class="row1"><span class="rank">#{i}</span>{cross_tag}<span class="filename" title="{auth['this_filename']}">{auth['this_filename']}</span></div>
                <div class="src">权威:<b>{get_date(auth['this_source'])}</b> · {auth['this_source']} · P{auth['this_page']}</div>
                <div class="src" style="font-size:10.5px;opacity:0.7;">日期范围：{dates[-1]} ~ {dates[0]}</div>
                {"<details><summary>查看 "+str(len(dups))+" 张副本</summary><div class=\"dup-grid\">" + dup_html + "</div></details>" if dups else ""}
              </div>
            </div>""")
        return "\n".join(parts)

    src_counts = Counter(r["this_source"] for r in filtered)
    src_list = sorted(src_counts.items(), key=lambda kv: -kv[1])
    src_rows = "\n".join(
        f"<tr><td>{name}</td><td>{cnt}</td><td>{get_date(name)}</td></tr>"
        for name, cnt in src_list
    )

    # 统计
    n_all_rows = len(all_rows)
    n_unique_auth = len({r["this_filename"] for r in all_rows if r["is_authority"] == "True"})

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>去重画廊 v4（已移除封面封底）</title>
<style>
  :root{{--bg:#0f1115;--panel:#161a22;--panel-2:#1d222c;--text:#e6e8eb;--muted:#8b95a3;--border:#2a3140;--accent:#4f9dff;--accent-2:#ff8b3d;--cross:#ff7676;--cover:#e0a800}}
  *{{box-sizing:border-box}}html,body{{margin:0;padding:0;background:var(--bg);color:var(--text);font:14px/1.55 -apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC","Microsoft YaHei",sans-serif}}
  header{{padding:28px 36px 20px;background:var(--panel);border-bottom:1px solid var(--border);position:sticky;top:0;z-index:10}}
  h1{{margin:0 0 6px;font-size:20px;font-weight:600}} .sub{{color:var(--muted);font-size:13px}}
  .stats{{display:flex;gap:22px;margin-top:14px;flex-wrap:wrap}}
  .stat{{background:var(--panel-2);padding:10px 14px;border-radius:6px;border:1px solid var(--border);min-width:110px}}
  .stat .v{{font-size:22px;font-weight:600}}.stat .l{{color:var(--muted);font-size:12px;margin-top:2px}}
  .stat.hl .v{{color:var(--accent)}}.stat.warn .v{{color:var(--accent-2)}}.stat.cover .v{{color:var(--cover)}}
  main{{padding:24px 36px 60px;max-width:1600px;margin:0 auto}}section{{margin-bottom:40px}}
  h2{{font-size:15px;font-weight:600;margin:0 0 14px;border-left:3px solid var(--accent);padding-left:10px}}
  .grid{{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(280px,1fr))}}
  .card{{background:var(--panel);border:1px solid var(--border);border-radius:6px;overflow:hidden;display:flex;flex-direction:column}}
  .thumb-wrap{{position:relative;background:#0a0c10;aspect-ratio:16/9;overflow:hidden}}
  .thumb{{width:100%;height:100%;object-fit:contain;display:block}}
  .badge{{position:absolute;top:6px;right:6px;background:var(--accent-2);color:#fff;font-size:11px;font-weight:600;padding:2px 8px;border-radius:3px}}
  .badge-src{{position:absolute;bottom:6px;left:6px;background:rgba(0,0,0,0.65);color:#fff;font-size:11px;padding:2px 8px;border-radius:3px}}
  .badge-date{{position:absolute;bottom:6px;right:6px;background:rgba(79,157,255,0.9);color:#fff;font-size:10.5px;padding:2px 8px;border-radius:3px;font-weight:500}}
  .meta{{padding:10px 12px;font-size:12.5px}}
  .row1{{display:flex;align-items:center;gap:6px;margin-bottom:4px}}
  .rank{{color:var(--muted);font-weight:600;min-width:24px}}
  .tag{{font-size:10px;padding:1px 6px;border-radius:3px;font-weight:500}}
  .tag.cross{{background:var(--cross);color:#fff}}.tag.same-ppt{{background:#4a5160;color:#fff}}
  .filename{{color:var(--text);font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex:1}}
  .src{{color:var(--muted);font-size:11.5px;margin-bottom:4px}}
  details summary{{cursor:pointer;color:var(--accent);font-size:12px;user-select:none;margin-top:4px}}
  .dup-grid{{display:grid;gap:6px;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));margin-top:6px}}
  .dup-item{{background:var(--panel-2);border:1px solid var(--border);border-radius:4px;padding:4px 6px;font-size:10.5px;color:var(--muted)}}
  table{{border-collapse:collapse;width:100%;font-size:12.5px}}
  th,td{{padding:6px 10px;text-align:left;border-bottom:1px solid var(--border)}}
  th{{color:var(--muted);font-weight:500;background:var(--panel)}}
  td:first-child{{font-family:ui-monospace,"SF Mono",Menlo,monospace}}
  td:nth-child(2){{text-align:right;color:var(--accent);font-weight:500}}
  .src-table-wrap{{max-height:360px;overflow-y:auto;border:1px solid var(--border);border-radius:6px}}
  .info-box{{background:var(--panel-2);padding:12px 16px;border-radius:6px;margin-top:12px;font-size:12.5px;color:var(--muted)}}
  .info-box b{{color:var(--text)}}
</style></head>
<body>
<header>
  <h1>去重画廊 v4 · 已移除封面封底</h1>
  <div class="sub">MD5 + pHash 去重 · PPT 真实日期最新在前 · OCR 识别封面/封底已过滤</div>
  <div class="stats">
    <div class="stat hl"><div class="v">{n_all_rows}</div><div class="l">全量总页</div></div>
    <div class="stat"><div class="v">{n_unique_auth}</div><div class="l">权威页</div></div>
    <div class="stat cover"><div class="v">{n_cover}+{n_back}</div><div class="l">封面+封底</div></div>
    <div class="stat hl"><div class="v">{len(clusters)}</div><div class="l">内容页簇</div></div>
    <div class="stat"><div class="v">{len(rich)}</div><div class="l">含重复簇</div></div>
    <div class="stat warn"><div class="v">{len(cross_clusters)}</div><div class="l">跨PPT</div></div>
  </div>
  <div class="info-box">按 PPT 创建日期最新在前排列 · 封面/封底已自动移除 · 集群大小含内容页+副本</div>
</header>
<main>
  <section><h2>全部 {len(rich)} 个重复簇（按权威页日期最新在前）</h2><div class="grid">{render_cards(rich)}</div></section>
  <section><h2>来源 PPT 清单（{len(src_list)} 份）</h2>
    <div class="src-table-wrap"><table><thead><tr><th>source_file</th><th>内容页数</th><th>PPT 日期</th></tr></thead><tbody>{src_rows}</tbody></table></div>
  </section>
</main>
</body></html>"""

    OUT_HTML.write_text(html, encoding="utf-8")
    print(f"画廊: {OUT_HTML} ({OUT_HTML.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
