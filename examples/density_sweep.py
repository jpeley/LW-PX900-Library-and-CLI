"""Print density test labels: how far does ink spread at each density setting?

Each label is a caption followed by a "ladder" of test blocks with white gaps
1, 2, 3 and 4 dots wide, first running across the tape, then along it. The
narrowest gaps that stay white show how much the ink spreads. Compare labels
printed at different densities side by side.

This produced labels T30-T32. Findings: 1-dot gaps fill in at every setting;
at the darkest setting 2-dot gaps start to fill; solid black looks the same
at all settings.

Usage (run from the repository root): one LABEL:DENSITY pair per label.
  python examples/density_sweep.py T30:-5 T31:0 T32:5          # print three labels
  python examples/density_sweep.py T30:-5 --dry                # just report lengths
"""
import sys

from lwpx900 import px900 as p

g = p.GEOMETRY[0x03]          # 12 mm tape


def ladder() -> list[list[int]]:
    """Build the eight test blocks as feed columns (see px900.raster()).

    Blocks 1-4: solid bars across the tape (4 rows of ink each) separated by
    blank rows of 1, 2, 3 and 4 - i.e. thin white lines across the tape.
    Blocks 5-8: stripes along the tape (4 dots of ink, then 1-4 white dots).
    """
    cols = []
    full = list(range(g.lo + 4, g.hi - 3))       # nearly the whole band
    for gap in (1, 2, 3, 4):
        for _ in range(6):                        # six bars per block
            cols += [full] * 4 + [[]] * gap
        cols += [[]] * 20                         # space between blocks
    for gap in (1, 2, 3, 4):
        stripe = [d for d in full if (d - full[0]) % (4 + gap) < 4]
        cols += [stripe] * 40 + [[]] * 20
    return cols


# Arguments look like "T30:-5"; anything without a colon (e.g. --dry) is a flag.
for arg in [a for a in sys.argv[1:] if ":" in a]:
    label, dens = arg.split(":")
    cols = p.render_text(f"{label} D{int(dens):+d}", g.lo, g.hi) + ladder() + [[]] * 40
    if "--dry" in sys.argv:
        print(label, len(cols), "rows", round(len(cols) / p.DOTS_PER_MM), "mm")
        continue
    r = p.print_pages(p.open_device(), [cols], p.JobOptions(density=int(dens)), g)
    print(label, "density", dens, "printed" if r.ok else (r.transitions, r.disengage.hex()))
