"""Deep Research (like ChatGPT/Gemini Deep Research): plan searches, read 10-15 web pages, write a cited report.

1. plan    - the model turns the topic into 4-6 search queries
2. gather  - Bing results for every query (parallel), de-duplicated, then the pages themselves are read (main text)
3. write   - the strong model writes a structured markdown report citing sources as [n]
4. save    - Documents\\Nova Research\\<topic> <date>.md and .docx (Word)
No extra service or key: search/reading use the same free sources as search_web.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import requests

from nova.agents import live

log = logging.getLogger("nova.research")

MAX_SOURCES = 14
PAGE_CHARS = 3000

PLAN_SYSTEM = ("You plan web research. Reply with ONLY a JSON array of 4 to 6 short, varied web search queries "
               "(English unless the topic is about a local-language subject) that together cover the topic: facts, "
               "latest news, numbers, comparisons, pros/cons, expert views. No other text.")
WRITE_SYSTEM = (
    "You are a meticulous research analyst. Write a well-structured research report in Markdown using ONLY the "
    "numbered sources given. Structure: '# <title>', then a 2-4 sentence summary in bold, then '## ' sections with "
    "the findings (use a Markdown table when comparing options or numbers), then '## Conclusion'. Cite every fact "
    "inline as [n] with the source number. Mention where sources disagree or information may be outdated. "
    "Do not invent facts or sources; do not add a source list (it is appended automatically). "
    "Cover the topic broadly: use as many different sources as are relevant and don't let one source dominate; "
    "when the topic is about choosing between options, give every option found its own row in a comparison table "
    "(key specs, price, pros, cons). If the sources are thin on something, say so. "
    "Write in the language of the topic request. Aim for 700-1300 words.")


def research_dir() -> Path:
    home = Path.home()
    for docs in (home / "OneDrive" / "Documents", home / "Documents"):
        if docs.is_dir():
            return docs / "Nova Research"
    return home / "Nova Research"


def page_text(url: str, limit: int = PAGE_CHARS) -> str:
    """Main readable text of a page (paragraph-ish blocks), trimmed."""
    r = requests.get(url, headers=live.UA, timeout=10)
    if r.status_code >= 400 or "html" not in r.headers.get("content-type", ""):
        return ""
    html = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav|aside|form)[^>]*>.*?</\1>", " ", r.text)
    blocks = [live._clean(b) for b in re.findall(r"(?is)<(?:p|li|h[1-4]|td)[^>]*>(.*?)</(?:p|li|h[1-4]|td)>", html)]
    text = " ".join(b for b in blocks if len(b) > 40)
    return text[:limit]


def parse_queries(text: str, topic: str) -> list[str]:
    m = re.search(r"\[.*\]", text, re.S)
    try:
        queries = [q.strip() for q in json.loads(m.group(0)) if isinstance(q, str) and q.strip()] if m else []
    except ValueError:
        queries = []
    if not queries:  # model didn't give JSON: take lines
        queries = [re.sub(r"^[\s\-\d.\"*]+|[\"*]+$", "", ln).strip() for ln in text.splitlines()]
        queries = [q for q in queries if 3 < len(q) < 150]
    return ([topic] + queries)[:6] if topic not in queries else queries[:6]


def gather(queries: list[str], progress: Callable[[str], None] = lambda s: None) -> list[dict]:
    progress(f"Searching the web ({len(queries)} searches)…")
    with ThreadPoolExecutor(max_workers=3) as pool:
        result_lists = list(pool.map(lambda q: _safe(lambda: live.search(q, limit=5), []), queries))
    seen, picked = set(), []
    for rank in range(5):  # round-robin so every query contributes its best results first
        for results in result_lists:
            if rank < len(results):
                r = results[rank]
                key = re.sub(r"[?#].*$", "", r["url"]).rstrip("/").lower()
                if key not in seen and r["url"].startswith("http"):
                    seen.add(key)
                    picked.append(r)
    picked = picked[:MAX_SOURCES + 4]
    progress(f"Reading {len(picked)} web pages…")
    with ThreadPoolExecutor(max_workers=6) as pool:
        texts = list(pool.map(lambda r: _safe(lambda: page_text(r["url"]), ""), picked))
    sources = []
    for r, text in zip(picked, texts):
        body = text if len(text) > 300 else r["snippet"]
        if body:
            sources.append({"title": r["title"], "url": r["url"], "text": body})
        if len(sources) >= MAX_SOURCES:
            break
    return sources


def _safe(fn, default):
    try:
        return fn()
    except Exception as e:  # one dead page or search must not stop the research
        log.info("research step failed: %s", e)
        return default


def sources_block(sources: list[dict]) -> str:
    return "\n".join(f"[{i}] {s['title']} — {s['text'][:PAGE_CHARS]}" for i, s in enumerate(sources, 1))


def finish_markdown(report: str, sources: list[dict]) -> str:
    refs = "\n".join(f"{i}. [{s['title']}]({s['url']})" for i, s in enumerate(sources, 1))
    stamp = dt.datetime.now().strftime("%d %B %Y, %H:%M")
    return f"{report.strip()}\n\n## Sources\n{refs}\n\n*Researched by Nova on {stamp}.*\n"


def _runs(paragraph, text: str) -> None:
    """**bold** support inside a Word paragraph."""
    for i, part in enumerate(re.split(r"\*\*", text)):
        if part:
            paragraph.add_run(part).bold = bool(i % 2)


def save(topic: str, markdown: str) -> tuple[Path, Path]:
    import docx

    folder = research_dir()
    folder.mkdir(parents=True, exist_ok=True)
    # keep dots ("1.5 lakh"), so build the names by hand - Path.with_suffix would cut at the dot
    name = re.sub(r"[^\w\-. ]+", "", topic).strip(" .")
    if len(name) > 60:
        name = name[:60].rsplit(" ", 1)[0]  # cut at a word, not mid-number ("...in 202")
    name = name or "Research"
    stem = f"{name} {dt.date.today():%Y-%m-%d}"
    md_path, docx_path = folder / f"{stem}.md", folder / f"{stem}.docx"
    md_path.write_text(markdown, encoding="utf-8")

    doc = docx.Document()
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            rows = [line]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i].rstrip())
                i += 1
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            table = doc.add_table(rows=len(cells), cols=max(len(r) for r in cells))
            table.style = "Light Grid Accent 1"
            for ri, row in enumerate(cells):
                for ci, value in enumerate(row):
                    _runs(table.cell(ri, ci).paragraphs[0], re.sub(r"\[(.+?)\]\(.+?\)", r"\1", value))
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        link = lambda s: re.sub(r"\[(.+?)\]\((.+?)\)", r"\1 (\2)", s)  # noqa: E731
        if m:
            doc.add_heading(m.group(2), level=min(len(m.group(1)) - 1, 3))
        elif re.match(r"^\s*[-*]\s+", line):
            _runs(doc.add_paragraph(style="List Bullet"), link(re.sub(r"^\s*[-*]\s+", "", line)))
        elif re.match(r"^\s*\d+\.\s+", line):
            _runs(doc.add_paragraph(style="List Number"), link(re.sub(r"^\s*\d+\.\s+", "", line)))
        elif line.strip():
            _runs(doc.add_paragraph(), link(line.strip().strip("*") if line.startswith("*") else line))
        i += 1
    doc.save(docx_path)
    return md_path, docx_path


def run(topic: str, ask: Callable[[str, str], str], progress: Callable[[str], None] = lambda s: None) -> dict:
    """ask(system, prompt) -> text runs one model call. Returns {"summary", "markdown", "md", "docx", "sources"}."""
    progress("Planning the research…")
    queries = parse_queries(ask(PLAN_SYSTEM, f"Topic: {topic}\nToday: {dt.date.today():%d %B %Y}"), topic)
    sources = gather(queries, progress)
    if not sources:
        raise RuntimeError("couldn't reach any web pages (is the internet up?)")
    progress(f"Writing the report from {len(sources)} sources…")
    report = ask(WRITE_SYSTEM, f"Topic: {topic}\nToday: {dt.date.today():%d %B %Y}\n\nSources:\n{sources_block(sources)}")
    markdown = finish_markdown(report, sources)
    md_path, docx_path = save(topic, markdown)
    summary = re.search(r"\*\*(.+?)\*\*", report, re.S)
    return {"summary": (summary.group(1) if summary else report[:500]).strip(), "markdown": markdown,
            "md": str(md_path), "docx": str(docx_path), "sources": len(sources), "queries": queries}
