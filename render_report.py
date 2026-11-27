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
from typing import Dict, List, Tuple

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
) -> str:
    out: List[str] = []
    in_fence = False

    for line in text.splitlines(keepends=True):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue

        if in_fence:
            out.append(line)
            continue

        stripped = line.rstrip("\r\n")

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

        line = CITE_RE.sub(cite_sub, line)
        line = FIG_REF_RE.sub(fig_sub, line)
        line = TBL_REF_RE.sub(tbl_sub, line)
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

def inject_crossrefs(rendered: str, figs: Dict[str, int], tables: Dict[str, int]) -> str:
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

CSS += PAGE_BUDGET_CSS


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

    rendered_sections: List[str] = []

    for filename, title in zip(SECTION_FILES, SECTION_TITLES):
        raw = (base / filename).read_text(encoding="utf-8")
        raw = re.sub(r"\A\s*# [^\n]*\n", "", raw)    # the title is added below
        pre = preprocess(
            raw,
            cite_numbers, cite_order,
            fig_numbers, fig_order,
            tbl_numbers, tbl_order,
        )
        rendered = MD(pre)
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

    undefined = [key for key in cite_order if key not in refs]
    if undefined:
        errors.append("Undefined citation(s): " + ", ".join(f"[^{k}]" for k in undefined))

    combined = inject_crossrefs(combined, fig_numbers, tbl_numbers)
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
