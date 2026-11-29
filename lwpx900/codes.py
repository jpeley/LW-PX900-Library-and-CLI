"""Barcodes and QR codes as 1-bit images for px900.image_to_columns.

Image convention (same as render_text): width = feed rows, height = dots across
the tape, row 0 at the high-dot end. Bars run across the tape, so a 1D code reads
along the label.

Print limits measured on 12 mm tape (T30-T32): 1-dot white gaps fill in, 2-dot
gaps are marginal, >= 3 dots are clean. So the narrowest bar/space (module) is
3 dots = 0.21 mm by default.
"""
from __future__ import annotations

import re

from PIL import Image, ImageDraw

MIN_MODULE = 4      # T33: 3-dot modules with no reduction did not scan

BARCODE_KINDS = {   # PX900 menu name -> python-barcode name
    "code128": "code128", "code39": "code39", "ean13": "ean13", "ean8": "ean8",
    "upca": "upca", "itf": "itf", "codabar": "codabar",
}


def _text_strip(text: str, width: int, height: int) -> Image.Image:
    from lwpx900.px900 import render_text
    cols = render_text(text, 0, height - 1, margin_rows=0)
    img = Image.new("1", (width, height), 0)
    x0 = max(0, (width - len(cols)) // 2)
    for x, col in enumerate(cols[:width]):
        for d in col:
            img.putpixel((x0 + x, height - 1 - d), 1)
    return img


BAR_REDUCTION = 1   # dots shaved off every black bar: ink spreads ~1 dot (T33 photo)


def barcode_image(kind: str, data: str, band: int, module: int = MIN_MODULE,
                  text: bool = True, quiet_modules: int = 10, checksum: bool = True,
                  bwr: int = BAR_REDUCTION) -> Image.Image:
    """1D barcode filling `band` dots across the tape (bars + optional text line).
    bwr: bar-width reduction in dots. T33 showed 1-module white spaces closing up,
    so each black bar is printed `bwr` dots narrower than its nominal width."""
    import barcode as pybarcode
    if kind not in BARCODE_KINDS:
        raise ValueError(f"barcode kind must be one of {sorted(BARCODE_KINDS)}")
    if module < 2:
        raise ValueError("module < 2 dots will not print (white gaps fill in)")
    cls = pybarcode.get_barcode_class(BARCODE_KINDS[kind])
    kwargs = {"no_checksum": not checksum} if kind in ("ean13", "ean8") else {}
    if kind == "code39":
        kwargs = {"add_checksum": False}   # readers show a Code39 check char as data
    code = cls(data, **kwargs)
    pattern = code.build()[0]
    label = code.get_fullcode()
    text_h = round(band * 0.24) if text else 0
    gap = 4 if text else 0
    bar_h = band - text_h - gap
    width = (len(pattern) + 2 * quiet_modules) * module
    img = Image.new("1", (width, band), 0)
    d = ImageDraw.Draw(img)
    if not 0 <= bwr < module - 1:
        raise ValueError("bar-width reduction must leave a bar at least 2 dots wide")
    for m in re.finditer("1+", pattern):               # one rectangle per black bar
        x = (quiet_modules + m.start()) * module
        w = (m.end() - m.start()) * module - bwr
        d.rectangle([x, 0, x + w - 1, bar_h - 1], fill=1)
    if text:
        img.paste(_text_strip(label, width, text_h), (0, bar_h + gap))
    return img


def qr_image(data: str, band: int, error: str = "m", quiet_modules: int = 4,
             module: int | None = None) -> Image.Image:
    """QR code, square, as large as fits in `band` dots (module >= 3 dots).
    The tape edges give the quiet zone across the tape; quiet_modules are added
    along the feed."""
    import segno
    qr = segno.make_qr(data, error=error, boost_error=False)
    matrix = [list(row) for row in qr.matrix]
    n = len(matrix)
    m = module or band // n
    if m < MIN_MODULE:
        raise ValueError(f"QR needs {n} modules; only {band // n} dots/module fit "
                         f"(< {MIN_MODULE}); shorten the data or use wider tape")
    size = n * m
    if size > band:
        raise ValueError(f"QR is {n} modules x {m} dots = {size} dots; only {band} fit across this tape")
    width = size + 2 * quiet_modules * m
    img = Image.new("1", (width, band), 0)
    d = ImageDraw.Draw(img)
    y0 = (band - size) // 2
    x0 = quiet_modules * m
    for r, row in enumerate(matrix):
        for c, v in enumerate(row):
            if v:
                d.rectangle([x0 + c * m, y0 + r * m, x0 + c * m + m - 1, y0 + r * m + m - 1], fill=1)
    return img


def hstack(images: list[Image.Image], band: int, gap: int = 40) -> Image.Image:
    width = sum(i.width for i in images) + gap * (len(images) - 1)
    out = Image.new("1", (width, band), 0)
    x = 0
    for im in images:
        out.paste(im, (x, (band - im.height) // 2)); x += im.width + gap
    return out
