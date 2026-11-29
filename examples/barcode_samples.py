"""Print two sample barcode labels on 12 mm tape, or save previews of them.

This is the script behind test labels T36 and T37, which settled the barcode
defaults (4-dot modules, bars drawn 1 dot narrower):

  T36  Code 128 twice: 3-dot modules ("A", did not scan) and 4-dot ("B", scanned)
  T37  EAN-13 and Code 39 at 4-dot modules (both scanned)

Usage (run from the repository root):
  python examples/barcode_samples.py --preview DIR   # write T36.png, T37.png to DIR
  python examples/barcode_samples.py --print         # print both labels
"""
import sys

from PIL import Image

from lwpx900 import codes, px900 as p

# 12 mm tape geometry and the height of its printable band in dots.
g = p.GEOMETRY[0x03]
band = g.hi - g.lo + 1


def label_text(t: str) -> Image.Image:
    """A small caption (3 mm capitals) as a band-high image."""
    lo, hi = p.text_band(g, 3)
    return p.columns_to_image(p.render_text(t, lo, hi, margin_rows=30), g)


# Each label is a list of images placed side by side: caption, then codes.
JOBS = {
    "T36": [label_text("T36"),
            codes.barcode_image("code128", "PX900-T36A", band, module=3, bwr=1),
            codes.barcode_image("code128", "PX900-T36B", band, module=4, bwr=1)],
    "T37": [label_text("T37"),
            codes.barcode_image("ean13", "400638133393", band, module=4, bwr=1),
            codes.barcode_image("code39", "T37", band, module=4, bwr=1)],
}

for name, parts in JOBS.items():
    # Join the parts with gaps and a short blank tail.
    page = codes.hstack(parts + [Image.new("1", (30, band), 0)], band)
    print(name, f"{page.width / p.DOTS_PER_MM:.0f} mm")
    if "--preview" in sys.argv:
        out = sys.argv[sys.argv.index("--preview") + 1]
        # Invert for viewing: in the label image 1 = ink; PNG viewers expect black = 0.
        page.point(lambda v: 0 if v else 255).convert("L").save(f"{out}/{name}.png")
    if "--print" in sys.argv:
        r = p.print_pages(p.open_device(), [p.image_to_columns(page, g.hi)], None, g)
        print(name, "printed" if r.ok else (r.transitions, r.disengage.hex()))
