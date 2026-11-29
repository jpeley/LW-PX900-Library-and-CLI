"""Print the five example icons at five sizes on 21 mm heat-shrink tube.

This is test label T27: a "T27" caption, then robot 6 mm, rocket 9 mm, mug
12 mm, cat 15 mm and cactus 19 mm tall, all on one label. It shows how to put
any image on a label: make it a 1-bit image as tall as the printable band,
then hand it to image_to_columns() and print_pages().

Usage (run from the repository root, 21 mm tube loaded):
  python examples/icons_on_tube.py --preview out.png   # save a preview image
  python examples/icons_on_tube.py --print             # print it (no cut; scissors)
"""
import sys

from PIL import Image

sys.path.insert(0, "examples")            # so `import emoji_art` finds the sibling file
import emoji_art  # noqa: E402
from lwpx900 import px900 as p  # noqa: E402

geom = p.GEOMETRY_KIND[(0x05, 0x70)]       # 21 mm heat-shrink tube
band = geom.hi - geom.lo + 1               # 276 dots = 19.5 mm printable height
GAP = round(4 * p.DOTS_PER_MM)             # 4 mm between icons
PLAN = [("robot", 6), ("rocket", 9), ("mug", 12), ("cat", 15), ("cactus", 19)]   # name, mm tall

pieces = []

# Caption: "T27" with 4 mm capitals, centred across the tube.
label_lo, label_hi = p.text_band(geom, 4)
pieces.append(p.columns_to_image(p.render_text("T27", label_lo, label_hi, margin_rows=40), geom))

# Each icon goes on a band-high tile, vertically centred, with a gap after it.
for name, mm in PLAN:
    px = min(band, round(mm * p.DOTS_PER_MM))
    icon = emoji_art.to_size(emoji_art.ICONS[name](), px)
    tile = Image.new("1", (px + GAP, band), 0)
    tile.paste(icon, (0, (band - px) // 2))
    pieces.append(tile)

# Paste all pieces left to right onto one label image (plus 40 blank rows).
total = sum(t.width for t in pieces) + 40
page = Image.new("1", (total, band), 0)
x = 0
for t in pieces:
    page.paste(t, (x, 0))
    x += t.width
print(f"page {page.width} rows = {page.width / p.DOTS_PER_MM:.0f} mm, band {band} dots")

if "--preview" in sys.argv:
    out = sys.argv[sys.argv.index("--preview") + 1]
    page.point(lambda v: 0 if v else 255).convert("L").save(out)   # 1 = ink -> black pixels
if "--print" in sys.argv:
    cols = p.image_to_columns(page, geom.hi)
    # cut="none": tube is best cut with scissors; the driver feeds 20 mm extra.
    r = p.print_pages(p.open_device(), [cols], p.JobOptions(cut="none"), geom, say=print)
    print("printed" if r.ok else (r.transitions, r.disengage.hex()))
