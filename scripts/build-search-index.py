#!/usr/bin/env python3
"""Build data/search-index.json for instant client-side site search.

Usage:
    python3 scripts/build-search-index.py
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "search-index.json"

H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.S | re.I)
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)
DESC_RE = re.compile(r'<meta\s+name="description"\s+content="([^"]*)"', re.I)
SEC_RE = re.compile(r'<meta\s+name="article:section"\s+content="([^"]*)"', re.I)
TAG_RE = re.compile(r"<[^>]+>")


def clean(text: str) -> str:
    text = TAG_RE.sub("", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def extract_entry(path: Path, kind: str, default_cat: str, priority: int) -> dict | None:
    raw = path.read_text(encoding="utf-8", errors="ignore")
    h1_m = H1_RE.search(raw)
    title_m = TITLE_RE.search(raw)
    desc_m = DESC_RE.search(raw)
    sec_m = SEC_RE.search(raw)

    title = clean(h1_m.group(1)) if h1_m else (clean(title_m.group(1)) if title_m else "")
    if not title:
        return None
    title = re.sub(r"\s*[—–-]\s*Saving Optimizer\s*$", "", title).strip()

    desc = clean(desc_m.group(1)) if desc_m else ""
    if len(desc) > 135:
        cut = desc[:132].rsplit(" ", 1)[0].rstrip(",;:–—-")
        desc = cut + "…"

    cat = clean(sec_m.group(1)) if sec_m else default_cat
    rel = path.relative_to(ROOT).as_posix()
    if rel == "toolkits/index.html":
        rel = "toolkits/"
    elif rel == "tools/index.html":
        rel = "tools/"

    return {
        "t": title,
        "u": rel,
        "c": cat,
        "d": desc,
        "p": priority,
    }


def main() -> None:
    entries: list[dict] = []

    # 1. Flagship Free Calculators & Data Trackers (highest search priority)
    for folder in ("tools", "guides/data", "guides/tools"):
        if not (ROOT / folder).exists():
            continue
        for f in sorted((ROOT / folder).glob("*.html")):
            entry = extract_entry(f, "tool", "Free Calculator & Tool", 3)
            if entry:
                entries.append(entry)

    # 2. Category Hubs (22 hubs)
    for f in sorted((ROOT / "guides").glob("*.html")):
        if f.name == "index.html":
            continue
        entry = extract_entry(f, "hub", "Category Hub", 2)
        if entry:
            entries.append(entry)

    # 3. Paid Toolkits
    toolkits_index = ROOT / "toolkits" / "index.html"
    if toolkits_index.exists():
        entry = extract_entry(toolkits_index, "toolkit", "Toolkits", 2)
        if entry:
            entries.append(entry)
    for f in sorted((ROOT / "toolkits").glob("*.html")):
        if f.name == "index.html":
            continue
        entry = extract_entry(f, "toolkit", "Toolkit (CA$15)", 2)
        if entry:
            entries.append(entry)

    # 4. All Guides / Articles
    for f in sorted((ROOT / "guides" / "articles").glob("*.html")):
        entry = extract_entry(f, "article", "Guide", 1)
        if entry:
            entries.append(entry)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(entries, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    size_kb = OUT.stat().st_size / 1024
    print(f"Wrote {len(entries)} entries to {OUT.relative_to(ROOT)} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
