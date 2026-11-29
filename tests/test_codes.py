import pytest

from lwpx900 import codes

BAND = 132


def runs(img, y):
    """Widths of alternating runs along one image row."""
    px = [img.getpixel((x, y)) for x in range(img.width)]
    out, cur, n = [], px[0], 0
    for v in px:
        if v == cur:
            n += 1
        else:
            out.append((cur, n)); cur, n = v, 1
    out.append((cur, n))
    return out


@pytest.mark.parametrize("kind,data", [("code128", "PX900-T33"), ("ean13", "400638133393"),
                                       ("code39", "T34"), ("upca", "03600029145"), ("itf", "1234567890")])
def test_bars_respect_min_module(kind, data):
    img = codes.barcode_image(kind, data, BAND)
    assert img.height == BAND
    inner = runs(img, 5)[1:-1]          # skip quiet zones
    bars = [n for v, n in inner if v]
    spaces = [n for v, n in inner if not v]
    assert min(bars) >= codes.MIN_MODULE - codes.BAR_REDUCTION
    assert min(spaces) >= codes.MIN_MODULE + codes.BAR_REDUCTION


def test_qr_fits_band_with_min_module():
    img = codes.qr_image("https://labelworks.epson.com", BAND)
    assert img.height == BAND
    inner = [n for v, n in runs(img, BAND // 2)[1:-1]]
    assert min(inner) >= 3


def test_qr_too_big_is_refused():
    with pytest.raises(ValueError):
        codes.qr_image("x" * 400, BAND)


def test_qr_explicit_module_too_big_is_refused():
    with pytest.raises(ValueError):
        codes.qr_image("T38 QR 6-dot OK", BAND, module=6)   # version 2 = 25 x 6 = 150 > 132
