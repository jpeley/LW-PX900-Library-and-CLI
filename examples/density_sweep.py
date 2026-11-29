"""Density sweep: label text + white-gap ladders (1-4 dot gaps) to show ink spread.

python examples/density_sweep.py T30:-5 T31:0 T32:5 [--dry]
"""
import sys

from lwpx900 import px900 as p

g = p.GEOMETRY[0x03]


def ladder() -> list[list[int]]:
    """Four blocks across the tape: black bars along the feed separated by white
    gaps of 1, 2, 3, 4 dots; then the same with gaps running across."""
    cols = []
    full = list(range(g.lo + 4, g.hi - 3))
    for gap in (1, 2, 3, 4):
        # gaps along the feed: alternate 4 inked rows, `gap` blank rows (x6)
        for _ in range(6):
            cols += [full] * 4 + [[]] * gap
        cols += [[]] * 20
    for gap in (1, 2, 3, 4):
        # gaps across the tape: horizontal stripes (4 dots ink, `gap` dots white)
        stripe = [d for d in full if (d - full[0]) % (4 + gap) < 4]
        cols += [stripe] * 40 + [[]] * 20
    return cols


for arg in [a for a in sys.argv[1:] if ":" in a]:
    label, dens = arg.split(":")
    cols = p.render_text(f"{label} D{int(dens):+d}", g.lo, g.hi) + ladder() + [[]] * 40
    if "--dry" in sys.argv:
        print(label, len(cols), "rows", round(len(cols) / p.DOTS_PER_MM), "mm")
        continue
    r = p.print_pages(p.open_device(), [cols], p.JobOptions(density=int(dens)), g)
    print(label, "density", dens, "printed" if r.ok else (r.transitions, r.disengage.hex()))
