"""Embedded images in the student's report.

Images reach Gradescope as ``data:`` URIs inside the report HTML, and Gradescope cuts the
middle out of any output longer than about 100,000 characters (an embedded image then fails to
load). Each report item is therefore kept under ``limit`` characters, in these steps:

1. ``prepare_images``: every image wider than the display width is cut to it. The report text is
   920 pixels wide, so the extra pixels (a phone photo has 3000-4000) are never shown and nothing
   visible is lost. A phone photo is also turned upright, because re-encoding drops the EXIF
   rotation tag. Smaller images are never enlarged or changed;
2. ``fit_to_limit``: only if the item is still too long, the largest image is compressed (the best
   JPEG quality that fits at the display width, fewer pixels only as a last resort) or replaced
   by a note;
3. ``warnings_html``: tells the student what was done to each image and how much of each
   section's output space is used, with a Low / Medium / Severe level to guide them.

Each image has an ``ImageNote`` that records what happened to it for step 3.
"""

from __future__ import annotations

import base64
import html
import io
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

REPORT_TITLE = "Your report, as it will be marked"
IMAGE = re.compile(r'<img\b[^>]*?\bsrc="data:[^;,"]*;base64,([^"]*)"[^>]*>')

# The report text is 920 pixels wide and ``figure img`` has ``max-width: 100%``, so pixels beyond
# this width are never visible.
DISPLAY_WIDTH = 920
_WIDTH_STEPS = (1.0, 0.85, 0.7, 0.55, 0.4, 0.3)     # of the display width, tried in this order
_JPEG_QUALITY = (35, 88)                            # lowest acceptable and highest useful

LOW, MEDIUM, SEVERE = "Low", "Medium", "Severe"
_RANK = {LOW: 0, MEDIUM: 1, SEVERE: 2}
# Gradescope shows output in a <pre>, which does not wrap; this makes the text wrap (the same
# declarations grader/text_html.py and the report wrapper use).
_WRAP = "white-space: normal; overflow-wrap: anywhere; word-break: break-word"
_COLOURS = {LOW: "#5cb85c", MEDIUM: "#f0ad4e", SEVERE: "#d9534f"}


@dataclass
class ImageNote:
    """What happened to one image, for the student."""

    section: str
    label: str                                # "Figure 3", or "Image" when it has no caption
    alt: str
    key: str                                  # the image's current base64 data
    original_bytes: int
    original_size: Optional[Tuple[int, int]]  # pixels, as displayed (None: could not be read)
    steps: List[str] = field(default_factory=list)
    level: str = LOW
    replaced: bool = False
    final_bytes: int = 0

    def worsen(self, level: str) -> None:
        if _RANK[level] > _RANK[self.level]:
            self.level = level


# --------------------------------------------------------------------------
# Cutting the rendered report into items
# --------------------------------------------------------------------------

def split_report(page: str) -> List[Tuple[str, str]]:
    """Cut the renderer's page into (item name, small page) pieces.

    The renderer writes the summary panel, then one ``<section class="report-section">`` per
    section, then a plain ``<section>`` of references. Each piece is a complete page with the
    renderer's full stylesheet, so it can be given inline styles on its own.
    """
    styles = "".join("<style>%s</style>" % css for css in re.findall(r"<style[^>]*>(.*?)</style>", page, re.S))
    match = re.search(r"<body[^>]*>(.*)</body>", page, re.S)
    body = match.group(1) if match else page
    pieces = [piece for piece in re.split(r"(?=<section[ >])", body) if piece.strip()]
    result: List[Tuple[str, str]] = []
    for index, piece in enumerate(pieces):
        if index == 0 and not piece.startswith("<section"):
            name = REPORT_TITLE
        else:
            heading = re.search(r"<h[12][^>]*>(.*?)</h[12]>", piece, re.S)
            title = html.unescape(re.sub(r"<[^>]+>", "", heading.group(1))).strip() if heading else "section"
            name = "Report, %s" % title
        result.append((name, "<html><head>%s</head><body>%s</body></html>" % (styles, piece)))
    return result


# --------------------------------------------------------------------------
# Notes instead of images
# --------------------------------------------------------------------------

def _placeholder(match, reason: str) -> str:
    alt = re.search(r'\balt="([^"]*)"', match.group(0))
    return ('<div style="border: 1px dashed #999; padding: 8px; color: #555; font-size: 0.92rem">'
            'Image: %s (%d KB). %s</div>'
            % ((alt.group(1) if alt else "") or "no description", len(match.group(1)) * 3 // 4096, reason))


def image_placeholders(page: str) -> str:
    """Replace each embedded image by a note."""
    reason = ("It is part of your submission, but images are not shown in this box; "
              "check it in your local preview.")
    return IMAGE.sub(lambda match: _placeholder(match, reason), page)


def _with_image(tag: str, data: bytes, mime: str) -> str:
    """The <img> tag with its embedded picture replaced."""
    encoded = base64.b64encode(data).decode("ascii")
    return re.sub(r'src="data:[^"]*"', lambda _: 'src="data:%s;base64,%s"' % (mime, encoded), tag, count=1)


# --------------------------------------------------------------------------
# Step 1: cut to the display width
# --------------------------------------------------------------------------

def prepare_images(piece: str, section: str) -> Tuple[str, List[ImageNote]]:
    """Cut every wide image to the display width; returns the new page and a note per image."""
    notes: List[ImageNote] = []

    def one(match) -> str:
        original = base64.b64decode(match.group(1))
        caption = re.match(r"\s*<figcaption[^>]*>\s*<strong>(Figure \d+)\.", match.string[match.end():])
        alt = re.search(r'\balt="([^"]*)"', match.group(0))
        note = ImageNote(section, caption.group(1) if caption else "Image",
                         html.unescape(alt.group(1)) if alt else "", match.group(1), len(original),
                         _upright_size(original))
        notes.append(note)
        capped = _cap_width(original)
        if not capped:
            return match.group(0)
        data, mime = capped
        note.steps.append("cut from %d to %d px wide (the report never shows more than %d, so "
                          "nothing visible is lost)" % (note.original_size[0], DISPLAY_WIDTH, DISPLAY_WIDTH))
        note.key = base64.b64encode(data).decode("ascii")
        return _with_image(match.group(0), data, mime)

    return IMAGE.sub(one, piece), notes


def _upright_size(data: bytes) -> Optional[Tuple[int, int]]:
    try:
        from PIL import Image
        image = Image.open(io.BytesIO(data))
        width, height = image.size
        if image.getexif().get(0x0112, 1) in (5, 6, 7, 8):      # stored sideways
            width, height = height, width
        return width, height
    except Exception:
        return None


def _cap_width(original: bytes):
    """(bytes, mime) of the image cut to the display width, or None when it is not wider, is in
    another format, would not get smaller or cannot be read."""
    try:
        from PIL import Image, ImageOps
        image = Image.open(io.BytesIO(original))
        kind = image.format
        if kind not in ("PNG", "JPEG", "WEBP") or image.width <= DISPLAY_WIDTH:
            return None
        Image.MAX_IMAGE_PIXELS = 40_000_000
        image.load()
        image = ImageOps.exif_transpose(image)      # a photo is saved upright, not by tag
        if image.width <= DISPLAY_WIDTH:            # (only after a rotation): never enlarge
            return None
        if image.mode in ("P", "PA", "1", "LA"):
            image = image.convert("RGBA" if "transparency" in image.info or image.mode in ("PA", "LA") else "RGB")
        image = image.resize((DISPLAY_WIDTH, max(1, round(image.height * DISPLAY_WIDTH / image.width))),
                             Image.LANCZOS)
        out = io.BytesIO()
        if kind == "JPEG":
            image.convert("RGB").save(out, "JPEG", quality=90, optimize=True, progressive=True)
        elif kind == "WEBP":
            image.save(out, "WEBP", quality=90)
        else:
            image.save(out, "PNG", optimize=True)
        if len(out.getvalue()) >= len(original):
            return None
        return out.getvalue(), "image/" + kind.lower()
    except Exception:       # anything unusual is left for the later steps to deal with
        return None


# --------------------------------------------------------------------------
# Step 2: compress until the item fits
# --------------------------------------------------------------------------

def _shrink(data: bytes, target_bytes: int):
    """Re-encode an image to at most target_bytes; returns (bytes, mime, details) or None when
    Pillow is missing, the image cannot be read or nothing fits. ``details`` holds the width
    used, the full (display) width and the JPEG quality (None for a PNG).

    The photo is turned upright first. It is then cut to the display width, and the best JPEG
    quality that fits is searched for. Only when even the lowest quality does not fit are the
    pixels reduced further. Drawings with few colours are kept as a palette PNG when that fits
    and is smaller than a good JPEG, as it keeps lines sharp.
    """
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return None
    Image.MAX_IMAGE_PIXELS = 40_000_000
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        image = ImageOps.exif_transpose(image)
    except Exception:       # an unreadable or hostile image is shown as a note instead
        return None
    alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    base = image.convert("RGBA" if alpha else ("L" if image.mode == "L" else "RGB"))
    full_width = min(base.width, DISPLAY_WIDTH)
    for step in _WIDTH_STEPS:
        width = max(1, int(full_width * step))
        work = base if width == base.width else base.resize(
            (width, max(1, round(base.height * width / base.width))), Image.LANCZOS)
        found = _encode_to_fit(work, alpha, target_bytes)
        if found:
            encoded, mime, quality = found
            return encoded, mime, {"width": width, "full_width": full_width, "quality": quality}
    return None


def _encode_to_fit(work, alpha: bool, target_bytes: int):
    """(bytes, mime, JPEG quality or None) of the best encoding of ``work`` that is at most
    target_bytes, or None."""
    from PIL import Image
    buffer = io.BytesIO()
    palette = work.quantize(256, method=Image.FASTOCTREE) if alpha else work.convert("RGB").quantize(256)
    palette.save(buffer, "PNG", optimize=True)
    png = buffer.getvalue()
    if alpha:
        return (png, "image/png", None) if len(png) <= target_bytes else None

    def jpeg(quality: int) -> bytes:
        out = io.BytesIO()
        work.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
        return out.getvalue()

    low, high = _JPEG_QUALITY
    if len(png) <= target_bytes and len(png) <= len(jpeg(75)):
        return png, "image/png", None    # flat colours: PNG is both smaller and sharper
    if len(jpeg(low)) > target_bytes:
        return None
    while low < high:                    # the highest quality that still fits
        middle = (low + high + 1) // 2
        if len(jpeg(middle)) <= target_bytes:
            low = middle
        else:
            high = middle - 1
    return jpeg(low), "image/jpeg", low


def _record_compression(note: ImageNote, mime: str, details: dict, size: int) -> None:
    quality = details["quality"]
    if quality is None:
        note.steps.append("converted to a 256-colour PNG to fit")
        note.worsen(MEDIUM)
    else:
        note.steps.append("compressed to JPEG quality %d to fit" % quality)
        note.worsen(LOW if quality >= 80 else MEDIUM if quality >= 60 else SEVERE)
    if details["width"] < details["full_width"]:
        note.steps.append("reduced to %d px wide" % details["width"])
        note.worsen(SEVERE)


def fit_to_limit(page: str, limit: int, notes: List[ImageNote], extra: int = 0) -> str:
    """Keep the item under ``limit`` characters: the largest image is re-encoded smaller, or
    replaced by a note, until it fits. Each report item has its own limit, so a large image in
    one section does not take space from the others. ``notes`` are updated to say what was done.
    ``extra`` counts characters that will be added later (the kit estimates the inline styles)."""
    shrunk = set()
    while len(page) + extra > limit:
        images = [match for match in IMAGE.finditer(page) if match.group(1) not in shrunk]
        if not images:
            break
        biggest = max(images, key=lambda match: len(match.group(1)))
        note = next((n for n in notes if n.key == biggest.group(1)), None)
        target_chars = len(biggest.group(1)) - (len(page) + extra - limit)
        result = _shrink(base64.b64decode(biggest.group(1)), target_chars * 3 // 4) \
            if target_chars > 4000 else None
        if result:
            data, mime, details = result
            shrunk.add(base64.b64encode(data).decode("ascii"))
            if note:
                _record_compression(note, mime, details, len(data))
                note.key = base64.b64encode(data).decode("ascii")
            page = page[:biggest.start()] + _with_image(biggest.group(0), data, mime) + page[biggest.end():]
            continue
        reason = ("It is too large to show here: Gradescope cuts off report output above about "
                  "%d KB. Make the image smaller (fewer pixels, or JPEG) to see it." % (limit // 1000))
        if note:
            note.steps.append("could not be fitted, so it was replaced by a note")
            note.worsen(SEVERE)
            note.replaced = True
        page = page[:biggest.start()] + _placeholder(biggest, reason) + page[biggest.end():]
    for note in notes:
        if not note.replaced:
            note.final_bytes = len(base64.b64decode(note.key))
    return page


# --------------------------------------------------------------------------
# Step 3: tell the student
# --------------------------------------------------------------------------

def space_level(characters: int, limit: int) -> str:
    """How close a section's output is to the limit."""
    share = characters / limit
    return LOW if share < 0.6 else MEDIUM if share < 0.9 else SEVERE


def _badge(level: str) -> str:
    return ('<span style="display: inline-block; min-width: 4.2rem; margin-right: 0.5rem; padding: 0 0.4rem; '
            'border-radius: 3px; background: %s; color: #fff; text-align: center; font-size: 0.8rem">%s</span>'
            % (_COLOURS[level], level))


def _kb(size: int) -> str:
    return "%d KB" % max(1, round(size / 1000))


def _image_parts(note: ImageNote) -> Tuple[str, str]:
    """(title, what happened) for one image, as plain text."""
    title = "%s%s (%s)" % (note.label, ' "%s"' % note.alt if note.alt else "", note.section)
    facts = []
    if note.original_size:
        facts.append("%d \u00d7 %d px" % note.original_size)
    facts.append(_kb(note.original_bytes))
    what = "; ".join(note.steps) if note.steps else "kept as submitted"
    sentence = what[0].upper() + what[1:] + "."
    if note.steps and not note.replaced:
        sentence += " Now %s." % _kb(note.final_bytes)
    return title, "%s. %s" % (", ".join(facts), sentence)


def _image_line(note: ImageNote) -> str:
    title, detail = _image_parts(note)
    return "%s<strong>%s</strong>: %s" % (_badge(note.level), html.escape(title), html.escape(detail))


def _space_text(name: str, size: int, limit: int) -> str:
    return "%s: %d%% (%s of %s characters)" % (name, round(100 * size / limit), format(size, ","), format(limit, ","))


def _overall(sections: List[Tuple[str, int]], notes: List[ImageNote], limit: int) -> str:
    levels = [space_level(size, limit) for _, size in sections] + [note.level for note in notes]
    return max(levels or [LOW], key=_RANK.get)


def warnings_html(sections: List[Tuple[str, int]], notes: List[ImageNote], limit: int,
                  inset: int = 20) -> str:
    """The "output space and images" box for the first report item.

    ``sections`` are (name, output characters) for each section item; ``limit`` is the cap.
    ``inset`` is the side margin in pixels: 20 lines it up with the page-space box inside the
    report wrapper, 0 when it is placed inside the page body (see ``main``).
    """
    rows = [(space_level(size, limit), name, size) for name, size in sections]
    overall = _overall(sections, notes, limit)
    lines = ['<div class="output-warnings" style="border: 1px solid #bbb; background: #fafafa; '
             'padding: 0.6rem 0.8rem; margin: 0 %dpx 16px; font-family: Arial, Helvetica, sans-serif; '
             'font-size: 0.92rem; line-height: 1.5; box-sizing: border-box; max-width: 920px; %s">' % (inset, _WRAP),
             '<p style="margin: 0 0 0.5rem"><strong>Output space and images.</strong> Gradescope shows about '
             '%s characters for each section of your report, and images count towards that. When a section '
             'would go over, its images are compressed or, in the worst case, not shown. <em>Low</em>: nothing '
             'visible lost. <em>Medium</em>: noticeably compressed, or the section is nearly full. '
             '<em>Severe</em>: heavily compressed, not shown, or the section is almost out of space. '
             'Overall: %s</p>' % (format(limit, ","), _badge(overall)),
             '<p style="margin: 0.5rem 0 0.2rem"><strong>Output space used by each section</strong></p>']
    for level, name, size in rows:
        lines.append('<div style="margin: 0.2rem 0">%s%s</div>'
                     % (_badge(level), html.escape(_space_text(name, size, limit))))
    lines.append('<p style="margin: 0.5rem 0 0.2rem"><strong>What was done to your images</strong></p>')
    if notes:
        lines.extend('<div style="margin: 0.2rem 0">%s</div>' % _image_line(note) for note in notes)
    else:
        lines.append('<div style="margin: 0.2rem 0">There are no images in your report.</div>')
    if _RANK[overall] > 0:
        lines.append('<p style="margin: 0.5rem 0 0">To save space: use fewer or smaller images, crop to the '
                     'drawing, use dark pen on white paper, and save photos as JPEG about 900 pixels wide.</p>')
    lines.append("</div>")
    return "".join(lines)


def warnings_text(sections: List[Tuple[str, int]], notes: List[ImageNote], limit: int) -> str:
    """The same information as ``warnings_html``, as plain text for a terminal."""
    lines = ["Gradescope shows about %s characters for each section of your report, and images count "
             "towards that." % format(limit, ","),
             "Levels: Low = nothing visible lost, Medium = noticeably compressed or section nearly full,",
             "Severe = heavily compressed, not shown, or section almost out of space.",
             "Overall: %s" % _overall(sections, notes, limit), "", "Output space used by each section:"]
    lines.extend("  %-8s %s" % (space_level(size, limit), _space_text(name, size, limit))
                 for name, size in sections)
    lines += ["", "What was done to your images:"]
    for note in notes:
        title, detail = _image_parts(note)
        lines.append("  %-8s %s: %s" % (note.level, title, detail))
    if not notes:
        lines.append("  There are no images in your report.")
    if _overall(sections, notes, limit) != LOW:
        lines += ["", "To save space: use fewer or smaller images, crop to the drawing, use dark pen on",
                  "white paper, and save photos as JPEG about 900 pixels wide."]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Command line, for the student kit
# --------------------------------------------------------------------------

OUTPUT_LIMIT = 90000     # characters of output per report item (grader_config.json: report.max_output_chars)


def main(argv: List[str]) -> int:
    """``python3 report_images.py report.html``

    Prints what the autograder will do to the images in a rendered report, and adds the same
    box to ``report.html`` itself, after the page-space box. Gradescope's styling adds characters
    that ``report.html`` does not have yet; they are estimated here (a quarter of the text plus 800).
    The images in ``report.html`` are the originals, not the compressed ones Gradescope shows.
    """
    from pathlib import Path
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("Pillow is not installed, so your images cannot be checked: python3 -m pip install -r requirements.txt")
        return 3
    path = Path(argv[1])
    page = path.read_text(encoding="utf-8")
    sections: List[Tuple[str, int]] = []
    notes: List[ImageNote] = []
    for name, piece in split_report(page):
        section = name.replace("Report, ", "", 1)
        piece, section_notes = prepare_images(piece, section)
        body = re.search(r"<body[^>]*>(.*)</body>", piece, re.S).group(1)
        text_size = len(body) - sum(len(match.group(1)) for match in IMAGE.finditer(body))
        extra = text_size // 4 + 800
        body = fit_to_limit(body, OUTPUT_LIMIT, section_notes, extra)
        if name != REPORT_TITLE:
            sections.append((section, len(body) + extra))
        notes.extend(section_notes)
    print(warnings_text(sections, notes, OUTPUT_LIMIT))
    if 'class="output-warnings"' not in page:        # (so running it twice adds one box)
        box = warnings_html(sections, notes, OUTPUT_LIMIT, inset=0)
        marker = '<section class="report-section">'
        path.write_text(page.replace(marker, box + marker, 1) if marker in page else page, encoding="utf-8")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv))
