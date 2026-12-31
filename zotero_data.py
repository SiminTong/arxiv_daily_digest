"""Details of each matched paper, read by docs/zotero.html to add it to Zotero."""

import json
import os
import re
from pathlib import Path

PAPERS_DIR = Path("docs/papers")
PARTICLES = {"van", "von", "der", "den", "de", "del", "della", "di", "da", "dos", "du", "la", "le", "ten", "ter", "el", "al"}


def page_url(arxiv_id: str) -> str:
    """Address of the Zotero switch for a paper, or "" when not run on GitHub."""
    base = os.getenv("ZOTERO_PAGE")
    if not base and "/" in os.getenv("GITHUB_REPOSITORY", ""):
        owner, repo = os.environ["GITHUB_REPOSITORY"].split("/", 1)
        base = f"https://{owner.lower()}.github.io/{repo}/zotero.html"
    return f"{base}#{arxiv_id}" if base else ""


def split_name(name: str) -> dict:
    words = name.split()
    if len(words) < 2 or re.search(r"\b(collaboration|consortium|team|survey)\b", name, re.IGNORECASE):
        return {"creatorType": "author", "name": name}
    start = len(words) - 1
    if words[start].rstrip(".").lower() in {"jr", "sr", "ii", "iii", "iv"} and start > 1:
        start -= 1
    while start > 1 and words[start - 1].lower() in PARTICLES:
        start -= 1
    return {"creatorType": "author", "firstName": " ".join(words[:start]), "lastName": " ".join(words[start:])}


def save_papers(entries: list) -> None:
    PAPERS_DIR.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        paper = entry["paper"]
        category = re.search(r"\(([\w.-]+)\)", paper.subjects)
        names = [n.strip() for n in paper.authors.split(",") if n.strip()]
        data = {
            "id": paper.arxiv_id,
            "title": paper.title,
            "creators": [split_name(n) for n in names],
            "abstract": paper.abstract,
            # Without the API's date, use the month in the number: 2612.12345 -> 2026-12.
            "date": paper.published or f"20{paper.arxiv_id[:2]}-{paper.arxiv_id[2:4]}",
            "category": category.group(1) if category else "",
        }
        path = PAPERS_DIR / f"{paper.arxiv_id.replace('/', '_')}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
