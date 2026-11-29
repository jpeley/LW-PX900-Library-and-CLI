"""Barcodes and QR codes as 1-bit images, ready for px900.image_to_columns().

How this fits in
----------------
The printer only prints bitmaps, so a barcode is just an image. This module
asks two small libraries for the *pattern* of a code (python-barcode for 1D
codes, segno for QR) and draws that pattern itself, so it controls exactly how
many dots each bar gets. The result is an image whose height is the tape's
printable band; px900.image_to_columns() turns it into raster rows.

Image convention (same as px900.render_text): width = along the label (feed),
height = across the tape. Bars therefore run across the tape and a 1D code
reads along the label.

Why the sizes below
-------------------
Thermal-transfer ink spreads about one dot sideways. Test prints showed that
with 3-dot bars and spaces the narrow white spaces closed up and the codes
would not scan. Two fixes, both standard for thermal printers:

* MIN_MODULE = 4: the narrowest bar or space is 4 dots (0.28 mm).
* BAR_REDUCTION = 1: every black bar is drawn 1 dot narrower than nominal, so
  after spreading it ends up the right width and the spaces stay open.

With these, Code 128, EAN-13 and Code 39 decoded from photos of the labels.
"""
from __future__ import annotations

import re

from PIL import Image, ImageDraw

# Narrowest bar/space ("module") in dots. 4 dots = 0.28 mm at 360 dpi.
MIN_MODULE = 4

# Dots shaved off every black bar to compensate for ink spread.
BAR_REDUCTION = 1

# Barcode types this module offers -> the name python-barcode uses for each.
# These match the PX900's own barcode menu, except UPC-E, which python-barcode
# does not provide.
BARCODE_KINDS = {
    "code128": "code128", "code39": "code39", "ean13": "ean13", "ean8": "ean8",
    "upca": "upca", "itf": "itf", "codabar": "codabar",
}


def _text_strip(text: str, width: int, height: int) -> Image.Image:
    """Render `text` centred in a width x height image (the digits under a barcode)."""
    from lwpx900.px900 import render_text
    cols = render_text(text, 0, height - 1, margin_rows=0)
    img = Image.new("1", (width, height), 0)
    x0 = max(0, (width - len(cols)) // 2)            # centre horizontally
    for x, col in enumerate(cols[:width]):
        for d in col:
            img.putpixel((x0 + x, height - 1 - d), 1)  # dot -> image row (top = high dot)
    return img


def barcode_image(kind: str, data: str, band: int, module: int = MIN_MODULE,
                  text: bool = True, quiet_modules: int = 10, checksum: bool = True,
                  bwr: int = BAR_REDUCTION) -> Image.Image:
    """Draw a 1D barcode that fills `band` dots across the tape.

    kind           one of BARCODE_KINDS
    data           what to encode (EAN/UPC: the digits without the check digit)
    band           printable band height in dots (geom.hi - geom.lo + 1)
    module         width of the narrowest bar/space, in dots
    text           print the human-readable line under the bars
    quiet_modules  blank margin before and after the bars, in modules
                   (scanners need it to find the code)
    checksum       EAN-13/EAN-8: let the library add the check digit
    bwr            bar-width reduction in dots (see module docstring)
    """
    import barcode as pybarcode
    if kind not in BARCODE_KINDS:
        raise ValueError(f"barcode kind must be one of {sorted(BARCODE_KINDS)}")
    if module < 2:
        raise ValueError("module < 2 dots will not print (white gaps fill in)")

    # Ask python-barcode for the pattern: a string like "1101001000...", one
    # character per module, "1" = black.
    cls = pybarcode.get_barcode_class(BARCODE_KINDS[kind])
    kwargs = {"no_checksum": not checksum} if kind in ("ean13", "ean8") else {}
    if kind == "code39":
        # Code 39's check character is optional, and most scanners show it as
        # part of the data (e.g. "T34-"), so never add it.
        kwargs = {"add_checksum": False}
    code = cls(data, **kwargs)
    pattern = code.build()[0]
    label = code.get_fullcode()          # human-readable text incl. check digit

    # Vertical layout: bars on top, optional text line (24 % of the band) below.
    text_h = round(band * 0.24) if text else 0
    gap = 4 if text else 0
    bar_h = band - text_h - gap
    width = (len(pattern) + 2 * quiet_modules) * module
    img = Image.new("1", (width, band), 0)
    d = ImageDraw.Draw(img)
    if not 0 <= bwr < module - 1:
        raise ValueError("bar-width reduction must leave a bar at least 2 dots wide")

    # Draw each run of "1"s as one rectangle (so adjacent black modules merge
    # into one wide bar), narrowed by `bwr` dots on its right edge.
    for m in re.finditer("1+", pattern):
        x = (quiet_modules + m.start()) * module
        w = (m.end() - m.start()) * module - bwr
        d.rectangle([x, 0, x + w - 1, bar_h - 1], fill=1)
    if text:
        img.paste(_text_strip(label, width, text_h), (0, bar_h + gap))
    return img


def qr_image(data: str, band: int, error: str = "m", quiet_modules: int = 4,
             module: int | None = None) -> Image.Image:
    """Draw a square QR code, as large as fits across the tape.

    data           text or URL to encode
    band           printable band height in dots
    error          error-correction level l / m / q / h (more = bigger code)
    quiet_modules  blank margin before and after, along the label. Across the
                   tape, the blank tape edges already provide the quiet zone.
    module         force dots per QR square; default = the largest that fits

    Raises ValueError if the code cannot be drawn with squares of at least
    MIN_MODULE dots, or if a forced module size would not fit the band.
    """
    import segno
    qr = segno.make_qr(data, error=error, boost_error=False)
    matrix = [list(row) for row in qr.matrix]       # n x n grid, 1 = dark square
    n = len(matrix)
    m = module or band // n                          # dots per square
    if m < MIN_MODULE:
        raise ValueError(f"QR needs {n} modules; only {band // n} dots/module fit "
                         f"(< {MIN_MODULE}); shorten the data or use wider tape")
    size = n * m
    if size > band:
        raise ValueError(f"QR is {n} modules x {m} dots = {size} dots; only {band} fit across this tape")
    width = size + 2 * quiet_modules * m
    img = Image.new("1", (width, band), 0)
    d = ImageDraw.Draw(img)
    y0 = (band - size) // 2                          # centre across the tape
    x0 = quiet_modules * m                           # leave the quiet zone first
    for r, row in enumerate(matrix):
        for c, v in enumerate(row):
            if v:
                d.rectangle([x0 + c * m, y0 + r * m, x0 + c * m + m - 1, y0 + r * m + m - 1], fill=1)
    return img


def hstack(images: list[Image.Image], band: int, gap: int = 40) -> Image.Image:
    """Place images side by side along the label, `gap` rows apart, each
    centred across a band-high canvas. Used to build "caption + code" labels."""
    width = sum(i.width for i in images) + gap * (len(images) - 1)
    out = Image.new("1", (width, band), 0)
    x = 0
    for im in images:
        out.paste(im, (x, (band - im.height) // 2))
        x += im.width + gap
    return out
