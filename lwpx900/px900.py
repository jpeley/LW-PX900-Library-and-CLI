"""LW-PX900 driver: status, job options, multi-page raster printing, feed.

Verified on hardware (test labels T10-T41, 2026-11-29). With default options the
job is byte-identical to the one Epson's Mac Label Editor sends (tests/test_px900.py). Frame meanings come from the
community notes on Epson's LabelWorks SDK (see docs/PROTOCOL.md).

Session (EP0 control + bulk OUT 0x01)
-------------------------------------
getStatus (0xC1, 1, len 78)
ENGAGE    (0xC1, 2, len 3) -> 02 00 00
SOFT_RESET (0x21, 2)      GET_PORT_STATUS (0xA1, 1, len 1) -> 18      getStatus
bulk:  job env   @  {ST  C(cut)  D(density)  G
       per page  L(rows u32) T(margin u16) H(05) s(speed)  raster records  0C
       end       ESC @
poll getStatus ~100 ms: activity 00 -> 02 printing -> 05 print end -> 00
DISENGAGE (0xC1, 3, len 3) -> 03 00 00  (03 01 00 = still busy; never disengage early)

Raster record: 1B 2E 00 00 00 01 <dots u16> + dots/8 bytes, one per feed row.
Dot 0 is one tape edge; glyph tops point to the high-dot end. 360 dpi both ways
(14.17 dots/mm along the feed).

Calibration (GEOMETRY, GEOMETRY_KIND) exists only for tapes measured with a
ruler print; other tapes are refused until calibrated. See docs/CALIBRATION.md.
"""
from __future__ import annotations

import struct
import time
from dataclasses import dataclass, field

VID, PID = 0x04B8, 0x0705
OUT_EP = 0x01
DPI = 360
DOTS_PER_MM = DPI / 25.4

ACT_IDLE, ACT_PRINTING, ACT_DONE = 0x00, 0x02, 0x05
DISENGAGED = bytes([0x03, 0x00, 0x00])
ACTIVITY = {
    0x00: "idle", 0x01: "feeding", 0x02: "printing", 0x03: "data sending",
    0x04: "feed end", 0x05: "print end", 0x06: "pick-and-print printing",
    0x11: "device feeding", 0x12: "device printing", 0x13: "firmware updating",
    0x22: "waiting for tape removal", 0xFF: "unexpected error",
}

# Status byte 3: raw tape-width code (SDK MappedTapeWidth). Only 0x03 verified.
TAPE_WIDTH = {
    0x00: "no tape", 0x0B: "4 mm", 0x01: "6 mm", 0x02: "9 mm", 0x03: "12 mm",
    0x04: "18 mm", 0x05: "24 mm", 0x06: "36 mm", 0x07: "50 mm",
    0x11: "24 mm cable", 0x12: "36 mm cable", 0x21: "50 mm", 0x23: "100 mm",
}
# SDK tape-kind codes. Which status byte carries the kind is NOT verified yet
# (byte 4 is 00 = normal with the 12 mm tape; check with heat-shrink tube).
TAPE_KIND = {
    0x00: "normal", 0x01: "transfer", 0x10: "cable", 0x11: "index", 0x50: "olefin",
    0x52: "tube", 0x53: "PET", 0x54: "die-cut 1", 0x55: "die-cut 2", 0x56: "die-cut 3",
    0x61: "die-cut ellipse", 0x62: "die-cut rounded", 0x70: "heat-shrink tube",
    0x80: "vinyl", 0x72: "cleaning",
}


@dataclass(frozen=True)
class Geometry:
    dots: int          # raster record width (dots across the head for this tape)
    lo: int            # lowest printable dot for content
    hi: int            # highest printable dot for content
    margin: int = 42   # T frame value the app used


# Raw tape-width code -> geometry. 12 mm: T11 ruler, all 144 dots land on the tape.
GEOMETRY = {
    0x03: Geometry(dots=144, lo=6, hi=137),
}
# Non-normal tape kinds: (raw width code, tape kind byte 4) -> geometry.
# 3 mm heat-shrink tube (code 0x01, kind 0x70), T22 ruler 2026-11-29: bars at dots
# 0..64 printed, 72 did not; ~2 mm / 3 mm blank tube outside the head's reach.
GEOMETRY_KIND = {
    (0x01, 0x70): Geometry(dots=144, lo=3, hi=66),
    # 21 mm heat-shrink tube (code 0x05, kind 0x70), T24 numbered ruler 2026-11-29:
    # dots 0..280 printed, the "288" label was cut off at ~284.
    (0x05, 0x70): Geometry(dots=288, lo=3, hi=278),
}
# Measured names for non-normal cartridges (the width code alone is misleading).
KIND_WIDTH = {(0x01, 0x70): "3 mm tube", (0x05, 0x70): "21 mm tube"}
APP_BAND_12MM = (94, 130)


def geometry_for(raw: bytes) -> Geometry | None:
    """Geometry for a status reply: kind-specific first, plain width only for normal tape."""
    code, kind = raw[3], raw[4]
    if (code, kind) in GEOMETRY_KIND:
        return GEOMETRY_KIND[(code, kind)]
    return GEOMETRY.get(code) if kind == 0x00 else None   # the band the app's default font used


class PX900Error(RuntimeError):
    pass


# ---------------------------------------------------------------- status

@dataclass
class Status:
    raw: bytes

    @property
    def activity(self) -> int:
        return self.raw[1]

    @property
    def activity_name(self) -> str:
        return ACTIVITY.get(self.activity, f"0x{self.activity:02x}")

    @property
    def tape_code(self) -> int:
        return self.raw[3]

    @property
    def tape_width(self) -> str:
        if (self.tape_code, self.raw[4]) in KIND_WIDTH:
            return KIND_WIDTH[(self.tape_code, self.raw[4])]
        return TAPE_WIDTH.get(self.tape_code, f"unknown 0x{self.tape_code:02x}")

    @property
    def tape_kind_guess(self) -> str:
        return TAPE_KIND.get(self.raw[4], f"0x{self.raw[4]:02x}")

    @property
    def geometry(self) -> Geometry | None:
        return geometry_for(self.raw)

    @property
    def cover_open(self) -> bool:
        """Cover open: byte 2 = 0x21 and byte 5 bit 7 (observed 2026-11-29)."""
        return self.raw[2] == 0x21 or bool(self.raw[5] & 0x80)

    @property
    def problem(self) -> str | None:
        """Why the printer should not print now, or None."""
        if self.cover_open:
            return "top cover is open (the PX900 prints anyway, with ribbon defects: T39)"
        if self.tape_code == 0x00:
            return "no tape cartridge"
        return None

    def describe(self) -> str:
        return (f"activity={self.activity_name} tape={self.tape_width} "
                f"(code 0x{self.tape_code:02x}) byte2=0x{self.raw[2]:02x} "
                f"kind?={self.tape_kind_guess} head={self.raw[:20].hex(' ')}")


def diff_status(a: bytes, b: bytes) -> list[tuple[int, int, int]]:
    """Byte positions that differ between two status reads (for decoding errors)."""
    return [(i, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]


# ---------------------------------------------------------------- job encoding

CUT_MODES = ("each", "job", "none")


@dataclass
class JobOptions:
    cut: str = "each"        # cut after each label | after the whole job | never
    half_cut: bool = True    # cut the label but not the backing (verified default)
    density: int = 0         # darkness -5..+5 (+ = darker); sent as D = 5 - density
    speed: int = 0           # s frame; 0 = app default (SDK: 0 slow, 2 fast on cap-4 models)
    margin: int | None = None  # T frame; None = geometry default (42)
    tail_mm: float | None = None  # extra feed after the job; None = 20 mm when cut="none" (enough to grip for a scissor cut)

    def cut_bytes(self) -> bytes:
        if self.cut not in CUT_MODES:
            raise ValueError(f"cut must be one of {CUT_MODES}")
        if self.cut == "none":
            return b"\x00\x00\x00\x00"
        first = 0x02 if self.half_cut else 0x01
        each = (0x02 if self.half_cut else 0x01) if self.cut == "each" else 0x00
        return bytes([first, each, 0x01, 0x01])


def frame(cmd: int | str, params: bytes = b"") -> bytes:
    c = ord(cmd) if isinstance(cmd, str) else cmd
    return bytes([0x1B, 0x7B, len(params) + 3, c]) + params + bytes([(c + sum(params)) & 0xFF, 0x7D])


def job_env(opts: JobOptions | None = None) -> bytes:
    o = opts or JobOptions()
    if not -5 <= o.density <= 5:
        raise ValueError("density must be -5..+5")
    return (frame("@") + frame(0x7B, b"\x00\x00ST") + frame("C", o.cut_bytes())
            + frame("D", bytes([5 - o.density])) + frame("G"))  # D byte is BRIGHTNESS: low = hotter (T30-T32, 2026-11-29)


def page_env(rows: int, opts: JobOptions | None = None, geom: Geometry | None = None) -> bytes:
    o = opts or JobOptions()
    margin = o.margin if o.margin is not None else (geom.margin if geom else 42)
    return (frame("L", struct.pack("<I", rows)) + frame("T", struct.pack("<H", margin))
            + frame("H", b"\x05") + frame("s", bytes([o.speed])))


def job_header(rows: int, t_param: int = 42) -> tuple[bytes, bytes]:
    """The app's exact single-page header (kept for the capture regression test)."""
    return job_env(), page_env(rows, JobOptions(margin=t_param))


def raster(columns: list, dots: int = 144) -> bytes:
    """columns[k] = dot indices inked at feed row k."""
    nbytes = (dots + 7) // 8
    out = bytearray()
    for col in columns:
        bm = bytearray(nbytes)
        for d in col:
            if not 0 <= d < dots:
                raise ValueError(f"dot {d} outside 0..{dots - 1}")
            bm[d // 8] |= 0x80 >> (d % 8)
        out += b"\x1b\x2e\x00\x00\x00\x01" + struct.pack("<H", dots) + bm
    return bytes(out)


def build_job(pages: list[list], opts: JobOptions | None = None,
              geom: Geometry = GEOMETRY[0x03]) -> list[bytes]:
    """Bulk writes for a job: env, then per page (page env, raster, FF), then ESC @."""
    if not pages:
        raise ValueError("no pages")
    chunks = [job_env(opts)]
    for cols in pages:
        chunks += [page_env(len(cols), opts, geom), raster(cols, geom.dots), b"\x0c"]
    chunks.append(frame("@"))
    return chunks


# ---------------------------------------------------------------- rendering helpers

FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",          # macOS
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",       # Debian/Ubuntu
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",     # Fedora
    "C:/Windows/Fonts/arialbd.ttf",                               # Windows
)


def default_font() -> str:
    """Bold sans font for labels: $LWPX900_FONT, else the first installed candidate."""
    import os
    env = os.environ.get("LWPX900_FONT")
    if env:
        return env
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return path
    raise PX900Error("no bold TrueType font found; set LWPX900_FONT to a .ttf path")




def image_to_columns(img, hi: int) -> list[list[int]]:
    """1-bit PIL image (width = feed rows, height = dots across) -> columns.
    Image row 0 (top) lands on dot `hi`."""
    img = img.convert("1")
    px = img.load()
    cols = []
    for x in range(img.width):
        cols.append([hi - y for y in range(img.height) if px[x, y]])
    return cols


def columns_to_image(cols: list[list[int]], geom: Geometry):
    """Inverse of image_to_columns for a band image of height geom.hi - geom.lo + 1."""
    from PIL import Image
    img = Image.new("1", (len(cols), geom.hi - geom.lo + 1), 0)
    for x, col in enumerate(cols):
        for d in col:
            if geom.lo <= d <= geom.hi:
                img.putpixel((x, geom.hi - d), 1)
    return img


def render_text(text: str | list[str], lo: int = 94, hi: int = 130, margin_rows: int = 40,
                font_path: str | None = None, line_gap: float = 0.12, mirror: bool = False,
                length_rows: int | None = None, align: str = "center") -> list[list[int]]:
    """Render one or more lines along the feed, scaled to fill dots lo..hi."""
    from PIL import Image, ImageDraw, ImageFont
    lines = [text] if isinstance(text, str) else list(text)
    lines = [ln for ln in lines if ln.strip()] or [""]
    band = hi - lo + 1
    n = len(lines)
    gap = round(band * line_gap) if n > 1 else 0
    line_h = (band - gap * (n - 1)) // n
    font = ImageFont.truetype(font_path or default_font(), 96)
    # common cap-height scaling so every line has the same letter size
    ref = Image.new("1", (200, 200), 0)
    ImageDraw.Draw(ref).text((10, 10), "HgÅ", font=font, fill=1)
    rb = ref.getbbox()
    scale = line_h / (rb[3] - rb[1])
    glyphs = []
    for ln in lines:
        probe = Image.new("1", (8000, 200), 0)
        ImageDraw.Draw(probe).text((10, 10), ln, font=font, fill=1)
        box = probe.getbbox()
        if box is None:
            glyphs.append(None)
            continue
        g = probe.crop((box[0], rb[1], box[2], rb[3]))
        glyphs.append(g.resize((max(1, round(g.width * scale)), line_h)))
    width = max((g.width for g in glyphs if g), default=1)
    total = max(length_rows or 0, width + 2 * margin_rows)
    canvas = Image.new("1", (total, band), 0)
    for i, g in enumerate(glyphs):
        if g is None:
            continue
        x = {"left": margin_rows, "right": total - margin_rows - g.width}.get(align, (total - g.width) // 2)
        canvas.paste(g, (x, i * (line_h + gap)))
    if mirror:
        canvas = canvas.transpose(Image.FLIP_LEFT_RIGHT)
    return image_to_columns(canvas, hi)


def numbered_ruler(label_cols: list[list[int]], dots: int) -> list[list[int]]:
    """Ruler for wide/unknown tape: bars every 8th dot, long every 32nd, then each
    long bar's dot number (~22 dots tall, reading along the feed) at that position."""
    cols = list(label_cols) + [[] for _ in range(10)]
    for k in range(40):
        cols.append([d for d in range(dots) if (d % 32 == 0) or (d % 8 == 0 and k < 20)])
    cols += [[] for _ in range(8)]
    nums = [render_text(str(d), max(0, d - 11), min(dots - 1, d + 11), margin_rows=0)
            for d in range(0, dots, 32)]
    width = max(len(n) for n in nums)
    for k in range(width):
        cols.append(sorted({x for n in nums if k < len(n) for x in n[k]}))
    return cols + [[] for _ in range(40)]


def ruler(label_cols: list[list[int]], dots: int, rows: int = 220) -> list[list[int]]:
    """Calibration print: given label, then bars every 8th dot (long every 16th)."""
    cols = list(label_cols) + [[] for _ in range(10)]
    for k in range(rows):
        cols.append([d for d in range(dots) if (d % 16 == 0 and k < 60) or (d % 8 == 0 and k < 30)])
    return cols + [[] for _ in range(40)]


# ---------------------------------------------------------------- device I/O

@dataclass
class PrintResult:
    transitions: list[int] = field(default_factory=list)
    seconds: float = 0.0
    disengage: bytes = b""
    log: list[str] = field(default_factory=list)
    final: Status | None = None
    problems: list[str] = field(default_factory=list)   # e.g. cover opened mid-job

    @property
    def ok(self) -> bool:
        return (ACT_PRINTING in self.transitions and self.transitions[-1] == ACT_IDLE
                and self.disengage == b"\x03\x00\x00" and not self.problems)


def _status(dev) -> bytes:
    return bytes(dev.ctrl_transfer(0xC1, 1, 0, 0, 78, timeout=2000))


def open_device():
    import usb.core
    dev = usb.core.find(idVendor=VID, idProduct=PID)
    if dev is None:
        raise PX900Error("LW-PX900 not on the bus (asleep? press power)")
    try:
        dev.set_configuration()
    except Exception:  # noqa: BLE001  (already configured)
        pass
    return dev


def release(dev) -> None:
    """Release the claimed interface so the next job (same process or another) can open it."""
    import usb.util
    usb.util.dispose_resources(dev)


def read_status(dev=None) -> Status:
    return Status(_status(dev or open_device()))


def tape_code(dev) -> int:
    return _status(dev)[3]


def _session_open(dev, note):
    st = _status(dev)
    why = Status(st).problem
    if why:
        raise PX900Error(f"not printing: {why}")
    if st[1] != ACT_IDLE:
        note(f"not idle ({ACTIVITY.get(st[1], hex(st[1]))}); USB reset")
        dev.reset(); time.sleep(1.5)
        dev = open_device()
        st = _status(dev)
        if st[1] != ACT_IDLE:
            raise PX900Error(f"printer not idle after reset (activity 0x{st[1]:02x})")
    r = bytes(dev.ctrl_transfer(0xC1, 2, 0, 0, 3, timeout=2000))
    if r != b"\x02\x00\x00":
        dev.ctrl_transfer(0xC1, 3, 0, 0, 3, timeout=2000)
        raise PX900Error(f"engage refused: {r.hex(' ')}")
    dev.ctrl_transfer(0x21, 2, 0, 0, None, timeout=2000)      # SOFT_RESET
    dev.ctrl_transfer(0xA1, 1, 0, 0, 1, timeout=2000)         # GET_PORT_STATUS
    _status(dev)
    return dev


def _wait_done(dev, res: PrintResult, note, timeout_s: float, settle_s: float = 0.6) -> None:
    """Poll until the printer went busy and then stayed idle for settle_s."""
    t0 = time.time()
    idle_since = None
    while time.time() - t0 < timeout_s:
        raw = _status(dev)
        a = raw[1]
        why = Status(raw).problem
        if why and why not in res.problems:
            # The PX900 runs the whole print cycle with the lid open and reports
            # success, but nothing (or only part) reaches the tape (T39).
            res.problems.append(why)
            note(f"t+{time.time() - t0:.2f}s PROBLEM: {why}")
        if not res.transitions or res.transitions[-1] != a:
            res.transitions.append(a)
            note(f"t+{time.time() - t0:.2f}s {ACTIVITY.get(a, hex(a))}")
        if a == ACT_IDLE and len(res.transitions) > 1:
            idle_since = idle_since or time.time()
            if time.time() - idle_since >= settle_s:
                break
        else:
            idle_since = None
        time.sleep(0.1)
    res.seconds = time.time() - t0


def print_pages(dev, pages: list[list], opts: JobOptions | None = None,
                geom: Geometry | None = None, timeout_s: float = 180.0,
                say=lambda s: None) -> PrintResult:
    res = PrintResult()

    def note(s: str) -> None:
        res.log.append(s); say(s)

    if geom is None:
        st = Status(_status(dev))
        geom = st.geometry
        if geom is None:
            raise PX900Error(f"{st.tape_width} / {st.tape_kind_guess} not calibrated yet")
    chunks = build_job(pages, opts, geom)
    dev = _session_open(dev, note)
    # same write pattern as the app: env, then per page (page env, raster), status, FF; end
    dev.write(OUT_EP, chunks[0], timeout=3000)
    for i in range(len(pages)):
        pe, ras, ff = chunks[1 + 3 * i: 4 + 3 * i]
        dev.write(OUT_EP, pe, timeout=3000)
        dev.write(OUT_EP, ras, timeout=30000)
        _status(dev)
        dev.write(OUT_EP, ff, timeout=3000)
    dev.write(OUT_EP, chunks[-1], timeout=3000)
    _wait_done(dev, res, note, timeout_s)
    res.disengage = bytes(dev.ctrl_transfer(0xC1, 3, 0, 0, 3, timeout=2000))
    res.final = Status(_status(dev))
    note(f"disengage -> {res.disengage.hex(' ')}")
    for i in range(tail_feeds(opts) if res.ok else 0):
        f = feed(dev, cut=False)
        note(f"tail feed {i + 1}: " + ("ok" if f.disengage == DISENGAGED else str(f.transitions)))
    release(dev)
    return res


def print_job(dev, job_env_b: bytes, page_env_b: bytes, raster_bytes: bytes,
              timeout_s: float = 120.0, say=lambda s: None) -> PrintResult:
    """Legacy single-page entry point (pre-built frames)."""
    res = PrintResult()

    def note(s: str) -> None:
        res.log.append(s); say(s)

    dev = _session_open(dev, note)
    dev.write(OUT_EP, job_env_b, timeout=3000)
    dev.write(OUT_EP, page_env_b, timeout=3000)
    dev.write(OUT_EP, raster_bytes, timeout=10000)
    _status(dev)
    dev.write(OUT_EP, b"\x0c", timeout=3000)
    dev.write(OUT_EP, frame("@"), timeout=3000)
    _wait_done(dev, res, note, timeout_s)
    res.disengage = bytes(dev.ctrl_transfer(0xC1, 3, 0, 0, 3, timeout=2000))
    note(f"disengage -> {res.disengage.hex(' ')}")
    release(dev)
    return res


FEED_STEP_MM = 9.5   # one no-cut feed command, measured on 3 mm tube (2026-11-29)
LENGTH_OVERHEAD_MM = 4.0  # printer adds ~4 mm to a fixed-length label (T21: 60 mm asked, 64 mm cut, 12 mm tape)


def tail_feeds(opts: JobOptions | None) -> int:
    """Feed commands to send after a job so a no-cut print can be cut by hand.
    Blank rows do not work: the printer drops trailing blank rows (T24)."""
    o = opts or JobOptions()
    tail = o.tail_mm if o.tail_mm is not None else (20.0 if o.cut == "none" else 0.0)
    return max(0, round(tail / FEED_STEP_MM))


def feed(dev, cut: bool = True, timeout_s: float = 30.0, say=lambda s: None) -> PrintResult:
    """EXPERIMENTAL: SDK tape-feed command ESC { 04 2B 0x 2x } inside a session."""
    res = PrintResult()

    def note(s: str) -> None:
        res.log.append(s); say(s)

    dev = _session_open(dev, note)
    dev.write(OUT_EP, frame(0x2B, b"\x01" if cut else b"\x00"), timeout=3000)
    _wait_done(dev, res, note, timeout_s)
    res.disengage = bytes(dev.ctrl_transfer(0xC1, 3, 0, 0, 3, timeout=2000))
    note(f"disengage -> {res.disengage.hex(' ')}")
    release(dev)
    return res


# ---------------------------------------------------------------- high level

def cap_ratio(font_path: str | None = None) -> float:
    """Capital-letter height / full line box ("HgÅ") for the render font (~0.68 for Arial Bold)."""
    from PIL import Image, ImageDraw, ImageFont
    f = ImageFont.truetype(font_path or default_font(), 96)

    def bb(t):
        im = Image.new("1", (400, 200), 0)
        ImageDraw.Draw(im).text((10, 10), t, font=f, fill=1)
        return im.getbbox()
    a, h = bb("HgÅ"), bb("H")
    return (h[3] - h[1]) / (a[3] - a[1])


def text_band(geom: Geometry, height_mm: float | None) -> tuple[int, int]:
    """Dot band for text. height_mm = CAPITAL-letter height (what a ruler on a 'T'
    measures); the band is taller to leave room for accents and descenders."""
    if not height_mm:
        return geom.lo, geom.hi
    h = round(height_mm * DOTS_PER_MM / cap_ratio())
    if h > geom.hi - geom.lo + 1:
        raise PX900Error(f"capital height {height_mm} mm needs {h / DOTS_PER_MM:.1f} mm; only "
                         f"{(geom.hi - geom.lo + 1) / DOTS_PER_MM:.1f} mm printable on this tape")
    lo = (geom.lo + geom.hi + 1 - h) // 2
    return lo, lo + h - 1


def text_pages(lines: str | list[str], geom: Geometry, copies: int = 1, mirror: bool = False,
               length_mm: float | None = None, align: str = "center",
               height_mm: float | None = None) -> list[list]:
    rows = round((length_mm - LENGTH_OVERHEAD_MM) * DOTS_PER_MM) if length_mm else None
    lo, hi = text_band(geom, height_mm)
    cols = render_text(lines, lo, hi, mirror=mirror, length_rows=rows, align=align)
    return [cols] * copies


def print_text(lines: str | list[str], opts: JobOptions | None = None, copies: int = 1,
               mirror: bool = False, length_mm: float | None = None, align: str = "center",
               height_mm: float | None = None, dry_run: bool = False, say=print) -> tuple[bytes, PrintResult | None]:
    dev = None if dry_run else open_device()
    st = Status(bytes([0x14, 0, 0, 0x03]) + bytes(74)) if dry_run else Status(_status(dev))
    geom = st.geometry
    if geom is None:
        raise PX900Error(f"{st.tape_width} / {st.tape_kind_guess} not calibrated yet")
    pages = text_pages(lines, geom, copies, mirror, length_mm, align, height_mm)
    job = b"".join(build_job(pages, opts, geom))
    if dry_run:
        return job, None
    return job, print_pages(dev, pages, opts, geom, say=say)
