"""Turn the matched papers into a PDF: TeX -> HTML (pandoc) -> PDF (Chrome)."""

import html
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from zotero_data import page_url

NO_CONCLUSION = "No clear summary/conclusion section was automatically extracted."

# Shorthands that journal classes define and pandoc does not know.
COMMON_MACROS = r"""
\providecommand{\micron}{\ensuremath{\mu\mathrm{m}}}
\providecommand{\um}{\ensuremath{\mu\mathrm{m}}}
\providecommand{\msun}{\ensuremath{M_\odot}}
\providecommand{\Msun}{\ensuremath{M_\odot}}
\providecommand{\lsun}{\ensuremath{L_\odot}}
\providecommand{\Lsun}{\ensuremath{L_\odot}}
\providecommand{\rsun}{\ensuremath{R_\odot}}
\providecommand{\Rsun}{\ensuremath{R_\odot}}
\providecommand{\mearth}{\ensuremath{M_\oplus}}
\providecommand{\Mearth}{\ensuremath{M_\oplus}}
\providecommand{\rearth}{\ensuremath{R_\oplus}}
\providecommand{\Rearth}{\ensuremath{R_\oplus}}
\providecommand{\mjup}{\ensuremath{M_\mathrm{Jup}}}
\providecommand{\Mjup}{\ensuremath{M_\mathrm{Jup}}}
\providecommand{\arcsec}{\ensuremath{^{\prime\prime}}}
\providecommand{\arcmin}{\ensuremath{^{\prime}}}
\providecommand{\degr}{\ensuremath{^{\circ}}}
\providecommand{\farcs}{\ensuremath{.\!^{\prime\prime}}}
\providecommand{\kms}{\ensuremath{\mathrm{km\,s^{-1}}}}
\providecommand{\ion}[2]{#1\,\textsc{#2}}
"""

CSS = """
@page { size: A4; margin: 18mm 18mm 20mm;
        @bottom-center { content: counter(page) " / " counter(pages);
                         font: 8.5pt sans-serif; color: #666; } }
body { font: 10.5pt/1.5 "DejaVu Serif", "Liberation Serif", Georgia, serif; color: #1a1a1a; margin: 0;
       overflow-wrap: break-word; }
h1, h2, h3, .meta, .toc small, .sub { font-family: "DejaVu Sans", "Liberation Sans", Arial, sans-serif; }
h1 { font-size: 19pt; line-height: 1.25; margin: 0 0 2mm; }
h2 { font-size: 13.5pt; line-height: 1.35; color: #27408b; margin: 0 0 3mm; }
h3 { font-size: 10pt; margin: 5mm 0 1.5mm; break-after: avoid; }
p { margin: 0 0 2.5mm; }
a { color: #27408b; text-decoration: none; }
.back { margin-top: 5mm; font: 9pt "DejaVu Sans", "Liberation Sans", Arial, sans-serif; }
.zotero { display: inline-block; font: 8.5pt "DejaVu Sans", "Liberation Sans", Arial, sans-serif;
          border: 0.8pt solid #27408b; border-radius: 9pt; padding: 0.8mm 3mm; margin-bottom: 1mm; }
a.url { text-decoration: underline; }
.sub { color: #555; font-size: 9.5pt; margin-bottom: 6mm; }
.toc li { margin-bottom: 2.5mm; break-inside: avoid; }
.toc small { color: #555; font-size: 8pt; }
.paper { break-before: page; }
.meta { font-size: 8.5pt; line-height: 1.55; color: #444; border-left: 2.5pt solid #27408b;
        padding-left: 3mm; margin-bottom: 4mm; }
.cite { color: #777; font-size: 0.82em; }
.raw { white-space: pre-wrap; }
math { font-family: "Latin Modern Math", "STIX Two Math", math; font-size: 1.15em; }
"""


TRAILING_SPACE = r"(?:\\?\s)+$"  # "\ " just before the closing $ confuses pandoc


def modernise_fonts(math: str) -> str:
    """Rewrite old font switches, M_{\\rm Jup} -> M_{\\mathrm{Jup}}, for pandoc."""
    switch = re.compile(r"\\(rm|bf|it|sf|tt|cal)(?![A-Za-z])\s*")
    match = switch.search(math)
    while match:
        depth, end = 0, len(math)
        for pos in range(match.end(), len(math)):
            if math[pos] in "{}" and math[pos - 1] != "\\":
                depth += 1 if math[pos] == "{" else -1
                if depth < 0:
                    end = pos
                    break
        body = math[match.end():end].strip()
        math = f"{math[:match.start()]}\\math{match.group(1)}{{{body}}}{math[end:]}"
        match = switch.search(math)
    return math


def chemistry_to_math(match) -> str:
    """\\ce{N2D+} -> N_2D^+ (pandoc silently drops \\ce)."""
    body = match.group(1).replace("->", r"\rightarrow ").replace("$", "")
    body = re.sub(r"(?<=[A-Za-z)\]])(\d+)", r"_{\1}", body)
    body = re.sub(r"(?<=[A-Za-z0-9)}\]])([+-])(?=\s|$)", r"^{\1}", body)
    body = re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z])", r"\\text{-}", body)
    return rf"\ensuremath{{\mathrm{{{body}}}}}"


def modernise_tex(tex: str) -> str:
    tex = re.sub(r"\\ce\s*\{((?:[^{}]|\{[^{}]*\})*)\}", chemistry_to_math, tex)
    return re.sub(r"(?<!\\)\$([^$]+)(?<!\\)\$",
                  lambda m: f"${re.sub(TRAILING_SPACE, '', modernise_fonts(m.group(1))).strip()}$", tex)


def extract_macros(tex: str) -> str:
    """Collect the paper's own \\newcommand-style definitions."""
    tex = re.sub(r"(?<!\\)%.*", "", tex)
    found = []
    starts = re.compile(
        r"\\(?:(?:re)?newcommand|providecommand|DeclareMathOperator)\*?\s*\{?\s*\\[A-Za-z]+\s*\}?"
        r"\s*(?:\[\d\]\s*)?(?:\[[^\]]*\]\s*)?(?=\{)"
        r"|\\def\s*\\[A-Za-z]+\s*(?:#\d)*\s*(?=\{)"
    )
    for match in starts.finditer(tex):
        depth = 0
        for pos in range(match.end(), min(len(tex), match.end() + 1500)):
            if tex[pos - 1] != "\\" and tex[pos] in "{}":
                depth += 1 if tex[pos] == "{" else -1
                if depth == 0:
                    found.append(tex[match.start():pos + 1])
                    break
    # A subscript or superscript such as M_{\rm Jup} can only be maths.
    return "\n".join(
        re.sub(r"([_^]\s*)(\{\s*\\(?:rm|bf|it|sf|tt|cal)(?![A-Za-z])[^{}]*\})",
               lambda m: m.group(1) + modernise_fonts(m.group(2)), macro)
        for macro in found
    )


# Commands that carry no text, so losing them does not matter.
HARMLESS = re.compile(
    r"\\(?:[vh]space|vfill|hfill|noindent|indent|centering|small|large|footnotesize|normalsize|"
    r"newpage|clearpage|pagebreak|linebreak|break|smallskip|medskip|bigskip|setlength|"
    r"addtolength|setcounter|FloatBarrier|label|graphicspath|protect|xspace|sloppy|"
    r"par|raggedright|input|include|begingroup|endgroup|color|def|let|setlist|itemsep|"
    r"parskip|parsep|topsep|twocolumn|onecolumn|balance|allowbreak|nolinebreak|"
    r"addcontentsline|phantomsection|nocite|relax|bibliographystyle|bibliography|"
    r"DeclareMathOperator|usepackage|RequirePackage)(?![A-Za-z])"
)


def run_pandoc(text: str, source_format: str):
    """Returns (html or None, commands pandoc had to leave out)."""
    # --sandbox stops \input etc. in a paper from reading files on this machine.
    try:
        result = subprocess.run(
            ["pandoc", "--sandbox", "-f", source_format, "-t", "html", "--mathml", "--wrap=none", "--verbose"],
            input=text, capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
    except subprocess.TimeoutExpired:
        return None, []
    if result.returncode != 0 or not result.stdout.strip():
        return None, []
    skipped = re.findall(r"Skipped '(\\[A-Za-z]+)", result.stderr)
    return result.stdout, sorted({c for c in skipped if not HARMLESS.match(c)})


def tidy(fragment: str) -> str:
    """Make pandoc's citations and cross-references readable; drop images."""
    fragment = re.sub(
        r'<span class="citation" data-cites="([^"]*)">.*?</span>',
        lambda m: f'<span class="cite">[{"; ".join(m.group(1).split())}]</span>',
        fragment, flags=re.DOTALL,
    )
    fragment = re.sub(r'<a href="#[^"]*"[^>]*data-reference[^>]*>.*?</a>',
                      '<span class="cite">[ref]</span>', fragment, flags=re.DOTALL)
    fragment = re.sub(r"<img\b[^>]*>", "", fragment)
    # Avoid clashes with the ids used by the table of contents.
    return re.sub(r'\sid="[^"]*"', "", fragment)


def tex_to_html(tex: str, macros: str = "") -> str:
    tex = modernise_tex(tex)
    for definitions in (modernise_tex(macros) + COMMON_MACROS, COMMON_MACROS):
        result, skipped = run_pandoc(definitions + "\n\n" + tex, "latex")
        if result:
            # Say so rather than silently dropping part of a sentence.
            note = (f'<p class="cite">Some text may be missing: could not convert '
                    f'{html.escape(", ".join(skipped))}. See the PDF.</p>' if skipped else "")
            return tidy(result) + note
    return f'<p class="raw">{html.escape(tex)}</p>'


def arxiv_text_to_html(text: str) -> str:
    """Titles/abstracts: plain text with $math$, where % & # are literal."""
    text = re.sub(r"(?<!\\)([%&#])", r"\\\1", text)
    pieces = re.split(r"((?<!\\)\$[^$]+\$)", text)
    pieces[::2] = [p.replace("~", r"\textasciitilde{}") for p in pieces[::2]]  # "~3 au"
    return tex_to_html("".join(pieces))


def inline(fragment: str) -> str:
    return re.sub(r"</?p>", "", fragment).strip()


def zotero_button(arxiv_id: str) -> str:
    url = page_url(arxiv_id)
    return f'<a class="zotero" href="{html.escape(url)}">Add to Zotero</a>' if url else ""


def paper_html(entry: dict, title: str, anchor: str) -> str:
    paper = entry["paper"]
    esc = html.escape
    parts = [
        f'<section class="paper"><h2 id="{anchor}">{title}</h2><div class="meta">',
        f"<b>Authors:</b> {esc(paper.authors)}<br>",
        f"<b>Subjects:</b> {esc(paper.subjects)}<br>",
        f"<b>Matched keywords:</b> {esc(', '.join(entry['keywords']))}<br>",
        f"<b>Comments:</b> {inline(arxiv_text_to_html(paper.comments))}<br>" if paper.comments else "",
        # Full addresses, so they can be copied if a PDF viewer ignores links.
        f'<b>arXiv:</b> <a class="url" href="{esc(paper.abstract_url)}">{esc(paper.abstract_url)}</a><br>'
        f'<b>PDF:</b> <a class="url" href="{esc(paper.pdf_url)}">{esc(paper.pdf_url)}</a></div>',
        zotero_button(paper.arxiv_id),
    ]
    if entry.get("llm"):
        fragment, _ = run_pandoc(modernise_tex(entry["llm"]), "markdown-raw_html-raw_tex")
        parts.append("<h3>AI summary of the paper</h3>")
        parts.append(tidy(fragment) if fragment else f"<p>{esc(entry['llm'])}</p>")

    elif entry.get("llm_failed"):
        parts.append("<p><i>The AI summary could not be made today. The run log on GitHub says why.</i></p>")

    parts.append("<h3>Abstract</h3>" + arxiv_text_to_html(paper.abstract))

    conclusion = entry.get("conclusion_tex")
    if conclusion:
        parts.append("<h3>Summary / conclusion from the paper</h3>")
        if conclusion == NO_CONCLUSION:
            parts.append(f"<p><i>{conclusion}</i></p>")
        else:
            # The first line is the section title itself, e.g. "Conclusions".
            body = conclusion.split("\n", 1)[1] if "\n" in conclusion else conclusion
            parts.append(tex_to_html(body, extract_macros(entry.get("tex_source", ""))))
    parts.append('<p class="back"><a class="url" href="#contents">[back to the table of contents]</a></p></section>')
    return "\n".join(parts)


def find_chrome() -> str:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome",
                 "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        path = shutil.which(name)
        if path:
            return path
    raise RuntimeError("Chrome or Chromium is needed to make the PDF, but was not found.")


def build_pdf(entries: list, failed: list, pdf_path: Path, checked: int) -> None:
    if not shutil.which("pandoc"):
        raise RuntimeError("pandoc is needed to make the PDF, but was not found.")

    today = datetime.now().strftime("%A %d %B %Y")
    titles = [inline(arxiv_text_to_html(e["paper"].title)) for e in entries]
    toc, sections = [], []
    for number, (entry, title) in enumerate(zip(entries, titles), start=1):
        paper, anchor = entry["paper"], f"paper-{number}"
        first_author = paper.authors.split(",")[0]
        et_al = " et al." if "," in paper.authors else ""
        toc.append(f'<li><a href="#{anchor}">{title}</a><br><small>{html.escape(first_author)}{et_al}'
                   f' · <a class="url" href="{html.escape(paper.abstract_url)}">arXiv:{html.escape(paper.arxiv_id)}</a>'
                   f' · <a class="url" href="{html.escape(paper.pdf_url)}">PDF</a></small></li>')
        zotero = page_url(paper.arxiv_id)
        if zotero:
            toc[-1] = toc[-1].replace("</small></li>", f' · <a class="url" href="{html.escape(zotero)}">Add to Zotero</a></small></li>')
        sections.append(paper_html(entry, title, anchor))

    failed_html = ""
    if failed:
        items = "".join(f'<li><a href="{html.escape(p.abstract_url)}">{html.escape(p.title or p.arxiv_id)}</a></li>'
                        for p in failed)
        failed_html = f"<h3>Could not be read today (will be tried again)</h3><ul>{items}</ul>"

    document = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>arXiv digest {today}</title><style>{CSS}</style></head><body>
<h1 id="contents">arXiv digest</h1><div class="sub">{today} · {len(entries)} matching of {checked} new papers</div>
<ol class="toc">{"".join(toc)}</ol>{failed_html}{"".join(sections)}</body></html>"""

    pdf_path = Path(pdf_path).resolve()
    pdf_path.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        page = Path(folder) / "digest.html"
        page.write_text(document, encoding="utf-8")
        result = subprocess.run(
            [find_chrome(), "--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
             f"--user-data-dir={folder}/profile", "--no-pdf-header-footer",
             "--generate-pdf-document-outline", f"--print-to-pdf={pdf_path}", page.as_uri()],
            capture_output=True, text=True, timeout=180,
        )
    if not pdf_path.exists():
        raise RuntimeError(f"Chrome did not produce a PDF:\n{result.stderr[-2000:]}")
