"""Tests for barcode and QR drawing (lwpx900/codes.py). No printer needed.

They check the property that matters on real tape: no bar or gap is too
narrow to survive ink spread (see the codes module docstring).
"""
import pytest

from lwpx900 import codes

BAND = 132   # printable band of 12 mm tape in dots (6..137)


def runs(img, y):
    """Run-length encode one image row: [(pixel value, run length), ...].

    For a barcode row this gives alternating (black, width), (white, width).
    """
    px = [img.getpixel((x, y)) for x in range(img.width)]
    out, cur, n = [], px[0], 0
    for v in px:
        if v == cur:
            n += 1
        else:
            out.append((cur, n))
            cur, n = v, 1
    out.append((cur, n))
    return out


@pytest.mark.parametrize("kind,data", [("code128", "PX900-T33"), ("ean13", "400638133393"),
                                       ("code39", "T34"), ("upca", "03600029145"), ("itf", "1234567890")])
def test_bars_respect_min_module(kind, data):
    """Narrowest bar = module - reduction; narrowest space = module + reduction."""
    img = codes.barcode_image(kind, data, BAND)
    assert img.height == BAND
    inner = runs(img, 5)[1:-1]          # drop the quiet zones at both ends
    bars = [n for v, n in inner if v]
    spaces = [n for v, n in inner if not v]
    assert min(bars) >= codes.MIN_MODULE - codes.BAR_REDUCTION
    assert min(spaces) >= codes.MIN_MODULE + codes.BAR_REDUCTION


def test_qr_fits_band_with_min_module():
    """A URL-sized QR code fits 12 mm tape with squares of at least 3 dots."""
    img = codes.qr_image("https://labelworks.epson.com", BAND)
    assert img.height == BAND
    inner = [n for v, n in runs(img, BAND // 2)[1:-1]]
    assert min(inner) >= 3


def test_qr_too_big_is_refused():
    """Too much data for the tape raises a clear error instead of printing junk."""
    with pytest.raises(ValueError):
        codes.qr_image("x" * 400, BAND)


def test_qr_explicit_module_too_big_is_refused():
    """A forced square size that would overflow the band is refused, not cropped."""
    with pytest.raises(ValueError):
        codes.qr_image("T38 QR 6-dot OK", BAND, module=6)   # 25 squares x 6 dots = 150 > 132
