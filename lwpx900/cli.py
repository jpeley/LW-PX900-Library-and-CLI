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
from __future__ import annotations

import argparse
import sys

import usb.core

from . import codes, px900


def _opts(args) -> px900.JobOptions:
    return px900.JobOptions(cut=args.cut, half_cut=not args.no_half_cut,
                            density=args.density, speed=args.speed, margin=args.margin)


def _report(res: px900.PrintResult) -> int:
    if res.problems:
        print("NOT printed correctly: " + "; ".join(res.problems))
    elif res.ok:
        print("printed")
    else:
        print(f"did not complete: activity {res.transitions}, disengage {res.disengage.hex(' ')}")
    return 0 if res.ok else 2


def cmd_status(args) -> int:
    st = px900.read_status()
    print(st.describe())
    if st.problem:
        print(f"problem: {st.problem}")
    if args.raw:
        print(st.raw.hex(" "))
    return 0


def cmd_print(args) -> int:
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
    """barcode/qr: optional caption, then the code, as one label."""
    from PIL import Image
    dev = None if args.dry_run else px900.open_device()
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
    page = codes.hstack(parts + [Image.new("1", (30, band), 0)], band)
    pages = [px900.image_to_columns(page, geom.hi)] * args.copies
    if args.dry_run:
        print(f"dry run: {page.width / px900.DOTS_PER_MM:.0f} mm per label")
        return 0
    return _report(px900.print_pages(dev, pages, _opts(args), geom))


def cmd_barcode(args) -> int:
    return _code_print(args, lambda band: codes.barcode_image(
        args.kind, args.data, band, module=args.module, text=not args.no_text, bwr=args.bwr))


def cmd_qr(args) -> int:
    return _code_print(args, lambda band: codes.qr_image(args.data, band, error=args.ecc))


def cmd_ruler(args) -> int:
    """Numbered ruler across the head: shows which dots land on an unknown tape."""
    dev = px900.open_device()
    st = px900.read_status(dev)
    print(st.describe())
    dots = args.dots or (st.geometry.dots if st.geometry else 512)
    geom = px900.Geometry(dots=dots, lo=0, hi=dots - 1)
    label = px900.render_text(args.label, max(0, dots // 2 - 20), dots // 2 + 20)
    cols = px900.numbered_ruler(label, dots) if dots > 144 else px900.ruler(label, dots)
    return _report(px900.print_pages(dev, [cols], _opts(args), geom, say=print))


def cmd_feed(args) -> int:
    res = px900.feed(px900.open_device(), cut=not args.no_cut, say=print)
    return 0 if res.disengage == px900.DISENGAGED else 2


def _job_args(s) -> None:
    s.add_argument("--cut", choices=px900.CUT_MODES, default="each",
                   help="cut after each label (default), once after the job, or never")
    s.add_argument("--no-half-cut", action="store_true", help="full cut through the backing")
    s.add_argument("--density", type=int, default=0, help="-5..+5, + is darker (ink spread)")
    s.add_argument("--speed", type=int, default=0)
    s.add_argument("--margin", type=int, default=None, help="T frame value (default 42)")


def build_parser() -> argparse.ArgumentParser:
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
    args = build_parser().parse_args(argv)
    try:
        return args.run(args)
    except (px900.PX900Error, usb.core.USBError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
