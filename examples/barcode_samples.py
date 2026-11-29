"""T36-T37: barcodes with bar-width reduction, on 12 mm tape.

T36: Code128 at module 3 / bwr 1 (A) and module 4 / bwr 1 (B)
T37: EAN-13 and Code39 at module 4 / bwr 1
python examples/barcode_samples.py --preview DIR | --print
"""
import sys

from PIL import Image

from lwpx900 import codes, px900 as p

g = p.GEOMETRY[0x03]
band = g.hi - g.lo + 1


def label_text(t: str) -> Image.Image:
    lo, hi = p.text_band(g, 3)
    cols = p.render_text(t, lo, hi, margin_rows=30)
    im = Image.new("1", (len(cols), band), 0)
    for x, col in enumerate(cols):
        for d in col:
            im.putpixel((x, g.hi - d), 1)
    return im


JOBS = {
    "T36": [label_text("T36"),
            codes.barcode_image("code128", "PX900-T36A", band, module=3, bwr=1),
            codes.barcode_image("code128", "PX900-T36B", band, module=4, bwr=1)],
    "T37": [label_text("T37"),
            codes.barcode_image("ean13", "400638133393", band, module=4, bwr=1),
            codes.barcode_image("code39", "T37", band, module=4, bwr=1)],
}

for name, parts in JOBS.items():
    page = codes.hstack(parts + [Image.new("1", (30, band), 0)], band)
    print(name, f"{page.width / p.DOTS_PER_MM:.0f} mm")
    if "--preview" in sys.argv:
        out = sys.argv[sys.argv.index("--preview") + 1]
        page.point(lambda v: 0 if v else 255).convert("L").save(f"{out}/{name}.png")
    if "--print" in sys.argv:
        r = p.print_pages(p.open_device(), [p.image_to_columns(page, g.hi)], None, g)
        print(name, "printed" if r.ok else (r.transitions, r.disengage.hex()))
