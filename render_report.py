#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import html
import mimetypes
import re
import struct
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import mistune
except ImportError:
    sys.stderr.write(
        "ERROR: Python package 'mistune' is required. "
        "Install it with: python3 -m pip install -r requirements.txt\n"
    )
    raise SystemExit(3)

SECTION_FILES = [
    "report_solution_design.md",
    "report_analysis.md",
    "report_tools.md",
    "report_advanced_functionality.md",
]
SECTION_TITLES = [
    "1. Solution Design",
    "2. Analysis of the Solution",
    "3. Use of Generative AI, Tools, and Other Resources",
    "4. Advanced Functionality",
]
REFERENCE_FILE = "report_references.md"

REF_DEF_RE = re.compile(r"^\s*\[\^([A-Za-z0-9_.-]+)\]:\s*(.+?)\s*$")
CITE_RE = re.compile(r"\[\^([A-Za-z0-9_.-]+)\]")
FIG_DECL_RE = re.compile(r"^\s*\{@fig:([A-Za-z0-9_.-]+)\|(.+)\}\s*$")
TBL_DECL_RE = re.compile(r"^\s*\{@tbl:([A-Za-z0-9_.-]+)\|(.+)\}\s*$")
FIG_REF_RE = re.compile(r"\[@fig:([A-Za-z0-9_.-]+)\]")
TBL_REF_RE = re.compile(r"\[@tbl:([A-Za-z0-9_.-]+)\]")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
SUPPORTED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

def md_renderer():
    return mistune.create_markdown(
        renderer=mistune.HTMLRenderer(escape=True),
        plugins=["table", "strikethrough", "url"],
    )

MD = md_renderer()

def parse_references(text: str) -> Dict[str, str]:
    refs: Dict[str, str] = {}
    current_key = None
    current_lines: List[str] = []
    in_fence = False

    def save():
        nonlocal current_key, current_lines
        if current_key is None:
            return
        value = " ".join(x.strip() for x in current_lines if x.strip()).strip()
        if value:
            refs[current_key] = value
        current_key = None
        current_lines = []

    for raw in text.splitlines():
        if FENCE_RE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        m = REF_DEF_RE.match(line)
        if m:
            save()
            current_key = m.group(1)
            current_lines = [m.group(2)]
        elif current_key is not None:
            current_lines.append(line)

    save()
    return refs

def register(key: str, mapping: Dict[str, int], order: List[str]) -> int:
    if key not in mapping:
        mapping[key] = len(mapping) + 1
        order.append(key)
    return mapping[key]

def preprocess(
    text: str,
    cite_numbers: Dict[str, int],
    cite_order: List[str],
    fig_numbers: Dict[str, int],
    fig_order: List[str],
    tbl_numbers: Dict[str, int],
    tbl_order: List[str],
    eq_numbers: Optional[Dict[str, int]] = None,
    eq_order: Optional[List[str]] = None,
    maths: Optional[List[Tuple[bool, str, str, int]]] = None,
) -> str:
    """Turn the report's own syntax (citations, figure/table/equation labels and references,
    and $...$ / $$...$$ equations) into placeholders that survive Markdown. ``maths`` collects
    the equations of this section; without it equations are left alone."""
    if eq_numbers is None:
        eq_numbers = {}
    if eq_order is None:
        eq_order = []
    out: List[str] = []
    in_fence = False
    lines = text.splitlines(keepends=True)
    index = 0

    while index < len(lines):
        line = lines[index]
        index += 1
        if FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue

        if in_fence:
            out.append(line)
            continue

        stripped = line.rstrip("\r\n")

        # a display equation: starts with $$ and may run over several lines
        if maths is not None and stripped.lstrip().startswith("$$"):
            block = stripped.lstrip()
            while not MATH_BLOCK_RE.search(block) and index < len(lines):
                block += "\n" + lines[index].rstrip("\r\n")
                index += 1
            match = MATH_BLOCK_RE.match(block)
            if match:
                key = match.group(2)
                number = register(key, eq_numbers, eq_order) if key else 0
                maths.append((True, match.group(1), key or "", number))
                out.append("\n@@MATHBLOCK_%d@@\n\n" % (len(maths) - 1))
                if block[match.end():].strip():
                    out.append(block[match.end():] + "\n")
            else:
                out.append(block + "\n")
            continue

        m = FIG_DECL_RE.match(stripped)
        if m:
            key, caption = m.group(1), m.group(2)
            number = register(key, fig_numbers, fig_order)
            out.append(f"@@FIGDECL_{number}::{key}::{caption}@@\n")
            continue

        m = TBL_DECL_RE.match(stripped)
        if m:
            key, caption = m.group(1), m.group(2)
            number = register(key, tbl_numbers, tbl_order)
            out.append(f"@@TBLDECL_{number}::{key}::{caption}@@\n")
            continue

        def cite_sub(m):
            key = m.group(1)
            number = register(key, cite_numbers, cite_order)
            return f"@@CITE_{number}@@"

        def fig_sub(m):
            key = m.group(1)
            number = register(key, fig_numbers, fig_order)
            return f"@@FIGREF_{number}::{key}@@"

        def tbl_sub(m):
            key = m.group(1)
            number = register(key, tbl_numbers, tbl_order)
            return f"@@TBLREF_{number}::{key}@@"

        def eq_sub(m):
            key = m.group(1)
            number = register(key, eq_numbers, eq_order)
            return f"@@EQREF_{number}::{key}@@"

        if maths is not None:
            line = protect_inline_math(line, maths)
        line = CITE_RE.sub(cite_sub, line)
        line = FIG_REF_RE.sub(fig_sub, line)
        line = TBL_REF_RE.sub(tbl_sub, line)
        line = EQ_REF_RE.sub(eq_sub, line)
        out.append(line)

    return "".join(out)

def plain_reference(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[*_`~]", "", text)
    return re.sub(r"\s+", " ", text).strip()

def apply_figure_captions(rendered: str) -> str:
    patterns = [
        re.compile(
            r'<p>(<img\s+[^>]*?/?>)\s*'
            r'@@FIGDECL_(\d+)::([A-Za-z0-9_.-]+)::(.*?)@@</p>',
            re.DOTALL,
        ),
        re.compile(
            r'<p>(<img\s+[^>]*?/?>)</p>\s*'
            r'<p>@@FIGDECL_(\d+)::([A-Za-z0-9_.-]+)::(.*?)@@</p>',
            re.DOTALL,
        ),
    ]
    def repl(m):
        image = m.group(1)
        n = int(m.group(2))
        key = html.escape(m.group(3), quote=True)
        caption = html.escape(m.group(4).strip())
        return (
            f'<figure id="fig-{key}">{image}'
            f'<figcaption><strong>Figure {n}.</strong> {caption}</figcaption>'
            f'</figure>'
        )
    for pattern in patterns:
        rendered = pattern.sub(repl, rendered)
    return rendered

def apply_table_captions(rendered: str) -> str:
    pattern = re.compile(
        r'(<table>.*?</table>)\s*'
        r'<p>@@TBLDECL_(\d+)::([A-Za-z0-9_.-]+)::(.*?)@@</p>',
        re.DOTALL,
    )
    def repl(m):
        table = m.group(1)
        n = int(m.group(2))
        key = html.escape(m.group(3), quote=True)
        caption = html.escape(m.group(4).strip())
        return (
            f'<div class="table-block" id="tbl-{key}">{table}'
            f'<div class="table-caption"><strong>Table {n}.</strong> {caption}</div>'
            f'</div>'
        )
    return pattern.sub(repl, rendered)

def inject_crossrefs(rendered: str, figs: Dict[str, int], tables: Dict[str, int],
                     equations: Optional[Dict[str, int]] = None) -> str:
    for key, number in figs.items():
        rendered = rendered.replace(
            f"@@FIGREF_{number}::{key}@@",
            f'<a class="crossref" href="#fig-{html.escape(key)}">Figure {number}</a>',
        )
    for key, number in tables.items():
        rendered = rendered.replace(
            f"@@TBLREF_{number}::{key}@@",
            f'<a class="crossref" href="#tbl-{html.escape(key)}">Table {number}</a>',
        )
    for key, number in (equations or {}).items():
        rendered = rendered.replace(
            f"@@EQREF_{number}::{key}@@",
            f'<a class="crossref" href="#eq-{html.escape(key)}">Equation {number}</a>',
        )
    return rendered

def inject_citations(rendered: str, cite_order: List[str], refs: Dict[str, str]) -> str:
    for number, key in enumerate(cite_order, start=1):
        token = f"@@CITE_{number}@@"
        ref = refs.get(key, f"Undefined reference: [^{key}]")
        tip = html.escape(plain_reference(ref), quote=True)
        replacement = (
            f'<a class="citation" href="#ref-{number}" '
            f'data-reference="{tip}" '
            f'aria-label="Reference {number}: {tip}">[{number}]</a>'
        )
        rendered = rendered.replace(token, replacement)
    return rendered

def embed_images(rendered: str, base_dir: Path) -> Tuple[str, List[str]]:
    errors: List[str] = []
    pattern = re.compile(r'<img\s+src="([^"]+)"\s+alt="([^"]*)"\s*/?>')
    def repl(m):
        src = html.unescape(m.group(1))
        alt = m.group(2)
        if re.match(r"^(?:https?://|data:)", src, re.I):
            return m.group(0)
        path = (base_dir / src).resolve()
        try:
            path.relative_to(base_dir.resolve())
        except ValueError:
            errors.append(f"Image path escapes submission directory: {src}")
            return m.group(0)
        if path.suffix.lower() not in SUPPORTED_IMAGE_SUFFIXES:
            errors.append(f"Unsupported image format: {src}")
            return m.group(0)
        if not path.is_file():
            errors.append(f"Referenced image does not exist: {src}")
            return m.group(0)
        mime, _ = mimetypes.guess_type(str(path))
        mime = mime or "application/octet-stream"
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f'<img src="data:{mime};base64,{data}" alt="{alt}">'
    return pattern.sub(repl, rendered), errors

def render_references(cite_order: List[str], refs: Dict[str, str]) -> str:
    if not cite_order:
        return ""
    parts = ["<section><h2>References</h2>"]
    for number, key in enumerate(cite_order, start=1):
        ref = refs.get(key)
        if ref is None:
            continue
        body = MD(ref).strip()
        if body.startswith("<p>") and body.endswith("</p>"):
            body = body[3:-4]
        parts.append(
            f'<p id="ref-{number}" class="reference-entry">'
            f'<span class="reference-number">[{number}]</span> {body}</p>'
        )
    parts.append("</section>")
    return "\n".join(parts)

CSS = """
body {
    margin: 0;
    padding: 16px 20px;
    color: #222;
    background: #fff;
    font-family: Arial, Helvetica, sans-serif;
    line-height: 1.5;
    max-width: 920px;
}
h1, h2, h3 { line-height: 1.2; }
h1 { margin-top: 0; }
h2 { margin-top: 2rem; }
table { border-collapse: collapse; width: 100%; margin: 1rem 0 0.25rem; }
th, td { border: 1px solid #bbb; padding: 0.4rem 0.55rem; text-align: left; }
th { background: #f4f4f4; }
figure { margin: 1rem 0 1.5rem; }
figure img { max-width: 100%; height: auto; display: block; }
figcaption, .table-caption { margin-top: 0.35rem; font-size: 0.92rem; }
.table-block { margin: 1rem 0 1.5rem; }
pre { overflow-x: auto; background: #f5f5f5; padding: 0.75rem; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.citation { position: relative; color: inherit; text-decoration: none; white-space: nowrap; }
.citation:hover, .citation:focus { text-decoration: underline; }
.citation:hover::after, .citation:focus::after {
    content: attr(data-reference);
    position: absolute;
    z-index: 100;
    left: 0;
    bottom: calc(100% + 6px);
    width: min(420px, 70vw);
    padding: 0.55rem 0.65rem;
    background: #222;
    color: #fff;
    border-radius: 3px;
    box-shadow: 0 2px 8px rgba(0,0,0,.2);
    font-size: 0.82rem;
    line-height: 1.35;
    white-space: normal;
}
.crossref { color: inherit; text-decoration: underline; }
.reference-number { font-weight: 600; }
.validation-error { color: #a00000; font-weight: 600; }
"""

# ---- BEGIN PAGE BUDGET (this block is identical in render_report.py and render_report_marking.py) ----
#
# Each report section may fill one page. Counting lines by eye is hard, so the renderer estimates
# how many lines each section uses and shows it. The estimate is deliberately simple and a little
# generous: a printed page holds about 55 lines, and the limit is 40.
#
#   paragraph        ceil(characters / 120) lines
#   heading          1 line (a section's own title is free)
#   list             each item ceil((characters + 4) / 120) lines
#   code block       1 line per line of code (long lines wrap at 110 characters)
#   table            1 line per row (more if a cell wraps), plus its caption
#   figure           its height at 28 pixels per line, plus its caption
#                    (the text width is 920 pixels: Gradescope's 960-pixel box less the page's
#                    20-pixel side padding; wider images are scaled down to it)
#
PAGE_LINES = 40
CHARS_PER_LINE = 120
CODE_CHARS_PER_LINE = 110
LINE_PIXELS = 28
PAGE_WIDTH_PIXELS = 920
UNKNOWN_IMAGE_LINES = 12
_VOID_TAGS = {"img", "br", "hr", "input", "meta", "link", "wbr"}


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def image_size(data: bytes):
    """Return (width, height) in pixels of a PNG, GIF, JPEG or WebP image, or None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        return struct.unpack("<HH", data[6:10])
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker == 0xFF:
                i += 1
            elif marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
                i += 2
            elif 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                height, width = struct.unpack(">HH", data[i + 5:i + 9])
                return width, height
            else:
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
        return None
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        kind = data[12:16]
        if kind == b"VP8X":
            return (1 + int.from_bytes(data[24:27], "little"),
                    1 + int.from_bytes(data[27:30], "little"))
        if kind == b"VP8 ":
            width, height = struct.unpack("<HH", data[26:30])
            return width & 0x3FFF, height & 0x3FFF
        if kind == b"VP8L":
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    return None


def _image_lines(src: str) -> int:
    """Lines taken by an embedded image (see the table above)."""
    match = re.match(r"data:[^;,]*;base64,(.*)$", src, re.S)
    size = None
    if match:
        try:
            size = image_size(base64.b64decode(match.group(1)))
        except ValueError:
            size = None
    if not size or not size[0] or not size[1]:
        return UNKNOWN_IMAGE_LINES
    width, height = size
    shown_height = height * min(width, PAGE_WIDTH_PIXELS) / width
    return max(1, _ceil_div(int(shown_height), LINE_PIXELS))


class _SectionMeasurer(HTMLParser):
    """Splits one section's HTML into top-level blocks and estimates the lines of each.

    ``blocks`` holds (raw html, lines, kind) where kind is "text", "table" or "figure"; the
    whitespace between blocks is kept with kind None and zero lines.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.blocks: List[Tuple[str, int, object]] = []
        self.depth = 0
        self._begin()

    def _begin(self) -> None:
        self.raw: List[str] = []
        self.tag = ""
        self.classes: List[str] = []
        self.text: List[str] = []
        self.items: List[int] = []
        self.item_text: List[List[str]] = []
        self.rows: List[List[int]] = []
        self.row: List[int] = []
        self.cell = None
        self.caption: List[str] = []
        self.in_caption = False
        self.image_lines = 0

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if self.depth == 0:
            self._begin()
            self.tag = tag
            self.classes = (attributes.get("class") or "").split()
        self.raw.append(self.get_starttag_text())
        if tag == "li":
            self.item_text.append([])
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.cell = []
        elif tag == "img":
            self.image_lines += _image_lines(attributes.get("src") or "")
        elif tag == "figcaption" or "table-caption" in (attributes.get("class") or ""):
            self.in_caption = True
        elif tag == "br":
            self._add_text(" ")
        if tag in _VOID_TAGS:
            if self.depth == 0:
                self._finish()
        else:
            self.depth += 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        self.raw.append("</%s>" % tag)
        self.depth = max(0, self.depth - 1)
        if tag == "li" and self.item_text:
            self.items.append(len(" ".join("".join(self.item_text.pop()).split())))
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(len(" ".join("".join(self.cell).split())))
            self.cell = None
        elif tag == "tr":
            self.rows.append(self.row)
        elif tag in ("figcaption", "div") and self.in_caption:
            self.in_caption = False
        if self.depth == 0 and self.tag:
            self._finish()

    def _add_text(self, text: str) -> None:
        if self.cell is not None:
            self.cell.append(text)
        elif self.item_text:
            self.item_text[-1].append(text)
        elif self.in_caption:
            self.caption.append(text)
        else:
            self.text.append(text)

    def handle_data(self, data):
        if self.depth == 0:
            self.blocks.append((data, 0, None))
            return
        self.raw.append(data)
        self._add_text(data)

    def handle_entityref(self, name):
        self._keep("&%s;" % name, "x")

    def handle_charref(self, name):
        self._keep("&#%s;" % name, "x")

    def handle_comment(self, data):
        self._keep("<!--%s-->" % data, "")

    def _keep(self, raw: str, counted: str) -> None:
        """Keep raw html as it is; ``counted`` is what it adds to the text length."""
        if self.depth == 0:
            self.blocks.append((raw, 0, None))
        else:
            self.raw.append(raw)
            self._add_text(counted)

    def _finish(self) -> None:
        text = " ".join("".join(self.text).split())
        caption = " ".join("".join(self.caption).split())
        caption_lines = _ceil_div(len(caption), CHARS_PER_LINE) if caption else 0
        kind = "text"
        if self.tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            lines = 1
        elif self.tag in ("ul", "ol"):
            lines = sum(max(1, _ceil_div(n + 4, CHARS_PER_LINE)) for n in self.items)
        elif self.tag == "pre":
            code = "".join(self.text).rstrip("\n").split("\n")
            lines = sum(max(1, _ceil_div(len(line), CODE_CHARS_PER_LINE)) for line in code)
        elif self.tag == "figure" or (self.image_lines and not text):
            kind, lines = "figure", self.image_lines + caption_lines
        elif self.tag == "table" or "table-block" in self.classes:
            kind = "table"
            lines = caption_lines
            for row in self.rows:
                width = CHARS_PER_LINE / max(1, len(row))
                lines += max([1] + [_ceil_div(n, max(1, int(width))) for n in row])
        elif "math-block" in self.classes:
            tall = any(name in "".join(self.raw) for name in ("mfrac", "mop", "msqrt"))
            lines = 3 if tall else 2
        elif self.tag == "hr":
            lines = 1
        else:
            lines = max(1, _ceil_div(len(text), CHARS_PER_LINE)) + self.image_lines
        self.blocks.append(("".join(self.raw), lines, kind))
        self.tag = ""


def measure_section(section_html: str):
    """Return the (raw html, lines, kind) blocks of one section's HTML."""
    measurer = _SectionMeasurer()
    measurer.feed(section_html)
    measurer.close()
    return measurer.blocks


def apply_page_budget(combined: str):
    """Mark what does not fit on each section's page; return (new html, usage per section)."""
    usage = []

    def one_section(match):
        used = {"text": 0, "table": 0, "figure": 0}
        total = 0
        out = []
        marked = False
        title_seen = False
        for raw, lines, kind in measure_section(match.group(2)):
            if kind is None:
                out.append(raw)
                continue
            if not title_seen and re.match(r"<h[1-6]\b", raw):
                lines = 0       # the section's own title heading is not counted
            title_seen = True
            if total + lines > PAGE_LINES:
                if not marked:
                    out.append('<div class="page-limit-marker">Page limit: the %d lines of the '
                               'page are used up before this point</div>' % PAGE_LINES)
                    marked = True
                out.append('<div class="over-page-limit">%s</div>' % raw)
            else:
                out.append(raw)
            total += lines
            used[kind] += lines
        heading = re.search(r"<h[1-6][^>]*>(.*?)</h[1-6]>", match.group(2), re.S)
        title = html.unescape(re.sub(r"<[^>]+>", "", heading.group(1))).strip() if heading \
            else "Section %d" % (len(usage) + 1)
        usage.append({"title": title, "lines": total, "text": used["text"],
                      "table": used["table"], "figure": used["figure"]})
        over = total - PAGE_LINES
        footer = ('<div class="page-usage%s">Page space used: %d of %d lines%s '
                  '(text %d, tables %d, figures %d)</div>'
                  % (" page-usage-over" if over > 0 else "", total, PAGE_LINES,
                     " - %d over" % over if over > 0 else "",
                     used["text"], used["table"], used["figure"]))
        return match.group(1) + "".join(out) + footer + match.group(3)

    combined = re.sub(r'(<section class="report-section">)(.*?)(</section>)', one_section,
                      combined, flags=re.S)
    return combined, usage


def page_budget_panel(usage) -> str:
    """The summary shown above the report: one bar per section."""
    rows = []
    for item in usage:
        over = item["lines"] - PAGE_LINES
        percent = min(100, round(100 * item["lines"] / PAGE_LINES))
        rows.append(
            '<div class="budget-row"><span class="budget-name">%s</span>'
            '<span class="budget-bar"><span class="budget-fill%s budget-w%d"></span></span>'
            '<span class="budget-count">%d / %d lines%s</span></div>'
            % (html.escape(item["title"]), " budget-fill-over" if over > 0 else "", percent,
               item["lines"], PAGE_LINES, ", %d over" % over if over > 0 else ""))
    return (
        '<div class="page-budget"><p class="page-budget-title"><strong>Page space.</strong> '
        'Each section may fill one page: %d lines, counting text, tables and figures. These '
        'are estimates (about %d characters per line, a figure counts its height at about %d '
        'pixels per line). Anything that does not fit is shaded red in the section.</p>%s</div>'
        % (PAGE_LINES, CHARS_PER_LINE, LINE_PIXELS, "".join(rows)))


PAGE_BUDGET_CSS = """
.page-budget { border: 1px solid #bbb; background: #fafafa; padding: 0.6rem 0.8rem; margin: 0 0 1.5rem; }
.page-budget-title { margin: 0 0 0.5rem; font-size: 0.92rem; }
.budget-row { margin: 0.2rem 0; }
.budget-name { display: inline-block; width: 22rem; max-width: 100%; vertical-align: middle; }
.budget-bar { display: inline-block; width: 14rem; height: 0.9rem; background: #e6e6e6; vertical-align: middle; }
.budget-fill { display: block; height: 100%; background: #5cb85c; }
.budget-fill-over { background: #d9534f; }
.budget-count { display: inline-block; margin-left: 0.6rem; vertical-align: middle; }
.page-usage { margin: 1rem 0 2.5rem; padding-top: 0.4rem; border-top: 1px dashed #bbb; font-size: 0.9rem; color: #333; }
.page-usage-over { color: #a00000; font-weight: 600; }
.over-page-limit { background: #fdeeee; border-left: 4px solid #d9534f; padding-left: 0.6rem; }
.page-limit-marker { margin: 1rem 0 0.4rem; padding: 0.2rem 0.5rem; background: #d9534f; color: #fff; font-size: 0.85rem; font-weight: 600; }
"""
PAGE_BUDGET_CSS += "".join(".budget-w%d { width: %d%%; }\n" % (n, n) for n in range(101))
# ---- END PAGE BUDGET ----

# ---- BEGIN MATH (this block is identical in render_report.py and render_report_marking.py) ----
#
# Equations. LaTeX written between $...$ (inside a line) or $$...$$ (on its own) is turned into
# plain HTML and CSS: fractions, roots, superscripts, subscripts, Greek letters, sums and so on.
# No script, font download or image is used, so the same markup works in a browser and in
# Gradescope's results page. Only the commonly used part of LaTeX is supported; anything else is
# reported as an error that names the command.
#
#   Inline:    The utilisation is $u = \frac{used}{heap}$.
#   Display:   $$ \frac{1}{n}\sum_{i=1}^{n} x_i $$
#   Numbered:  $$ u = \frac{used}{heap} $$ {@eq:utilisation}     refer to it with [@eq:utilisation]

import html as _html

MATH_INLINE_RE = re.compile(r"(?<![\\$])\$(?=[^\s$])((?:[^$\\\n]|\\.)+?)(?<=[^\s\\])\$(?![0-9$])")
EQ_REF_RE = re.compile(r"\[@eq:([A-Za-z0-9_.-]+)\]")
MATH_BLOCK_RE = re.compile(r"\$\$(.+?)\$\$[ \t]*(?:\{@eq:([A-Za-z0-9_.-]+)\})?", re.DOTALL)
CODE_SPAN_RE = re.compile(r"(`+).*?\1")


class MathError(ValueError):
    pass


def _spread(names: str, symbols: str) -> Dict[str, str]:
    return dict(zip(names.split(), symbols))


_MATH_GREEK = _spread(
    "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma tau "
    "upsilon phi chi psi omega varepsilon vartheta varphi varrho varsigma",
    "αβγδεζηθικλμνξπρστυφχψωεϑφϱς")
_MATH_UPPER = _spread("Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega", "ΓΔΘΛΞΠΣΥΦΨΩ")
_MATH_BINARY = {
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "ast": "∗", "circ": "∘",
    "cup": "∪", "cap": "∩", "oplus": "⊕", "otimes": "⊗", "land": "∧", "lor": "∨", "setminus": "∖",
}
_MATH_RELATION = {
    "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠", "approx": "≈",
    "equiv": "≡", "sim": "∼", "propto": "∝", "ll": "≪", "gg": "≫", "in": "∈", "notin": "∉",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇", "to": "→", "rightarrow": "→",
    "leftarrow": "←", "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔",
    "leftrightarrow": "↔", "mapsto": "↦", "mid": "∣", "parallel": "∥", "perp": "⊥", "cong": "≅",
}
_MATH_ORDINARY = {
    "infty": "∞", "partial": "∂", "nabla": "∇", "forall": "∀", "exists": "∃", "emptyset": "∅",
    "neg": "¬", "angle": "∠", "prime": "′", "degree": "°", "ldots": "…", "cdots": "⋯",
    "dots": "…", "ell": "ℓ", "hbar": "ℏ", "lbrace": "{", "rbrace": "}", "backslash": "\\",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "langle": "⟨", "rangle": "⟩",
    "%": "%", "$": "$", "&": "&", "#": "#", "_": "_", "{": "{", "}": "}", "|": "∥",
}
_MATH_SPACES = {",": "\u2009", ":": "\u2005", ";": "\u2004", " ": "\u00a0", "quad": "\u2003",
                "qquad": "\u2003\u2003", "!": ""}
_MATH_FUNCTIONS = {"log", "ln", "lg", "sin", "cos", "tan", "exp", "gcd", "det", "arg", "deg", "Pr"}
_MATH_LIMIT_FUNCTIONS = {"lim", "min", "max", "sup", "inf"}      # their limits sit below in a display
_MATH_BIG = {"sum": "∑", "prod": "∏", "int": "∫", "oint": "∮"}   # sum and prod take stacked limits
_MATH_ACCENTS = {"hat": "\u0302", "tilde": "\u0303", "vec": "\u20d7", "dot": "\u0307", "ddot": "\u0308"}
_MATH_IGNORED = {"displaystyle", "textstyle", "scriptstyle", "limits", "nolimits", "not",
                 "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr"}
_MATH_BLACKBOARD = _spread("R N Z Q C", "ℝℕℤℚℂ")


class _MathParser:
    """A small recursive-descent parser for the LaTeX subset above; it writes HTML directly."""

    def __init__(self, tokens: List[str], display: bool) -> None:
        self.tokens = tokens
        self.pos = 0
        self.display = display

    # -- token helpers ------------------------------------------------------
    def peek(self) -> str:
        while self.pos < len(self.tokens) and self.tokens[self.pos].isspace():
            self.pos += 1
        return self.tokens[self.pos] if self.pos < len(self.tokens) else ""

    def take(self) -> str:
        token = self.peek()
        if not token:
            raise MathError("the formula ends too early")
        self.pos += 1
        return token

    def raw_group(self) -> str:
        """The text of a {...} group, kept as written (for \\text and friends)."""
        if self.take() != "{":
            raise MathError("expected '{'")
        depth, parts = 1, []
        while self.pos < len(self.tokens):
            token = self.tokens[self.pos]
            self.pos += 1
            depth += (token == "{") - (token == "}")
            if depth == 0:
                return "".join(parts)
            parts.append(token)
        raise MathError("missing '}'")

    def group(self) -> str:
        if self.take() != "{":
            raise MathError("expected '{'")
        result = self.sequence(closing=True)
        if self.take() != "}":
            raise MathError("missing '}'")
        return result

    def argument(self) -> str:
        """A {group} or a single symbol, as in \\frac{a}{b} or \\frac12 or x^2."""
        if self.peek() == "{":
            return self.group()
        if self.peek() in ("", "}", "^", "_"):
            raise MathError("an argument is missing")
        return self.atom("start")[0]

    # -- structure ----------------------------------------------------------
    def sequence(self, closing: bool = False) -> str:
        out: List[str] = []
        previous = "start"
        while True:
            token = self.peek()
            if token == "":
                if closing:
                    raise MathError("missing '}'")
                break
            if token == "}":
                if closing:
                    break
                raise MathError("unmatched '}'")
            if token in ("^", "_"):
                piece, kind = "", "ordinary"
            else:
                piece, kind = self.atom(previous)
            out.append(self.scripts(piece, kind))
            previous = kind
        return "".join(out)

    def scripts(self, base: str, kind: str) -> str:
        sub = sup = None
        while self.peek() in ("^", "_"):
            marker = self.take()
            value = self.argument()
            if marker == "^":
                if sup is not None:
                    raise MathError("double superscript")
                sup = value
            else:
                if sub is not None:
                    raise MathError("double subscript")
                sub = value
        if sub is None and sup is None:
            return base
        if kind == "limits" and self.display:
            return ('<span class="mop">%s<span class="%s">%s</span>%s</span>'
                    % ('<span class="mlim">%s</span>' % sup if sup else "",
                       "mbig" if base in ("∑", "∏") else "mlead", base,
                       '<span class="mlim">%s</span>' % sub if sub else ""))
        if sub is not None and sup is not None:
            return '%s<span class="mss"><span class="msp">%s</span><span class="msb">%s</span></span>' % (base, sup, sub)
        if sup is not None:
            return '%s<sup class="msup">%s</sup>' % (base, sup)
        return '%s<sub class="msub">%s</sub>' % (base, sub)

    # -- one symbol or command ---------------------------------------------
    def operator(self, text: str, css: str, previous: str) -> Tuple[str, str]:
        unary = previous in ("start", "binary", "relation", "open")
        if css == "mo" and unary and text in ("−", "±", "∓"):
            return '<span class="mu">%s</span>' % text, "ordinary"
        return '<span class="%s">%s</span>' % (css, text), "binary" if css == "mo" else "relation"

    def atom(self, previous: str) -> Tuple[str, str]:
        token = self.take()
        esc = _html.escape
        if token == "{":
            self.pos -= 1
            return self.group(), "ordinary"
        if token.startswith("\\"):
            return self.command(token[1:], previous)
        if token.isalpha():
            return '<span class="mi">%s</span>' % token, "ordinary"
        if token.isdigit():
            return token, "ordinary"
        if token == "+":
            return self.operator("+", "mo", previous)
        if token == "-":
            return self.operator("−", "mo", previous)
        if token == "*":
            return self.operator("∗", "mo", previous)
        if token in ("=", "<", ">"):
            return self.operator(esc(token), "mrel", previous)
        if token == ",":
            nxt = self.tokens[self.pos] if self.pos < len(self.tokens) else ""
            return "," if nxt.isdigit() else ",\u2009", "ordinary"
        if token in "([":
            return token, "open"
        if token in ")]":
            return token, "close"
        if token == "'":
            return "′", "ordinary"
        if token == "&":
            raise MathError("alignment with '&' is not supported; write each line as its own equation")
        if token in ".:;/|!?@":
            return esc(token), "ordinary"
        raise MathError("unsupported character %r" % token)

    def delimiter(self, side: str) -> Tuple[str, str]:
        token = self.take()
        if token == ".":
            return "", "ordinary"
        if token.startswith("\\"):
            token = token[1:]
            text = _MATH_ORDINARY.get(token)
            if text is None:
                raise MathError("unsupported delimiter \\%s" % token)
            return '<span class="mdel">%s</span>' % text, side
        return '<span class="mdel">%s</span>' % _html.escape(token), side

    def command(self, name: str, previous: str) -> Tuple[str, str]:
        if name in _MATH_GREEK:
            return '<span class="mi">%s</span>' % _MATH_GREEK[name], "ordinary"
        if name in _MATH_UPPER:
            return _MATH_UPPER[name], "ordinary"
        if name in _MATH_BINARY:
            return self.operator(_MATH_BINARY[name], "mo", previous)
        if name in _MATH_RELATION:
            return self.operator(_MATH_RELATION[name], "mrel", previous)
        if name in _MATH_ORDINARY:
            return _MATH_ORDINARY[name], "ordinary"
        if name in _MATH_SPACES:
            return _MATH_SPACES[name], "ordinary"
        if name in _MATH_IGNORED:
            return "", previous
        if name in _MATH_FUNCTIONS:
            return '<span class="mf">%s</span>' % name, "function"
        if name in _MATH_LIMIT_FUNCTIONS:
            return '<span class="mf">%s</span>' % name, "limits"
        if name in _MATH_BIG:
            return _MATH_BIG[name], "limits" if name in ("sum", "prod") else "ordinary"
        if name in ("left", "bigl", "Bigl"):
            return self.delimiter("open")
        if name in ("right", "bigr", "Bigr"):
            return self.delimiter("close")
        if name in ("frac", "dfrac", "tfrac", "binom"):
            top, bottom = self.argument(), self.argument()
            fraction = ('<span class="mfrac"><span class="mnum%s">%s</span><span class="mden">%s</span></span>'
                        % (" mnl" if name == "binom" else "", top, bottom))
            return ("(%s)" % fraction if name == "binom" else fraction), "ordinary"
        if name == "sqrt":
            index = ""
            if self.peek() == "[":
                self.pos += 1
                start = self.pos
                while self.pos < len(self.tokens) and self.tokens[self.pos] != "]":
                    self.pos += 1
                inner = _MathParser(self.tokens[start:self.pos], self.display).sequence()
                self.pos += 1
                index = '<sup class="msup">%s</sup>' % inner
            return '%s<span class="msqrt">√<span class="mrad">%s</span></span>' % (index, self.argument()), "ordinary"
        if name in ("overline", "bar"):
            return '<span class="mover">%s</span>' % self.argument(), "ordinary"
        if name == "underline":
            return '<span class="munder">%s</span>' % self.argument(), "ordinary"
        if name in _MATH_ACCENTS:
            inner = self.argument()
            letter = re.fullmatch(r'<span class="mi">(.)</span>', inner)
            if not letter:
                raise MathError("\\%s works on a single letter only" % name)
            return '<span class="mi">%s%s</span>' % (letter.group(1), _MATH_ACCENTS[name]), "ordinary"
        if name in ("text", "textrm", "mbox", "mathrm", "textsf", "mathsf", "mathtt", "texttt"):
            return '<span class="mr">%s</span>' % _html.escape(self.raw_group()), "ordinary"
        if name == "operatorname":
            return '<span class="mf">%s</span>' % _html.escape(self.raw_group()), "function"
        if name in ("mathbf", "textbf", "boldsymbol", "bm"):
            return '<span class="mb">%s</span>' % self.group(), "ordinary"
        if name in ("mathit", "textit", "mathcal", "mathscr"):
            return '<span class="mi">%s</span>' % _html.escape(self.raw_group()), "ordinary"
        if name == "mathbb":
            text = self.raw_group()
            return _MATH_BLACKBOARD.get(text, _html.escape(text)), "ordinary"
        if name in ("bmod", "mod"):
            return '<span class="mf">\u00a0mod\u00a0</span>', "ordinary"
        if name == "pmod":
            return '\u00a0(<span class="mf">mod</span>\u00a0%s)' % self.argument(), "ordinary"
        if name in ("begin", "end", "\\", "substack", "array", "matrix", "cases", "align"):
            raise MathError("\\%s (tables, cases and aligned lines) is not supported; write separate equations" % name)
        raise MathError("unsupported LaTeX command \\%s" % name)


def latex_to_html(source: str, display: bool = False) -> str:
    """HTML for a LaTeX formula (the supported subset). Raises MathError for anything else."""
    tokens = re.findall(r"\\[A-Za-z]+|\\.|[{}^_&]|\s+|.", source, re.S)
    parser = _MathParser(tokens, display)
    result = parser.sequence()
    if parser.peek() != "":
        raise MathError("unmatched '}'")
    return result


def protect_inline_math(line: str, maths: List[Tuple[bool, str, str, int]]) -> str:
    """Replace each $...$ in a line (outside `code spans`) by a placeholder and record it."""
    def store(match):
        maths.append((False, match.group(1), "", 0))
        return "@@MATH_%d@@" % (len(maths) - 1)

    pieces, position = [], 0
    for span in CODE_SPAN_RE.finditer(line):
        pieces += [MATH_INLINE_RE.sub(store, line[position:span.start()]), span.group(0)]
        position = span.end()
    pieces.append(MATH_INLINE_RE.sub(store, line[position:]))
    return "".join(pieces)


def apply_math(rendered: str, maths: List[Tuple[bool, str, str, int]], errors: List[str]) -> str:
    """Replace the @@MATH_n@@ and @@MATHBLOCK_n@@ placeholders by the formulas.

    ``maths`` holds (display, LaTeX source, label key, number) in the order they were found.
    """
    for index, (display, source, key, number) in enumerate(maths):
        try:
            body = latex_to_html(source, display)
        except MathError as exc:
            errors.append("Equation error in $%s$: %s." % (source.strip(), exc))
            body = '<span class="math-error">%s</span>' % _html.escape(source.strip())
        if not display:
            rendered = rendered.replace("@@MATH_%d@@" % index, '<span class="math">%s</span>' % body)
            continue
        label = ' id="eq-%s"' % _html.escape(key, quote=True) if key else ""
        tag = '<span class="math-num">(%d)</span>' % number if key else ""
        block = '<div class="math-block"%s><span class="math-eq">%s</span>%s</div>' % (label, body, tag)
        token = "@@MATHBLOCK_%d@@" % index
        rendered = rendered.replace("<p>%s</p>" % token, block).replace(token, block)
    return rendered


MATH_CSS = """
.math, .math-block { font-family: "Cambria Math", "STIX Two Math", "Latin Modern Math", "Times New Roman", Times, serif; }
.math { white-space: nowrap; }
.math-block { display: flex; align-items: center; margin: 0.8rem 0; font-size: 1.15em; }
.math-eq { flex: 1; text-align: center; overflow-x: auto; white-space: nowrap; }
.math-num { margin-left: 1rem; font-family: Arial, Helvetica, sans-serif; font-size: 0.87rem; }
.math-error { color: #a00000; font-family: monospace; }
.mi { font-style: italic; }
.mr, .mf { font-style: normal; }
.mf { padding-right: 0.12em; }
.mo { padding: 0 0.22em; }
.mrel { padding: 0 0.28em; }
.mu { padding: 0 0.05em 0 0; }
.mb { font-weight: bold; }
.msup, .msub { font-size: 0.72em; line-height: 0; }
.msup { vertical-align: 0.55em; }
.msub { vertical-align: -0.3em; }
.mss { display: inline-block; vertical-align: middle; font-size: 0.72em; line-height: 1.15; text-align: left; }
.msp, .msb, .mnum, .mden, .mlim, .mbig, .mlead { display: block; }
.mfrac { display: inline-block; vertical-align: middle; text-align: center; margin: 0 0.12em; }
.mnum { padding: 0 0.2em; border-bottom: 1px solid #222; }
.mnl { border-bottom: 0; }
.mden { padding: 0 0.2em; }
.mop { display: inline-block; vertical-align: middle; text-align: center; margin: 0 0.1em; }
.mlim { font-size: 0.72em; line-height: 1.1; }
.mbig { font-size: 1.35em; line-height: 1.1; }
.msqrt { white-space: nowrap; }
.mrad { border-top: 1px solid #222; padding: 0.12em 0.1em 0; }
.mdel { font-size: 1.6em; line-height: 0; vertical-align: -0.12em; }
.mover { border-top: 1px solid #222; }
.munder { border-bottom: 1px solid #222; }
"""
# ---- END MATH ----

CSS += PAGE_BUDGET_CSS
CSS += MATH_CSS


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default=".")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    base = Path(args.input_dir).resolve()
    output = Path(args.output).resolve() if args.output else base / "report.html"
    errors: List[str] = []

    for filename in SECTION_FILES + [REFERENCE_FILE]:
        if not (base / filename).is_file():
            errors.append(f"Missing required file: {filename}")

    if errors:
        for e in errors:
            print("ERROR:", e, file=sys.stderr)
        return 2

    refs = parse_references((base / REFERENCE_FILE).read_text(encoding="utf-8"))

    cite_numbers: Dict[str, int] = {}
    cite_order: List[str] = []
    fig_numbers: Dict[str, int] = {}
    fig_order: List[str] = []
    tbl_numbers: Dict[str, int] = {}
    tbl_order: List[str] = []
    eq_numbers: Dict[str, int] = {}
    eq_order: List[str] = []

    rendered_sections: List[str] = []

    for filename, title in zip(SECTION_FILES, SECTION_TITLES):
        raw = (base / filename).read_text(encoding="utf-8")
        raw = re.sub(r"\A\s*# [^\n]*\n", "", raw)    # the title is added below
        section_maths: List[Tuple[bool, str, str, int]] = []
        pre = preprocess(
            raw,
            cite_numbers, cite_order,
            fig_numbers, fig_order,
            tbl_numbers, tbl_order,
            eq_numbers, eq_order, section_maths,
        )
        rendered = MD(pre)
        rendered = apply_math(rendered, section_maths, errors)
        rendered = apply_figure_captions(rendered)
        rendered = apply_table_captions(rendered)
        rendered, image_errors = embed_images(rendered, base)
        errors.extend(image_errors)
        rendered_sections.append(
            '<section class="report-section"><h1>' + html.escape(title) + '</h1>'
            + rendered + '</section>'
        )

    combined = "\n".join(rendered_sections)

    for key in fig_numbers:
        if f'id="fig-{key}"' not in combined:
            errors.append(f"Figure reference [@fig:{key}] has no matching declaration.")
    for key in tbl_numbers:
        if f'id="tbl-{key}"' not in combined:
            errors.append(f"Table reference [@tbl:{key}] has no matching declaration.")

    for key in eq_numbers:
        if f'id="eq-{key}"' not in combined:
            errors.append(f"Equation reference [@eq:{key}] has no matching declaration.")

    undefined = [key for key in cite_order if key not in refs]
    if undefined:
        errors.append("Undefined citation(s): " + ", ".join(f"[^{k}]" for k in undefined))

    combined = inject_crossrefs(combined, fig_numbers, tbl_numbers, eq_numbers)
    combined = inject_citations(combined, cite_order, refs)
    combined, page_usage = apply_page_budget(combined)
    page_panel = page_budget_panel(page_usage)
    for item in page_usage:
        print(f"Page space: {item['title']}: {item['lines']} of {PAGE_LINES} lines")
    refs_html = render_references(cite_order, refs)

    error_html = ""
    if errors:
        error_html = '<p class="validation-error">' + html.escape(" | ".join(errors)) + "</p>"

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RetroCore Memory Manager Report</title>
<style>{CSS}</style>
</head>
<body>
{error_html}
{page_panel}
{combined}
{refs_html}
</body>
</html>
"""
    output.write_text(doc, encoding="utf-8")

    if errors:
        for e in errors:
            print("ERROR:", e, file=sys.stderr)
        return 2

    print(f"Report written to: {output}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
