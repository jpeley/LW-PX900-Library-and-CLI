"""Command-line interface for the Epson LabelWorks LW-PX900.

  lwpx900 status [--raw]                       printer state, tape width and kind
  lwpx900 print "line one" "line two" [opts]   text label (one argument per line)
  lwpx900 barcode code128 "DATA" [--caption T]
  lwpx900 qr "https://..." [--caption T]
  lwpx900 ruler T12                            calibration print for a new tape
  lwpx900 feed [--no-cut]                      feed (and cut) the tape

Job options for print/barcode/qr/ruler: --cut each|job|none, --no-half-cut,
--density -5..5 (+ = darker), --speed N, --margin N.
"""
# This module is a thin layer over px900 and codes: each `cmd_*` function
# handles one subcommand, turns the parsed arguments into library calls, and
# returns the process exit code (0 = success, 1 = error, 2 = print failed).
from __future__ import annotations

import argparse
import sys

import usb.core

from . import codes, px900


def _opts(args) -> px900.JobOptions:
    """Collect the shared job options (added by _job_args) into a JobOptions."""
    return px900.JobOptions(cut=args.cut, half_cut=not args.no_half_cut,
                            density=args.density, speed=args.speed, margin=args.margin)


def _report(res: px900.PrintResult) -> int:
    """Print a one-line outcome for a job and return the matching exit code."""
    if res.problems:
        # e.g. the cover was opened: the printer may claim success, but the
        # label is incomplete, so say so plainly.
        print("NOT printed correctly: " + "; ".join(res.problems))
    elif res.ok:
        print("printed")
    else:
        print(f"did not complete: activity {res.transitions}, disengage {res.disengage.hex(' ')}")
    return 0 if res.ok else 2


def cmd_status(args) -> int:
    """`lwpx900 status`: decode and show the printer's status."""
    st = px900.read_status()
    print(st.describe())
    if st.problem:
        print(f"problem: {st.problem}")
    if args.raw:
        print(st.raw.hex(" "))
    return 0


def cmd_print(args) -> int:
    """`lwpx900 print`: a text label, one positional argument per line."""
    job, res = px900.print_text(args.lines, _opts(args), copies=args.copies,
                                mirror=args.mirror, length_mm=args.length,
                                align=args.align, height_mm=args.height, dry_run=args.dry_run)
    if args.dry_run:
        if args.save:
            with open(args.save, "wb") as f:
                f.write(job)
        print(f"dry run: {len(job)} bytes")
        return 0
    return _report(res)


def _code_print(args, make) -> int:
    """Shared body of `barcode` and `qr`.

    `make(band)` returns the code as an image `band` dots tall. An optional
    caption is rendered to the left of it, both are placed side by side, and
    the result is printed as one label (repeated --copies times).
    """
    from PIL import Image
    dev = None if args.dry_run else px900.open_device()
    # Dry run: pretend 12 mm normal tape is loaded.
    st = px900.Status(bytes([0x14, 0, 0, 0x03]) + bytes(74)) if args.dry_run else px900.read_status(dev)
    geom = st.geometry
    if geom is None:
        raise px900.PX900Error(f"{st.tape_width} / {st.tape_kind_guess} is not calibrated yet")
    band = geom.hi - geom.lo + 1
    parts = []
    if args.caption:
        lo, hi = px900.text_band(geom, args.caption_height)
        parts.append(px900.columns_to_image(
            px900.render_text(args.caption, lo, hi, margin_rows=30), geom))
    parts.append(make(band))
    # A 30-row blank strip at the end keeps the code clear of the cut.
    page = codes.hstack(parts + [Image.new("1", (30, band), 0)], band)
    pages = [px900.image_to_columns(page, geom.hi)] * args.copies
    if args.dry_run:
        print(f"dry run: {page.width / px900.DOTS_PER_MM:.0f} mm per label")
        return 0
    return _report(px900.print_pages(dev, pages, _opts(args), geom))


def cmd_barcode(args) -> int:
    """`lwpx900 barcode KIND DATA`: a 1D barcode label."""
    return _code_print(args, lambda band: codes.barcode_image(
        args.kind, args.data, band, module=args.module, text=not args.no_text, bwr=args.bwr))


def cmd_qr(args) -> int:
    """`lwpx900 qr DATA`: a QR code label."""
    return _code_print(args, lambda band: codes.qr_image(args.data, band, error=args.ecc))


def cmd_ruler(args) -> int:
    """`lwpx900 ruler LABEL`: print tick marks across the whole head.

    Used to calibrate a new tape: the bars (and, for wide heads, their dot
    numbers) that appear on the printed tape show its printable band. See
    docs/CALIBRATION.md.
    """
    dev = px900.open_device()
    st = px900.read_status(dev)
    print(st.describe())
    # Use the calibrated width if there is one, else assume a wide 512-dot head.
    dots = args.dots or (st.geometry.dots if st.geometry else 512)
    geom = px900.Geometry(dots=dots, lo=0, hi=dots - 1)   # deliberately unclipped
    label = px900.render_text(args.label, max(0, dots // 2 - 20), dots // 2 + 20)
    cols = px900.numbered_ruler(label, dots) if dots > 144 else px900.ruler(label, dots)
    return _report(px900.print_pages(dev, [cols], _opts(args), geom, say=print))


def cmd_feed(args) -> int:
    """`lwpx900 feed`: feed and cut (or, with --no-cut, just feed) the tape."""
    res = px900.feed(px900.open_device(), cut=not args.no_cut, say=print)
    return 0 if res.disengage == px900.DISENGAGED else 2


def _job_args(s) -> None:
    """Add the options shared by every command that prints."""
    s.add_argument("--cut", choices=px900.CUT_MODES, default="each",
                   help="cut after each label (default), once after the job, or never")
    s.add_argument("--no-half-cut", action="store_true", help="full cut through the backing")
    s.add_argument("--density", type=int, default=0, help="-5..+5, + is darker (ink spread)")
    s.add_argument("--speed", type=int, default=0)
    s.add_argument("--margin", type=int, default=None, help="T frame value (default 42)")


def build_parser() -> argparse.ArgumentParser:
    """Define every subcommand and its options."""
    ap = argparse.ArgumentParser(prog="lwpx900", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="printer state, tape width and kind")
    s.add_argument("--raw", action="store_true", help="also print the 78-byte status")
    s.set_defaults(run=cmd_status)

    s = sub.add_parser("print", help="text label")
    s.add_argument("lines", nargs="+", help="one argument per line of text")
    s.add_argument("--align", choices=("left", "center", "right"), default="center")
    s.add_argument("--height", type=float, help="capital-letter height in mm (default: fill the tape)")
    s.add_argument("--length", type=float, help="fixed label length in mm")
    s.add_argument("--mirror", action="store_true", help="mirror along the tape")
    s.add_argument("--copies", type=int, default=1)
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--save", help="with --dry-run: write the job bytes to this file")
    _job_args(s)
    s.set_defaults(run=cmd_print)

    # `barcode` and `qr` share everything except their code-specific options.
    for name, fn in (("barcode", cmd_barcode), ("qr", cmd_qr)):
        s = sub.add_parser(name, help=f"{name} label")
        if name == "barcode":
            s.add_argument("kind", choices=sorted(codes.BARCODE_KINDS))
            s.add_argument("--module", type=int, default=codes.MIN_MODULE,
                           help="narrowest bar/space unit in dots (4 = 0.28 mm)")
            s.add_argument("--bwr", type=int, default=codes.BAR_REDUCTION,
                           help="dots shaved off each black bar to offset ink spread")
            s.add_argument("--no-text", action="store_true", help="omit the human-readable line")
        else:
            s.add_argument("--ecc", choices=("l", "m", "q", "h"), default="m")
        s.add_argument("data")
        s.add_argument("--caption", help="text printed before the code")
        s.add_argument("--caption-height", type=float, default=3.0, help="caption capital height, mm")
        s.add_argument("--copies", type=int, default=1)
        s.add_argument("--dry-run", action="store_true")
        _job_args(s)
        s.set_defaults(run=fn)

    s = sub.add_parser("ruler", help="calibration ruler for a new tape")
    s.add_argument("label", help="a unique test label, e.g. T42")
    s.add_argument("--dots", type=int, help="raster width to send (default: calibrated or 512)")
    _job_args(s)
    s.set_defaults(run=cmd_ruler)

    s = sub.add_parser("feed", help="feed the tape (and cut)")
    s.add_argument("--no-cut", action="store_true")
    s.set_defaults(run=cmd_feed)
    return ap


def main(argv: list[str] | None = None) -> int:
    """Entry point for the `lwpx900` command (see pyproject.toml)."""
    args = build_parser().parse_args(argv)
    try:
        return args.run(args)
    except (px900.PX900Error, usb.core.USBError) as e:
        # Expected failures (printer asleep, cover open, uncalibrated tape,
        # USB errors) become a one-line message instead of a traceback.
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
