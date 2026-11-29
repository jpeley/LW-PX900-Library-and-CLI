"""T27: five original icons at five sizes on 21 mm tube (one page, no cut).

Usage: python examples/icons_on_tube.py [--preview out.png] [--print]
"""
import sys

from PIL import Image

sys.path.insert(0, "examples")
import emoji_art  # noqa: E402
from lwpx900 import px900 as p  # noqa: E402

geom = p.GEOMETRY_KIND[(0x05, 0x70)]
band = geom.hi - geom.lo + 1                       # 276 dots = 19.5 mm
GAP = round(4 * p.DOTS_PER_MM)
PLAN = [("robot", 6), ("rocket", 9), ("mug", 12), ("cat", 15), ("cactus", 19)]   # mm tall

pieces = []
label_lo, label_hi = p.text_band(geom, 4)          # "T27" with 4 mm capitals
label = p.render_text("T27", label_lo, label_hi, margin_rows=40)
lab_img = Image.new("1", (len(label), band), 0)
for x, col in enumerate(label):
    for dot in col:
        lab_img.putpixel((x, geom.hi - dot), 1)
pieces.append(lab_img)
for name, mm in PLAN:
    px = min(band, round(mm * p.DOTS_PER_MM))
    icon = emoji_art.to_size(emoji_art.ICONS[name](), px)
    tile = Image.new("1", (px + GAP, band), 0)
    tile.paste(icon, (0, (band - px) // 2))
    pieces.append(tile)
total = sum(t.width for t in pieces) + 40
page = Image.new("1", (total, band), 0)
x = 0
for t in pieces:
    page.paste(t, (x, 0)); x += t.width
print(f"page {page.width} rows = {page.width / p.DOTS_PER_MM:.0f} mm, band {band} dots")

if "--preview" in sys.argv:
    out = sys.argv[sys.argv.index("--preview") + 1]
    page.point(lambda v: 0 if v else 255).convert("L").save(out)
if "--print" in sys.argv:
    cols = p.image_to_columns(page, geom.hi)
    r = p.print_pages(p.open_device(), [cols], p.JobOptions(cut="none"), geom, say=print)
    print("printed" if r.ok else (r.transitions, r.disengage.hex()))
