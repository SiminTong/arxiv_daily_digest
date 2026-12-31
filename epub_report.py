"""The digest as an EPUB for Apple Books and Kindle: one chapter per paper."""

import html
import re
import unicodedata
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag

# No fixed fonts, sizes or colours for the text: the reader's own settings win.
CSS = """
h1 { font-size: 1.35em; line-height: 1.3; text-align: left; margin: 0 0 0.6em; }
h2 { font-size: 1.1em; text-align: left; margin: 1.4em 0 0.4em; page-break-after: avoid; break-after: avoid; }
p { margin: 0 0 0.7em; }
li { margin-bottom: 0.7em; }
.meta { font-size: 0.85em; border-left: 0.2em solid #888; padding-left: 0.7em; margin-bottom: 1em; }
.cite { font-size: 0.8em; }
.back { margin-top: 1.5em; font-size: 0.9em; }
.math { white-space: normal; }
sub, sup { font-size: 0.7em; line-height: 0; }
"""

RELATIONS = set("=<>≤≥≲≳≈≃≅≡∼∝≪≫≠→←↔⟶∈+−±∓×")
ACCENTS = {"¯": "\u0304", "‾": "\u0304", "\u0304": "\u0304", "\u0305": "\u0304", "^": "\u0302", "ˆ": "\u0302", "\u0302": "\u0302",
           "~": "\u0303", "˜": "\u0303", "\u0303": "\u0303", "˙": "\u0307", "\u0307": "\u0307",
           "¨": "\u0308", "\u0308": "\u0308", "→": "\u20d7", "⃗": "\u20d7", "\u20d7": "\u20d7"}


def plain_letters(text: str) -> str:
    """Special maths alphabets (such as script O) are missing from many e-reader fonts."""
    return "".join(unicodedata.normalize("NFKC", c) if 0x1D400 <= ord(c) <= 0x1D7FF else c for c in text)


def math_to_html(node) -> str:
    """MathML -> text with <sub>/<sup>, because Kindle does not reliably show MathML."""
    if isinstance(node, NavigableString):
        return html.escape(str(node).strip())
    kids = [k for k in node.children if isinstance(k, Tag)]
    parts = [math_to_html(k) for k in kids]
    name = node.name

    if name in ("annotation", "annotation-xml", "mphantom"):
        return ""
    if name in ("mi", "mn", "mtext", "ms"):
        text = plain_letters(node.get_text())
        text = html.escape(text if name == "mtext" else text.strip())
        italic = name == "mi" and len(text) == 1 and node.get("mathvariant") != "normal"
        return f"<i>{text}</i>" if italic else text
    if name == "mo":
        text = node.get_text().strip()
        if text in ("\u2061", "\u2062", "\u2063", "\u2064"):  # invisible operators
            return ""
        previous = node.find_previous_sibling()
        # Spaces around "a = b", but not in a sign such as "-3" or "~3".
        spaced = text in RELATIONS and previous is not None and node.find_next_sibling() is not None
        return f"\u00a0{html.escape(text)} " if spaced else html.escape(text)
    if name == "mspace":
        return "" if node.get("width", "").startswith("-") else "\u00a0"
    if name == "msub" and len(parts) == 2:
        return f"{parts[0]}<sub>{parts[1]}</sub>"
    if name == "msup" and len(parts) == 2:
        # Primes and degree signs are already raised.
        raised = re.sub(r"\s", "", parts[1]).replace("′′", "″")
        return parts[0] + (raised if re.fullmatch(r"[′″‴°∘]+", raised) else f"<sup>{parts[1]}</sup>").replace("∘", "°")
    if name in ("msubsup", "munderover") and len(parts) == 3:
        return f"{parts[0]}<sub>{parts[1]}</sub><sup>{parts[2]}</sup>"
    if name == "mfrac" and len(parts) == 2:
        def group(text, kid):
            return f"({text})" if len(re.sub(r"<[^>]+>", "", text)) > 1 and kid.name == "mrow" else text
        return f"{group(parts[0], kids[0])}/{group(parts[1], kids[1])}"
    if name == "msqrt":
        return f"√({''.join(parts)})"
    if name == "mroot" and len(parts) == 2:
        return f"<sup>{parts[1]}</sup>√({parts[0]})"
    if name in ("mover", "munder") and len(parts) == 2:
        mark = ACCENTS.get(kids[1].get_text().strip())
        if name == "mover" and mark:
            return re.sub(r"([^<>])(?=(?:</i>)?$)", lambda m: m.group(1) + mark, parts[0], count=1)
        tag = "sup" if name == "mover" else "sub"
        return f"{parts[0]}<{tag}>{parts[1]}</{tag}>"
    if name == "mtable":
        return "; ".join(parts)
    if name == "mtr":
        return " ".join(parts)
    return "".join(parts)


def to_xhtml(fragment: str) -> str:
    """Convert the PDF's HTML into the stricter form that EPUB needs."""
    soup = BeautifulSoup(fragment, "html.parser")
    for math in soup.find_all("math"):
        span = BeautifulSoup(f'<span class="math">{math_to_html(math).strip()}</span>', "html.parser")
        math.replace_with(span)
    for old, new in (("h1", "h1"), ("h2", "h1"), ("h3", "h2"), ("h4", "h3"), ("h5", "h3"), ("h6", "h3")):
        for tag in soup.find_all(old):
            if not tag.get("data-done"):
                tag.name = new
                tag["data-done"] = "1"
    for tag in soup.find_all(True):
        allowed = {"href", "class", "colspan", "rowspan"}
        tag.attrs = {k: v for k, v in tag.attrs.items() if k in allowed}
        if tag.name == "a":
            link = tag.get("href", "")
            if link == "#contents":
                tag["href"] = "contents.xhtml"
            elif re.fullmatch(r"#paper-\d+", link):
                tag["href"] = link[1:] + ".xhtml"
            elif not re.match(r"https?://[^\s]+$", link):
                tag.unwrap()
    text = soup.decode(formatter="minimal")
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)


def page(title: str, body: str) -> str:
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="en" xml:lang="en">'
            f'<head><title>{html.escape(title)}</title><link rel="stylesheet" type="text/css" href="style.css"/></head>'
            f"<body>{body}</body></html>")


def build_epub(content: dict, epub_path: Path) -> None:
    """content is what pdf_report.build_pdf returns."""
    now = datetime.now(timezone.utc)
    book_title = f"arXiv digest {datetime.now():%d %b %Y}"
    book_id = f"urn:uuid:{uuid.uuid4()}"

    titles = [to_xhtml(t) for t in content["titles"]]
    plain = [" ".join(BeautifulSoup(t, "html.parser").get_text().split()) for t in titles]
    names = [f"paper-{n}" for n in range(1, len(titles) + 1)]

    files = {
        "style.css": CSS,
        "contents.xhtml": page(book_title, to_xhtml(
            f'<h1>arXiv digest</h1><p>{content["subtitle"]}</p><ol>{"".join(content["toc"])}</ol>{content["failed_html"]}')),
        "nav.xhtml": page("Contents", '<nav epub:type="toc"><h1>Contents</h1><ol><li><a href="contents.xhtml">Table of contents</a></li>'
                          + "".join(f'<li><a href="{n}.xhtml">{html.escape(t)}</a></li>' for n, t in zip(names, plain))
                          + "</ol></nav>"),
    }
    for name, title, section in zip(names, plain, content["sections"]):
        files[f"{name}.xhtml"] = page(title, to_xhtml(section))

    points = "".join(
        f'<navPoint id="n{i}" playOrder="{i}"><navLabel><text>{html.escape(t)}</text></navLabel><content src="{n}.xhtml"/></navPoint>'
        for i, (n, t) in enumerate(zip(["contents"] + names, ["Table of contents"] + plain), start=1))
    files["toc.ncx"] = (
        '<?xml version="1.0" encoding="utf-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head>'
        f'<meta name="dtb:uid" content="{book_id}"/></head><docTitle><text>{book_title}</text></docTitle><navMap>{points}</navMap></ncx>')

    chapters = ["contents"] + names
    files["book.opf"] = (
        '<?xml version="1.0" encoding="utf-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="id">{book_id}</dc:identifier><dc:title>{book_title}</dc:title><dc:language>en</dc:language>'
        f'<dc:creator>arXiv daily digest</dc:creator><dc:date>{now:%Y-%m-%d}</dc:date>'
        f'<meta property="dcterms:modified">{now:%Y-%m-%dT%H:%M:%SZ}</meta></metadata><manifest>'
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/><item id="css" href="style.css" media-type="text/css"/>'
        + "".join(f'<item id="{c}" href="{c}.xhtml" media-type="application/xhtml+xml"/>' for c in chapters)
        + '</manifest><spine toc="ncx">' + "".join(f'<itemref idref="{c}"/>' for c in chapters) + "</spine></package>")

    container = ('<?xml version="1.0"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                 '<rootfile full-path="OEBPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
    with zipfile.ZipFile(epub_path, "w", zipfile.ZIP_DEFLATED) as book:
        # The EPUB standard wants this file first and uncompressed.
        book.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        book.writestr("META-INF/container.xml", container)
        for name, text in files.items():
            book.writestr(f"OEBPS/{name}", text)
