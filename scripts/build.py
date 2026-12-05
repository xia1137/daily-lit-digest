#!/usr/bin/env python3
"""Build the wenxian static archive from literature digest markdown files.

Usage (local):
    python build.py --digests ..\\digests --out ..\\dist --dois ..\\index\\dedup-index.md

Usage (GitHub Actions, run from repo root):
    python scripts/build.py --digests digests --out . --templates scripts --dois data/dois.json
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from datetime import date as _date
from pathlib import Path

COLORS = {"A": "#0f766e", "B": "#46539e", "C": "#9b3d5b"}
DEFAULT_COLOR = "#1f5c4c"
DIM_NAMES = ["主题", "方法", "期刊", "网络", "应用", "存档"]
DIM_MAX = [35, 20, 15, 10, 10, 10]
DIM_COLORS = ["#0f766e", "#2f8f83", "#a9762b", "#c9a227", "#6b7a8f", "#9aa0a6"]
WEEK_CN = "一二三四五六日"
FIELD_LABELS = [("💡", "一句话"), ("🔬", "方法"), ("📊", "结果"), ("🧭", "点评")]
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------- text helpers
def md_inline(text: str) -> str:
    """Very small subset of markdown, enough for the digest prose."""
    s = html.escape(text, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    # 单星号在化学里常表示吸附物种（*OH、*NO），不做斜体转换
    s = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2" target="_blank" rel="noopener">\1</a>',
        s,
    )
    return s


def weekday_cn(d: _date) -> str:
    return "星期" + WEEK_CN[d.weekday()]


def scholar_url(title: str) -> str:
    from urllib.parse import quote_plus

    return "https://scholar.google.com/scholar?q=" + quote_plus(title)


def fmt_date(d: _date) -> str:
    return f"{d.year} 年 {d.month} 月 {d.day} 日"


# ---------------------------------------------------------------------- parser
def _split_header(lines: list[str]) -> list[tuple[str, str]]:
    pairs = []
    for ln in lines:
        m = re.match(r"^\*\*(.+?)\*\*\s*[:：]\s*(.+?)\s*$", ln)
        if m:
            pairs.append((m.group(1).strip(), m.group(2).strip()))
    return pairs


def parse_watch_item(item: str) -> dict:
    s = item.strip()
    m = re.match(r"^\*(.+?)\*\s*[—–-]\s*(.+)$", s)
    if not m:
        return {"title": s, "journal": "", "note": ""}
    title = m.group(1).strip()
    rest = m.group(2).strip()
    mj = re.match(r"^(.+?)\s*[（(](.+)[）)]$", rest)
    if mj:
        return {"title": title, "journal": mj.group(1).strip(), "note": mj.group(2).strip()}
    return {"title": title, "journal": rest, "note": ""}


def parse_digest(text: str) -> dict:
    lines = text.splitlines()
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    title = ""
    if i < len(lines) and lines[i].startswith("# "):
        title = lines[i][2:].strip()
        i += 1

    head: list[str] = []
    while i < len(lines) and lines[i].strip() != "---":
        head.append(lines[i])
        i += 1
    header = _split_header(head)

    sections: list[dict] = []
    trends: list[str] = []
    watch: list[str] = []
    health_rows: list[list[str]] = []
    health_note = ""
    cur_col: dict | None = None
    cur_paper: dict | None = None
    mode = ""

    def flush_paper() -> None:
        nonlocal cur_paper
        if cur_paper is not None and cur_col is not None:
            cur_col["papers"].append(cur_paper)
        cur_paper = None

    while i < len(lines):
        raw = lines[i]
        s = raw.strip()
        i += 1
        if not s or s == "---":
            continue

        m = re.match(r"^#\s+栏目\s*([A-Za-z])\s*[｜|]\s*(.+)$", s)
        if m:
            flush_paper()
            cur_col = {
                "letter": m.group(1).upper(),
                "name": m.group(2).strip(),
                "desc": "",
                "papers": [],
            }
            sections.append(cur_col)
            mode = "col"
            continue

        if s.startswith("## "):
            flush_paper()
            h = s[3:].strip()
            mp = re.match(r"^([A-Za-z])🏅(\d+)\s*[｜|]\s*(.+)$", h)
            if mp and cur_col is not None:
                cur_paper = {
                    "id": mp.group(1).upper() + mp.group(2),
                    "rank": int(mp.group(2)),
                    "title": mp.group(3).strip(),
                    "journal": "",
                    "date": "",
                    "score": 0,
                    "dims": [],
                    "notes": [],
                    "source": "",
                }
                mode = "paper"
                continue
            if "跨栏趋势" in h:
                mode = "trends"
                continue
            if "未入栏" in h or "值得看" in h:
                mode = "watch"
                continue
            if "数据健康度" in h:
                mode = "health"
                continue
            mode = "other"
            continue

        if s.startswith("# "):
            flush_paper()
            cur_col = {"letter": "", "name": s[2:].strip(), "desc": "", "papers": []}
            sections.append(cur_col)
            mode = "col"
            continue

        if mode == "col" and cur_col is not None:
            if re.match(r"^\*[^*].*\*$", s) and not cur_col["desc"]:
                cur_col["desc"] = s.strip().strip("*").strip()
            continue

        if mode == "paper" and cur_paper is not None:
            if not cur_paper["journal"]:
                mm = re.match(
                    r"^\*\*(.+?)\*\*\s*·\s*(.+?)\s*·\s*⭐\s*\*\*(\d+)\*\*(?:\s*=\s*([\d+\s]+))?\s*$",
                    s,
                )
                if mm:
                    cur_paper["journal"] = mm.group(1).strip()
                    cur_paper["date"] = mm.group(2).strip()
                    cur_paper["score"] = int(mm.group(3))
                    if mm.group(4):
                        cur_paper["dims"] = [int(x) for x in re.findall(r"\d+", mm.group(4))]
                    continue
            if s.startswith("来源"):
                cur_paper["source"] = re.sub(r"^来源\s*[:：]\s*", "", s)
                continue
            matched = False
            for emo, label in FIELD_LABELS:
                if s.startswith(emo):
                    cur_paper["notes"].append([label, s[len(emo):].strip()])
                    matched = True
                    break
            if matched:
                continue
            if cur_paper["notes"]:
                cur_paper["notes"][-1][1] += " " + s
            continue

        if mode == "trends":
            mt = re.match(r"^\d+\.\s+(.+)$", s)
            if mt:
                trends.append(mt.group(1).strip())
            continue

        if mode == "watch":
            if s.startswith("- "):
                watch.append(s[2:].strip())
            continue

        if mode == "health":
            if s.startswith("|"):
                cells = [c.strip() for c in s.strip("|").split("|")]
                if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    continue
                health_rows.append(cells)
            elif s.startswith("**来源层级**"):
                health_note = re.sub(r"^\*\*来源层级\*\*\s*[:：]\s*", "", s)
            continue

    flush_paper()
    return {
        "title": title,
        "header": header,
        "sections": sections,
        "trends": trends,
        "watch": [parse_watch_item(w) for w in watch],
        "health_rows": health_rows,
        "health_note": health_note,
    }


# --------------------------------------------------------------------- doi map
def load_dois(path: Path) -> dict[tuple[str, str], str]:
    mapping: dict[tuple[str, str], str] = {}
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        for day, items in data.items():
            if isinstance(items, dict):
                for pid, doi in items.items():
                    if doi:
                        mapping[(day, str(pid).upper())] = str(doi).strip()
        return mapping

    text = path.read_text(encoding="utf-8")
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 6:
            continue
        day, pid = cells[0], cells[2].upper()
        doi = cells[5]
        if DATE_RE.match(day) and re.fullmatch(r"[ABC]\d+", pid) and doi.startswith("10."):
            mapping[(day, pid)] = doi
    return mapping


# -------------------------------------------------------------------- renderers
def render_stats(pool: int, selected: int, avg: str, best: int) -> str:
    return (
        f'<li><span class="k">候选池</span><span class="v">{pool}<small>篇</small></span></li>'
        f'<li><span class="k">入选</span><span class="v">{selected}<small>篇</small></span></li>'
        f'<li><span class="k">平均分</span><span class="v">{avg}</span></li>'
        f'<li><span class="k">最高分</span><span class="v">{best}</span></li>'
    )


def render_paper(p: dict, day: str, doi_map: dict[tuple[str, str], str]) -> str:
    doi = doi_map.get((day, p["id"]))
    url = f"https://doi.org/{doi}" if doi else scholar_url(p["title"])
    letter = p["id"][:1]
    color = COLORS.get(letter, DEFAULT_COLOR)

    dims = p["dims"] if len(p["dims"]) == 6 else []
    meter = ""
    dims_line = ""
    aria = ""
    if dims:
        segs = "".join(
            f'<i style="width:{v}%;background:{DIM_COLORS[k]}" title="{DIM_NAMES[k]} {v} / {DIM_MAX[k]}"></i>'
            for k, v in enumerate(dims)
        )
        meter = f'<div class="meter" role="img" aria-label="{html.escape(aria_label(dims))}">{segs}</div>'
        dims_line = (
            '<div class="dims">'
            + " · ".join(f"{DIM_NAMES[k]} {v}" for k, v in enumerate(dims))
            + "</div>"
        )

    notes = "".join(
        f"<div><dt>{html.escape(label)}</dt><dd>{md_inline(value)}</dd></div>"
        for label, value in p["notes"]
    )
    notes_html = f'<dl class="notes">{notes}</dl>' if notes else ""

    source = (
        f'<p class="src">来源：{md_inline(p["source"])}</p>' if p["source"] else ""
    )

    doi_chip = (
        f'<a class="doi" href="https://doi.org/{doi}" target="_blank" rel="noopener">DOI</a>'
        if doi
        else f'<a class="doi" href="{scholar_url(p["title"])}" target="_blank" rel="noopener">Scholar</a>'
    )

    meta_date = (
        f'<time datetime="{p["date"]}">{p["date"]}</time>' if p["date"] else ""
    )
    score_pill = f'<span class="pill">⭐ {p["score"]}</span>' if p["score"] else ""

    search = " ".join(
        [p["id"], p["title"], p["journal"], p["date"], p["source"]]
        + [f"{label} {value}" for label, value in p["notes"]]
    ).lower()

    return f"""
      <article class="paper" data-col="{letter}" data-search="{html.escape(search, quote=True)}">
        <div class="rank"><b>{p["id"]}</b><span class="sc">{p["score"] or "–"}</span></div>
        <div class="pb">
          <h3><a href="{url}" target="_blank" rel="noopener">{html.escape(p["title"])}</a></h3>
          <div class="meta">
            <span class="journal">{html.escape(p["journal"])}</span>
            <span class="dot">·</span>{meta_date}
            {doi_chip}{score_pill}
          </div>
          {meter}{dims_line}
          {notes_html}
          {source}
        </div>
      </article>"""


def aria_label(dims: list[int]) -> str:
    return "，".join(f"{DIM_NAMES[k]} {v} 分（满分 {DIM_MAX[k]}）" for k, v in enumerate(dims))


def render_section(sec: dict, idx: int, day: str, doi_map: dict) -> str:
    letter = sec["letter"]
    color = COLORS.get(letter, DEFAULT_COLOR)
    sid = f"col-{letter.lower()}" if letter else f"sec-{idx}"
    badge = letter or "§"
    desc = f'<p>{html.escape(sec["desc"])}</p>' if sec["desc"] else ""
    papers = "".join(render_paper(p, day, doi_map) for p in sec["papers"])
    return f"""
    <section class="col" id="{sid}" style="--col:{color}">
      <div class="col-head">
        <span class="letter">{badge}</span>
        <div class="col-title"><h2>{html.escape(sec["name"])}</h2>{desc}</div>
        <span class="count">{len(sec["papers"])} 篇</span>
      </div>
      <div class="papers">{papers}</div>
    </section>"""


def render_trends(trends: list[str]) -> str:
    if not trends:
        return ""
    items = "".join(
        f'<li><span class="n">{k + 1:02d}</span><p>{md_inline(t)}</p></li>'
        for k, t in enumerate(trends)
    )
    return f"""
    <section class="block" id="trends">
      <h2 class="bt"><span class="bt-ic">📈</span>跨栏趋势<span class="bt-n">{len(trends)} 条</span></h2>
      <ol class="trends">{items}</ol>
    </section>"""


def render_watch(watch: list[dict]) -> str:
    if not watch:
        return ""
    items = []
    for w in watch:
        note = f'<span class="wn">{md_inline(w["note"])}</span>' if w["note"] else ""
        journal = f'<span class="wt">{html.escape(w["journal"])}</span>' if w["journal"] else ""
        items.append(
            f'<li><a href="{scholar_url(w["title"])}" target="_blank" rel="noopener"><em>{html.escape(w["title"])}</em></a>{journal}{note}</li>'
        )
    return f"""
    <section class="block" id="watch">
      <h2 class="bt"><span class="bt-ic">👀</span>未入栏但值得看<span class="bt-n">{len(watch)} 篇</span></h2>
      <ul class="watch">{"".join(items)}</ul>
    </section>"""


def health_class(row_text: str) -> str:
    if any(k in row_text for k in ("放弃", "未收录", "失败")):
        return "bad"
    if any(k in row_text for k in ("超时", "屏蔽", "部分", "404", "降级")):
        return "warn"
    return ""


def render_health(rows: list[list[str]], note: str) -> str:
    if not rows:
        return ""
    head, body = rows[0], rows[1:]
    thead = "".join(f"<th>{html.escape(c)}</th>" for c in head)
    trs = []
    for row in body:
        cls = health_class(" ".join(row))
        cells = []
        for k, c in enumerate(row):
            if k == 1:
                cells.append(f'<td><span class="dotstat {cls}"></span>{html.escape(c)}</td>')
            else:
                cells.append(f"<td>{html.escape(c)}</td>")
        trs.append("<tr>" + "".join(cells) + "</tr>")
    note_html = f'<p class="note">{md_inline(note)}</p>' if note else ""
    return f"""
    <section class="block" id="health">
      <h2 class="bt"><span class="bt-ic">📌</span>数据健康度</h2>
      <div class="table-wrap"><table><thead><tr>{thead}</tr></thead><tbody>{"".join(trs)}</tbody></table></div>
      {note_html}
    </section>"""


def header_value(header: list[tuple[str, str]], keyword: str) -> str:
    for label, value in header:
        if keyword in label:
            return value
    return ""


# ------------------------------------------------------------------ day builder
def build_day(doc: dict, day: str, text: str, templates: Path, css: str, args, doi_map: dict) -> dict:
    d = _date.fromisoformat(day)
    sections = doc["sections"]
    papers = [p for s in sections for p in s["papers"]]
    scores = [p["score"] for p in papers if p["score"]]
    avg = f"{sum(scores) / len(scores):.1f}" if scores else "–"
    best = max(scores) if scores else 0

    pool_raw = header_value(doc["header"], "候选")
    nums = re.findall(r"\d+", pool_raw)
    pool = int(nums[0]) if nums else len(papers)
    selected = int(nums[1]) if len(nums) > 1 else len(papers)

    edition_m = re.search(r"[（(]([^）)]+)[）)]", doc["title"])
    edition = f" · {edition_m.group(1)}" if edition_m else ""

    headline = fmt_date(d)
    lede = f"{len(sections)} 栏 {len(papers)} 篇 · 摘要级速览 · 六维打分，栏内排名。"

    nav = "".join(
        f'<a href="#col-{s["letter"].lower()}">{s["letter"]} {html.escape(s["name"])}</a>'
        for s in sections
        if s["letter"]
    )
    if doc["trends"]:
        nav += '<a href="#trends">趋势</a>'
    if doc["watch"]:
        nav += '<a href="#watch">旁听</a>'
    if doc["health_rows"]:
        nav += '<a href="#health">健康度</a>'

    # 左侧竖排导航：栏目全称 + 各区块，比顶栏横排能多放且能显示全称
    rail_items = [
        f'<a href="#col-{s["letter"].lower()}"><b>{s["letter"]}</b><span>{html.escape(s["name"])}</span></a>'
        for s in sections
        if s["letter"]
    ]
    if doc["trends"]:
        rail_items.append('<a href="#trends"><b>◆</b><span>跨栏趋势</span></a>')
    if doc["watch"]:
        rail_items.append('<a href="#watch"><b>◆</b><span>未入栏但值得看</span></a>')
    if doc["health_rows"]:
        rail_items.append('<a href="#health"><b>◆</b><span>数据健康度</span></a>')
    rail_items.append('<a class="rail-top" href="#main"><b>↑</b><span>回到顶部</span></a>')
    rail = "".join(rail_items)

    window = header_value(doc["header"], "检索窗口")
    source = header_value(doc["header"], "数据源")
    scoring = header_value(doc["header"], "打分")
    source_parts = []
    if window:
        source_parts.append(f"检索窗口 {window}")
    if source:
        source_parts.append(f"数据源 {md_inline(source)}")
    source_line = " · ".join(source_parts) or "OpenAlex / arXiv"

    description = f"{day} 文献日报：{len(papers)} 篇精选"
    if sections:
        description += "，栏目 " + " / ".join(f"{s['letter']} {s['name']}" for s in sections if s["letter"])

    sections_html = "".join(
        render_section(s, k + 1, day, doi_map) for k, s in enumerate(sections)
    )
    trends_html = render_trends(doc["trends"])
    watch_html = render_watch(doc["watch"])
    health_html = render_health(doc["health_rows"], doc["health_note"])

    page = templates.joinpath("template-day.html").read_text(encoding="utf-8")
    replacements = {
        "{{TITLE}}": f"文献日报 · {day}",
        "{{DESCRIPTION}}": html.escape(description, quote=True),
        "{{DATE}}": day,
        "{{WEEKDAY}}": weekday_cn(d),
        "{{EDITION}}": edition,
        "{{HEADLINE}}": headline,
        "{{LEDE}}": lede,
        "{{STATS}}": render_stats(pool, selected, avg, best),
        "{{SOURCE_LINE}}": source_line,
        "{{SCORING}}": md_inline(scoring) if scoring else "六维合计 100：主题 35 / 方法 20 / 期刊 15 / 网络 10 / 应用 10 / 存档 10，各维封顶、总分重算。",
        "{{NAV}}": nav,
        "{{RAIL}}": rail,
        "{{SECTIONS}}": sections_html,
        "{{TRENDS}}": trends_html,
        "{{WATCH}}": watch_html,
        "{{HEALTH}}": health_html,
        "{{REPO}}": args.repo,
        "{{CSS}}": css,
    }
    for key, value in replacements.items():
        page = page.replace(key, value)

    out = Path(args.out)
    out.joinpath("digests").mkdir(parents=True, exist_ok=True)
    out.joinpath("data").mkdir(parents=True, exist_ok=True)
    (out / f"{day}.html").write_text(page, encoding="utf-8")
    (out / "digests" / f"{day}.md").write_text(text, encoding="utf-8")

    payload = {
        "date": day,
        "weekday": weekday_cn(d),
        "title": doc["title"],
        "stats": {"candidates": pool, "selected": selected, "average": avg, "best": best},
        "sections": [
            {
                "letter": s["letter"],
                "name": s["name"],
                "desc": s["desc"],
                "papers": [
                    {
                        "id": p["id"],
                        "title": p["title"],
                        "journal": p["journal"],
                        "date": p["date"],
                        "score": p["score"],
                        "dims": p["dims"],
                        "notes": {label: value for label, value in p["notes"]},
                        "source": p["source"],
                    }
                    for p in s["papers"]
                ],
            }
            for s in sections
        ],
        "trends": doc["trends"],
        "watch": doc["watch"],
        "health": {"rows": doc["health_rows"], "note": doc["health_note"]},
    }
    (out / "data" / f"{day}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    top = max(papers, key=lambda p: p["score"]) if papers else None
    return {
        "date": day,
        "weekday": weekday_cn(d),
        "count": len(papers),
        "avg": avg,
        "top": top,
        "sections": [(s["letter"], s["name"], len(s["papers"])) for s in sections],
    }


# ---------------------------------------------------------------- index builder
def build_index(entries: list[dict], templates: Path, css: str, args) -> None:
    entries = sorted(entries, key=lambda e: e["date"], reverse=True)
    latest = entries[0]
    total_papers = sum(e["count"] for e in entries)
    # weighted average is not stored per entry; recompute from data files later
    data_files = sorted(Path(args.out, "data").glob("*.json"))
    scores: list[int] = []
    for f in data_files:
        if not DATE_RE.match(f.stem):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        for sec in d.get("sections", []):
            for p in sec.get("papers", []):
                if p.get("score"):
                    scores.append(int(p["score"]))
    overall_avg = f"{sum(scores) / len(scores):.1f}" if scores else "–"

    top = latest["top"]
    top_html = ""
    if top:
        color = COLORS.get(top["id"][:1], DEFAULT_COLOR)
        top_html = f"""
    <a class="feature" href="./{latest["date"]}.html">
      <span class="ftag">最新一期</span>
      <span class="fdate">{latest["date"]}<em>{latest["weekday"]}</em></span>
      <span class="fmain"><span class="fcol" style="background:{color};color:#fff">{top["id"]}</span>{html.escape(top["title"])}</span>
      <span class="fmeta">{html.escape(top["journal"])} · ⭐ {top["score"]} · {latest["count"]} 篇 · 均分 {latest["avg"]}</span>
      <span class="fgo">阅读本期 →</span>
    </a>"""
    else:
        top_html = f"""
    <a class="feature" href="./{latest["date"]}.html">
      <span class="ftag">最新一期</span>
      <span class="fdate">{latest["date"]}<em>{latest["weekday"]}</em></span>
      <span class="fmain">本期共 {latest["count"]} 篇</span>
      <span class="fmeta">均分 {latest["avg"]}</span>
      <span class="fgo">阅读本期 →</span>
    </a>"""

    rows = []
    for e in entries:
        pick = e["top"]
        pick_html = (
            f"<b>{pick['id']}</b>{html.escape(pick['title'])}" if pick else "—"
        )
        rows.append(
            f'<a class="row" href="./{e["date"]}.html">'
            f'<span class="rdate"><b>{e["date"]}</b><em>{e["weekday"]}</em></span>'
            f'<span class="rcount">{e["count"]} 篇</span>'
            f'<span class="rpick">{pick_html}</span>'
            f'<span class="rgo">→</span></a>'
        )

    page = templates.joinpath("template-index.html").read_text(encoding="utf-8")
    replacements = {
        "{{TITLE}}": "文献日报 · 每日归档",
        "{{DESCRIPTION}}": "材料 / 催化 / 有机合成方向的每日文献速览归档，每期 15 篇，三栏独立打分。",
        "{{DAYS}}": str(len(entries)),
        "{{PAPERS}}": str(total_papers),
        "{{LATEST}}": latest["date"],
        "{{AVG}}": overall_avg,
        "{{FEATURED}}": top_html,
        "{{ROWS}}": "\n".join(rows),
        "{{REPO}}": args.repo,
        "{{CSS}}": css,
    }
    for key, value in replacements.items():
        page = page.replace(key, value)
    Path(args.out, "index.html").write_text(page, encoding="utf-8")

    index_json = [
        {
            "date": e["date"],
            "weekday": e["weekday"],
            "count": e["count"],
            "average": e["avg"],
            "sections": [{"letter": l, "name": n, "count": c} for l, n, c in e["sections"]],
            "top": (
                {
                    "id": e["top"]["id"],
                    "title": e["top"]["title"],
                    "journal": e["top"]["journal"],
                    "score": e["top"]["score"],
                }
                if e["top"]
                else None
            ),
        }
        for e in entries
    ]
    Path(args.out, "data", "index.json").write_text(
        json.dumps(index_json, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# ------------------------------------------------------------------ repo assets
def write_readme(latest: str, count: int, args) -> None:
    text = f"""# wenxian · 文献日报

材料 / 催化 / 有机合成方向的每日文献速览，分三栏（A 催化 · B 材料合成 · C 有机合成）各选 5 篇，六维打分，栏内排名。

**站点**：<{args.site}>
**最新一期**：<{args.site}{latest}.html>

## 目录

```
├── index.html                 归档首页（按日期倒序）
├── YYYY-MM-DD.html            当天日报（单文件，可单独转发/存档）
├── digests/YYYY-MM-DD.md      当天 Markdown 原文（唯一数据源）
├── data/YYYY-MM-DD.json       结构化数据
├── data/index.json            归档索引
├── data/dois.json             编号 → DOI 映射
├── scripts/
│   ├── build.py               Markdown → 静态页面（纯标准库）
│   ├── style.css              页面样式
│   ├── template-day.html      日报模板
│   └── template-index.html    归档模板
└── .github/ci/build.yml       CI 配置参考（未启用）
```

## 更新一期

把新的 `YYYY-MM-DD.md` 放进 `digests/`，运行 `site/_push.ps1` 重建并推送。
本地手动重建：

```bash
python scripts/build.py --digests digests --templates scripts --dois data/dois.json --out .
```

## 说明

- 分数为六维加权合计（主题 35 / 方法 20 / 期刊 15 / 网络 10 / 应用 10 / 存档 10），**只在栏内可比**
- 内容为摘要级速览，未做全文精读与事实核实；需要精读卡时报编号（A1–C5）
- 页面纯静态，无服务器、无外部依赖

## 来源

由 `nature-literature-pipeline` 工作流生成：OpenAlex（期刊 ISSN 白名单）+ arXiv，30 天窗口，45 篇候选。
"""
    Path(args.out, "README.md").write_text(text, encoding="utf-8")


def write_assets(templates: Path, css: str, args) -> None:
    out = Path(args.out)
    out.joinpath("scripts").mkdir(parents=True, exist_ok=True)
    out.joinpath("data").mkdir(parents=True, exist_ok=True)
    out.joinpath(".github", "ci").mkdir(parents=True, exist_ok=True)

    def copy_if_needed(src: Path, dst: Path) -> None:
        if src.resolve() == dst.resolve():
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    copy_if_needed(Path(__file__).resolve(), out / "scripts" / "build.py")
    copy_if_needed(templates / "style.css", out / "scripts" / "style.css")
    copy_if_needed(templates / "template-day.html", out / "scripts" / "template-day.html")
    copy_if_needed(templates / "template-index.html", out / "scripts" / "template-index.html")
    wf = Path(__file__).resolve().parent / "workflows" / "build.yml"
    if wf.exists():
        # 放在 .github/ci/ 而不是 .github/workflows/：PAT 没有 workflow scope 时，
        # 推送 workflows 目录下的文件会被 GitHub 拒绝（refusing to allow a Personal Access Token
        # to create or update workflow）。需要 CI 时再手动移回去并给 token 加 workflow 权限。
        copy_if_needed(wf, out / ".github" / "ci" / "build.yml")

    (out / ".nojekyll").write_text("", encoding="utf-8")
    gitignore = out / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(".gh-token\n*.log\n.DS_Store\nThumbs.db\n.cache/\n", encoding="utf-8")


# ------------------------------------------------------------------------ main
def main() -> None:
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="Build wenxian static archive")
    ap.add_argument("--digests", required=True, help="directory with YYYY-MM-DD.md files")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--templates", default=str(here), help="directory with templates and style.css")
    ap.add_argument("--dois", default="", help="dedup-index.md or dois.json")
    ap.add_argument("--repo", default="https://github.com/xia1137/daily-lit-digest")
    ap.add_argument("--site", default="https://xia1137.github.io/daily-lit-digest/")
    args = ap.parse_args()

    templates = Path(args.templates)
    css = (templates / "style.css").read_text(encoding="utf-8")
    doi_map = load_dois(Path(args.dois)) if args.dois else {}
    digest_dir = Path(args.digests)
    files = sorted(digest_dir.glob("*.md"))
    if not files:
        sys.exit(f"no digest markdown found in {digest_dir}")

    entries = []
    for f in files:
        day = f.stem
        if not DATE_RE.match(day):
            print(f"skip {f.name}: filename is not a date")
            continue
        _date.fromisoformat(day)
        text = f.read_text(encoding="utf-8")
        doc = parse_digest(text)
        entries.append(build_day(doc, day, text, templates, css, args, doi_map))

    if not entries:
        sys.exit("no valid digest files")

    build_index(entries, templates, css, args)
    write_readme(entries[0]["date"], sum(e["count"] for e in entries), args)

    if args.dois:
        doi_map = load_dois(Path(args.dois))
        grouped: dict[str, dict[str, str]] = {}
        for (day, pid), doi in sorted(doi_map.items()):
            grouped.setdefault(day, {})[pid] = doi
        Path(args.out, "data", "dois.json").write_text(
            json.dumps(grouped, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    write_assets(templates, css, args)
    print(f"built {len(entries)} issue(s) -> {Path(args.out).resolve()}")


if __name__ == "__main__":
    main()
