"""Driver for the Epson LabelWorks LW-PX900 label printer over USB.

Read this first
===============
The printer is a 360 dpi thermal-transfer printer. A *job* is a stream of
small command frames plus a bitmap sent one row at a time ("raster records").
The printer has no fonts of its own as far as this driver is concerned:
everything (text, icons, barcodes) is drawn on the host as a black-and-white
image and sent as raster.

The module is organised top to bottom in the order you need it:

  1. Constants and tape tables  - what the status bytes mean, and which dots
                                  of the print head land on each kind of tape.
  2. Status                     - decoding the 78-byte status reply.
  3. Job encoding               - turning options + bitmap rows into bytes.
  4. Rendering helpers          - text and calibration rulers as bitmap rows.
  5. Device I/O                 - the USB session that actually prints.
  6. High-level helpers         - print_text() and friends.

Terminology used throughout
---------------------------
* **dot**     - one heating element of the print head, i.e. one pixel ACROSS
                the tape. Dot 0 is at one edge of the head.
* **row** / **column** - one step of tape FEED. The code calls a single feed
                step a "column" because a label is stored as a list of them:
                ``columns[k]`` is the list of dot numbers that are black at
                feed step k. (Think of the label lying horizontally: each
                column is a vertical slice of it.)
* **band**    - the range of dots ``lo..hi`` that actually lands on the loaded
                tape (the head is wider than narrow tapes).
* **page**    - one label. A job can hold several pages (copies, batches).

USB session (what print_pages() does)
-------------------------------------
Control requests go to endpoint 0; job data goes to bulk OUT endpoint 0x01::

    getStatus        (bmRequestType 0xC1, bRequest 1, 78 bytes)
    ENGAGE           (0xC1, 2, 3 bytes)  -> 02 00 00 means "ready"
    SOFT_RESET       (0x21, 2, no data)
    GET_PORT_STATUS  (0xA1, 1, 1 byte)   -> 18
    getStatus
    bulk:  job env   @  {ST  C(cut)  D(density)  G
           per page  L(rows) T(margin) H(05) s(speed)  raster records  0C
           end       @
    poll getStatus every ~100 ms: activity 00 -> 02 printing -> 05 print end -> 00
    DISENGAGE        (0xC1, 3, 3 bytes)  -> 03 00 00  (03 01 00 = still busy)

Never disengage while the printer still reports "printing"; a label takes
5-9 seconds.

Where the facts come from: a USB capture of Epson's own Mac app (with default
options this module produces exactly the same bytes - see tests/test_px900.py),
community notes on Epson's SDK (docs/PROTOCOL.md), and test prints on a real
printer (docs/CALIBRATION.md). Tapes that have not been measured with a ruler
print are refused rather than guessed.
"""
from __future__ import annotations

import struct
import time
from dataclasses import dataclass, field

# =============================================================================
# 1. Constants and tape tables
# =============================================================================

# USB identity. Every LabelWorks model uses this vendor/product ID pair.
VID, PID = 0x04B8, 0x0705
OUT_EP = 0x01                 # bulk OUT endpoint that receives job data

# The head prints 360 dots per inch across the tape, and the tape advances in
# steps of the same size, so 1 mm = 14.17 dots in both directions.
DPI = 360
DOTS_PER_MM = DPI / 25.4

# Status byte 1 is the printer's "activity". These three matter most:
ACT_IDLE, ACT_PRINTING, ACT_DONE = 0x00, 0x02, 0x05
# Reply to DISENGAGE when the printer released the session cleanly.
DISENGAGED = bytes([0x03, 0x00, 0x00])
# Human-readable names for every activity code the SDK knows about.
ACTIVITY = {
    0x00: "idle", 0x01: "feeding", 0x02: "printing", 0x03: "data sending",
    0x04: "feed end", 0x05: "print end", 0x06: "pick-and-print printing",
    0x11: "device feeding", 0x12: "device printing", 0x13: "firmware updating",
    0x22: "waiting for tape removal", 0xFF: "unexpected error",
}

# Status byte 3 is a RAW tape-width code. Epson's SDK passes it through a
# lookup table before use, so published tables that list the SDK's *index*
# (where 3 means 9 mm) are off by one. These are the raw codes; only 0x03
# (12 mm) has been checked against a real cartridge for normal tape.
TAPE_WIDTH = {
    0x00: "no tape", 0x0B: "4 mm", 0x01: "6 mm", 0x02: "9 mm", 0x03: "12 mm",
    0x04: "18 mm", 0x05: "24 mm", 0x06: "36 mm", 0x07: "50 mm",
    0x11: "24 mm cable", 0x12: "36 mm cable", 0x21: "50 mm", 0x23: "100 mm",
}

# Status byte 4 is the tape *kind*. Confirmed: 0x00 for normal tape and 0x70
# for heat-shrink tube. The other names come from the SDK and are unverified.
TAPE_KIND = {
    0x00: "normal", 0x01: "transfer", 0x10: "cable", 0x11: "index", 0x50: "olefin",
    0x52: "tube", 0x53: "PET", 0x54: "die-cut 1", 0x55: "die-cut 2", 0x56: "die-cut 3",
    0x61: "die-cut ellipse", 0x62: "die-cut rounded", 0x70: "heat-shrink tube",
    0x80: "vinyl", 0x72: "cleaning",
}


@dataclass(frozen=True)
class Geometry:
    """Where to print on one kind of cartridge.

    dots    - how many dots each raster record describes (the record width).
    lo, hi  - the lowest and highest dot that land on the tape with a small
              safety margin; content is drawn only inside lo..hi.
    margin  - value for the job's T frame (the official app always sends 42).
    """
    dots: int
    lo: int
    hi: int
    margin: int = 42


# Calibrated normal tapes, keyed by raw width code (status byte 3).
# 12 mm: a ruler print showed all 144 dots land on the tape with ~1 mm spare
# on each side, so content may use dots 6..137.
GEOMETRY = {
    0x03: Geometry(dots=144, lo=6, hi=137),
}

# Calibrated special tapes, keyed by (width code, kind byte). Needed because a
# tube can report the same width code as an ordinary tape of different size.
GEOMETRY_KIND = {
    # 3 mm heat-shrink tube: ruler bars at dots 0..64 printed, 72 did not.
    (0x01, 0x70): Geometry(dots=144, lo=3, hi=66),
    # 21 mm heat-shrink tube: numbered ruler printed 0..280; "288" was cut off.
    (0x05, 0x70): Geometry(dots=288, lo=3, hi=278),
}

# Display names for special cartridges (their width code alone is misleading:
# the 21 mm tube reports the 24 mm code).
KIND_WIDTH = {(0x01, 0x70): "3 mm tube", (0x05, 0x70): "21 mm tube"}


def geometry_for(raw: bytes) -> Geometry | None:
    """Pick the calibration for a status reply, or None if the tape is unknown.

    Special kinds are looked up by (width, kind) first. Plain width lookup is
    used only for normal tape (kind 0), so an uncalibrated tube is never
    printed with a normal tape's geometry by accident.
    """
    code, kind = raw[3], raw[4]
    if (code, kind) in GEOMETRY_KIND:
        return GEOMETRY_KIND[(code, kind)]
    return GEOMETRY.get(code) if kind == 0x00 else None


class PX900Error(RuntimeError):
    """Anything the caller should see as a clear, printable error message."""


# =============================================================================
# 2. Status
# =============================================================================

@dataclass
class Status:
    """Decoded view of the 78-byte reply to the getStatus control request.

    Byte map (confirmed on hardware):
      1      activity (see ACTIVITY)
      2      0x21 while the top cover is open
      3      raw tape-width code (see TAPE_WIDTH)
      4      tape kind (see TAPE_KIND)
      5      bit 7 set while the cover is open
      17-18  0a 0a with tape, ff ff with tube
      37-38  a free-running counter; ignore
    """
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
        # Prefer a measured name for special cartridges, else the width table.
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
        """True while the top cover is open (byte 2 = 0x21, byte 5 bit 7)."""
        return self.raw[2] == 0x21 or bool(self.raw[5] & 0x80)

    @property
    def problem(self) -> str | None:
        """A reason not to print right now, or None if the printer is fine."""
        if self.cover_open:
            # Important quirk: with the cover open the printer runs a full
            # print cycle and reports success, but nothing reaches the tape.
            return "top cover is open (the PX900 prints anyway, with ribbon defects: T39)"
        if self.tape_code == 0x00:
            return "no tape cartridge"
        return None

    def describe(self) -> str:
        """One-line summary used by `lwpx900 status`."""
        return (f"activity={self.activity_name} tape={self.tape_width} "
                f"(code 0x{self.tape_code:02x}) byte2=0x{self.raw[2]:02x} "
                f"kind?={self.tape_kind_guess} head={self.raw[:20].hex(' ')}")


def diff_status(a: bytes, b: bytes) -> list[tuple[int, int, int]]:
    """List (index, old, new) for every byte that changed between two status reads.

    Handy for decoding new status bits: read status, change one thing on the
    printer (open the cover, swap a cartridge), read again, and diff.
    """
    return [(i, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]


# =============================================================================
# 3. Job encoding
# =============================================================================

# Allowed values for JobOptions.cut.
CUT_MODES = ("each", "job", "none")


@dataclass
class JobOptions:
    """Per-job settings. The defaults reproduce the official app exactly."""

    # When to cut: after every label ("each"), once at the end ("job"), or never.
    cut: str = "each"
    # Half cut slits the label layer but not the backing paper, making the
    # backing easy to peel. False = cut cleanly through both.
    half_cut: bool = True
    # Darkness from -5 to +5 (positive = darker). On this printer it mostly
    # changes how far ink spreads (fine white gaps fill in when darker), not
    # how black solid areas look.
    density: int = 0
    # Value of the `s` (speed) frame. 0 is what the app sends.
    speed: int = 0
    # Value of the `T` (margin) frame. None means "use the tape's default" (42).
    margin: int | None = None
    # Extra tape to feed after the job, in mm. None means 20 mm when cut="none"
    # (enough to grip and cut with scissors) and nothing otherwise.
    tail_mm: float | None = None

    def cut_bytes(self) -> bytes:
        """The four parameter bytes of the `C` (cut options) frame.

        Byte 0 = how to cut (01 full, 02 half), byte 1 = repeat that cut after
        every label (00 = only at the end of the job), bytes 2-3 = always 01 01.
        All six combinations match the SDK notes; "each" and "job" verified.
        """
        if self.cut not in CUT_MODES:
            raise ValueError(f"cut must be one of {CUT_MODES}")
        if self.cut == "none":
            return b"\x00\x00\x00\x00"
        first = 0x02 if self.half_cut else 0x01
        each = (0x02 if self.half_cut else 0x01) if self.cut == "each" else 0x00
        return bytes([first, each, 0x01, 0x01])


def frame(cmd: int | str, params: bytes = b"") -> bytes:
    """Build one control frame: ``1B 7B <len> <cmd> <params...> <sum> 7D``.

    * ``1B 7B`` is ESC "{", the frame start; ``7D`` ("}") ends it.
    * ``len`` counts cmd + params + checksum + "}" = len(params) + 3.
    * ``sum`` is the low byte of cmd + all params.

    Example: frame("D", b"\\x05") -> 1B 7B 04 44 05 49 7D
    """
    c = ord(cmd) if isinstance(cmd, str) else cmd
    return bytes([0x1B, 0x7B, len(params) + 3, c]) + params + bytes([(c + sum(params)) & 0xFF, 0x7D])


def job_env(opts: JobOptions | None = None) -> bytes:
    """The frames sent once at the start of every job.

    @  - "print end/feed"; the app starts every job with it.
    {  - constant 00 00 'S' 'T' (meaning unknown, always sent).
    C  - cut options (see JobOptions.cut_bytes).
    D  - density. The printer's byte is really BRIGHTNESS (lower = hotter, more
         ink), so the user-facing darkness is inverted: D = 5 - density.
    G  - constant, always sent.
    """
    o = opts or JobOptions()
    if not -5 <= o.density <= 5:
        raise ValueError("density must be -5..+5")
    return (frame("@") + frame(0x7B, b"\x00\x00ST") + frame("C", o.cut_bytes())
            + frame("D", bytes([5 - o.density])) + frame("G"))


def page_env(rows: int, opts: JobOptions | None = None, geom: Geometry | None = None) -> bytes:
    """The frames sent before each page (label).

    L - page length in feed rows (4-byte little-endian).
    T - margin (2-byte little-endian); 42 unless overridden.
    H - constant 05.
    s - print speed.
    """
    o = opts or JobOptions()
    margin = o.margin if o.margin is not None else (geom.margin if geom else 42)
    return (frame("L", struct.pack("<I", rows)) + frame("T", struct.pack("<H", margin))
            + frame("H", b"\x05") + frame("s", bytes([o.speed])))


def job_header(rows: int, t_param: int = 42) -> tuple[bytes, bytes]:
    """The app's exact single-page header; the regression test compares it to
    the captured job byte for byte."""
    return job_env(), page_env(rows, JobOptions(margin=t_param))


def raster(columns: list, dots: int = 144) -> bytes:
    """Encode bitmap rows as raster records.

    ``columns[k]`` lists the dot numbers that are black at feed step k. Each
    step becomes one record: the 8-byte header ``1B 2E 00 00 00 01 <dots LE16>``
    followed by dots/8 bytes, one bit per dot, most significant bit first
    (so dot 0 is bit 0x80 of the first byte).
    """
    nbytes = (dots + 7) // 8
    out = bytearray()
    for col in columns:
        bm = bytearray(nbytes)
        for d in col:
            if not 0 <= d < dots:
                raise ValueError(f"dot {d} outside 0..{dots - 1}")
            bm[d // 8] |= 0x80 >> (d % 8)        # set bit for dot d
        out += b"\x1b\x2e\x00\x00\x00\x01" + struct.pack("<H", dots) + bm
    return bytes(out)


def build_job(pages: list[list], opts: JobOptions | None = None,
              geom: Geometry = GEOMETRY[0x03]) -> list[bytes]:
    """Turn a list of pages into the list of bulk writes that make up a job.

    Layout: [job env] + for each page [page env, raster, 0C] + [@].
    0C is ASCII form feed and ends a page; the final @ ends the job. The list
    is kept in chunks (not joined) because print_pages() sends them with a
    status read in between, the way the app does.
    """
    if not pages:
        raise ValueError("no pages")
    chunks = [job_env(opts)]
    for cols in pages:
        chunks += [page_env(len(cols), opts, geom), raster(cols, geom.dots), b"\x0c"]
    chunks.append(frame("@"))
    return chunks


# =============================================================================
# 4. Rendering helpers
# =============================================================================
#
# Coordinate convention for images: an image is as wide as the label is long
# (x = feed step) and as tall as the printable band (y = across the tape).
# Image row 0 (the top) maps to dot `hi`, so the tops of letters point to the
# high-dot end of the head - that is the orientation the official app uses.

# Bold sans fonts to try, in order, when no font is given.
FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",          # macOS
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",       # Debian/Ubuntu
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",     # Fedora
    "C:/Windows/Fonts/arialbd.ttf",                               # Windows
)


def default_font() -> str:
    """Path of the font for labels: $LWPX900_FONT, else the first installed candidate."""
    import os
    env = os.environ.get("LWPX900_FONT")
    if env:
        return env
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return path
    raise PX900Error("no bold TrueType font found; set LWPX900_FONT to a .ttf path")


def image_to_columns(img, hi: int) -> list[list[int]]:
    """Convert a 1-bit PIL image into feed columns (see "Coordinate convention").

    Any non-zero pixel is printed black. Pixel (x, y) becomes dot ``hi - y`` in
    column x.
    """
    img = img.convert("1")
    px = img.load()
    cols = []
    for x in range(img.width):
        cols.append([hi - y for y in range(img.height) if px[x, y]])
    return cols


def columns_to_image(cols: list[list[int]], geom: Geometry):
    """The inverse of image_to_columns: columns -> a band-high 1-bit image.

    Useful for combining rendered text with other images (codes, icons).
    Dots outside geom.lo..geom.hi are dropped.
    """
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
    """Draw one or more lines of text so they exactly fill dots lo..hi.

    text         a string, or a list of strings for several lines
    lo, hi       the dot band to fill (defaults are the band the app's
                 default font used on 12 mm tape)
    margin_rows  blank feed rows before and after the text
    line_gap     space between lines, as a fraction of the band
    mirror       flip the label end-to-end (reads correctly from the back)
    length_rows  make the label at least this long (text is aligned inside)
    align        left / center / right within that length

    How the scaling works: the text is drawn large (96 px) and then shrunk.
    The vertical size is fixed by the reference string "HgÅ", which spans the
    tallest accent to the lowest descender, so every line gets the same letter
    size whatever characters it contains, and nothing is clipped.
    """
    from PIL import Image, ImageDraw, ImageFont
    lines = [text] if isinstance(text, str) else list(text)
    lines = [ln for ln in lines if ln.strip()] or [""]   # drop blank lines
    band = hi - lo + 1
    n = len(lines)
    gap = round(band * line_gap) if n > 1 else 0
    line_h = (band - gap * (n - 1)) // n                 # dots per line
    font = ImageFont.truetype(font_path or default_font(), 96)

    # Measure the reference box once; its height maps to line_h dots.
    ref = Image.new("1", (200, 200), 0)
    ImageDraw.Draw(ref).text((10, 10), "HgÅ", font=font, fill=1)
    rb = ref.getbbox()                                   # (left, top, right, bottom)
    scale = line_h / (rb[3] - rb[1])

    # Draw each line big, crop it to the reference height, and shrink it.
    glyphs = []
    for ln in lines:
        probe = Image.new("1", (8000, 200), 0)
        ImageDraw.Draw(probe).text((10, 10), ln, font=font, fill=1)
        box = probe.getbbox()
        if box is None:                                  # nothing visible (spaces)
            glyphs.append(None)
            continue
        g = probe.crop((box[0], rb[1], box[2], rb[3]))   # trim sides, keep ref height
        glyphs.append(g.resize((max(1, round(g.width * scale)), line_h)))

    # Lay the lines out on one canvas the height of the band.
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
    """Calibration print for wide or unknown tape.

    Prints `label_cols` (a test label such as "T24"), then tick bars across
    the head: a short bar every 8 dots and a long bar every 32 dots, followed
    by each long bar's dot number written at its own position. Reading the
    highest and lowest numbers that printed gives the tape's band directly.
    """
    cols = list(label_cols) + [[] for _ in range(10)]
    for k in range(40):
        # Long bars (every 32) run 40 rows; short bars (every 8) only 20.
        cols.append([d for d in range(dots) if (d % 32 == 0) or (d % 8 == 0 and k < 20)])
    cols += [[] for _ in range(8)]
    # Render each number in a ~22-dot band centred on its bar...
    nums = [render_text(str(d), max(0, d - 11), min(dots - 1, d + 11), margin_rows=0)
            for d in range(0, dots, 32)]
    # ...then merge all numbers column by column so they print side by side.
    width = max(len(n) for n in nums)
    for k in range(width):
        cols.append(sorted({x for n in nums if k < len(n) for x in n[k]}))
    return cols + [[] for _ in range(40)]


def ruler(label_cols: list[list[int]], dots: int, rows: int = 220) -> list[list[int]]:
    """Simpler calibration print for narrow tape (up to 144 dots).

    After the label: a bar every 8 dots (30 rows long) and every 16 dots
    (60 rows long). Count bars on the printed label to see which dots land.
    """
    cols = list(label_cols) + [[] for _ in range(10)]
    for k in range(rows):
        cols.append([d for d in range(dots) if (d % 16 == 0 and k < 60) or (d % 8 == 0 and k < 30)])
    return cols + [[] for _ in range(40)]


# =============================================================================
# 5. Device I/O
# =============================================================================

@dataclass
class PrintResult:
    """What happened during one job.

    transitions  every distinct activity value seen while polling,
                 e.g. [0, 2, 5, 0] = idle -> printing -> print end -> idle
    seconds      how long polling took
    disengage    the printer's reply to DISENGAGE (03 00 00 = clean)
    log          human-readable progress lines
    final        status read after disengaging
    problems     anything that went wrong mid-job (e.g. cover opened)
    """
    transitions: list[int] = field(default_factory=list)
    seconds: float = 0.0
    disengage: bytes = b""
    log: list[str] = field(default_factory=list)
    final: Status | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True if the printer printed, returned to idle, released cleanly and
        nothing went wrong along the way."""
        return (ACT_PRINTING in self.transitions and self.transitions[-1] == ACT_IDLE
                and self.disengage == DISENGAGED and not self.problems)


def _status(dev) -> bytes:
    """Raw getStatus control request (vendor IN request 1, 78 bytes)."""
    return bytes(dev.ctrl_transfer(0xC1, 1, 0, 0, 78, timeout=2000))


def open_device():
    """Find the printer on USB and make sure it is configured."""
    import usb.core
    dev = usb.core.find(idVendor=VID, idProduct=PID)
    if dev is None:
        # The PX900 powers off after inactivity and disappears from the bus.
        raise PX900Error("LW-PX900 not on the bus (asleep? press power)")
    _detach_kernel_driver(dev)
    try:
        dev.set_configuration()
    except Exception:  # noqa: BLE001  (already configured by an earlier call)
        pass
    return dev


def _detach_kernel_driver(dev) -> None:
    """Take the printer back from the operating system's printer driver.

    The PX900 is a USB printer-class device, so on Linux the kernel's `usblp`
    driver claims it (as /dev/usb/lpN). Status reads still work, but claiming
    the interface for printing fails with "Resource busy". Detaching needs no
    root, only access to the device (see the udev rule in the README).
    Elsewhere the call is unsupported or there is nothing to detach.
    """
    try:
        active = dev.is_kernel_driver_active(0)
    except Exception:                # noqa: BLE001  (NotImplementedError etc. on macOS / Windows)
        return
    if active:
        try:
            dev.detach_kernel_driver(0)
        except Exception as e:       # noqa: BLE001
            raise PX900Error(f"can't take the printer from the system's printer driver: {e}") from e


def release(dev) -> None:
    """Release the USB interface so the next job (same process or another) can claim it."""
    import usb.util
    usb.util.dispose_resources(dev)


def read_status(dev=None) -> Status:
    """Read and decode the status (opens the device if none is given)."""
    return Status(_status(dev or open_device()))


def _session_open(dev, note):
    """Start a print session; returns the (possibly re-opened) device.

    1. Refuse if the cover is open or there is no tape.
    2. If the printer is still busy from an earlier job, reset the USB device
       and check again.
    3. ENGAGE must answer 02 00 00 ("ready"); otherwise give the session back.
    4. SOFT_RESET and GET_PORT_STATUS, then one more status read - the exact
       sequence the official app uses.
    """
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
    r = bytes(dev.ctrl_transfer(0xC1, 2, 0, 0, 3, timeout=2000))       # ENGAGE
    if r != b"\x02\x00\x00":
        dev.ctrl_transfer(0xC1, 3, 0, 0, 3, timeout=2000)               # DISENGAGE
        raise PX900Error(f"engage refused: {r.hex(' ')}")
    dev.ctrl_transfer(0x21, 2, 0, 0, None, timeout=2000)                # SOFT_RESET
    dev.ctrl_transfer(0xA1, 1, 0, 0, 1, timeout=2000)                   # GET_PORT_STATUS
    _status(dev)
    return dev


def _wait_done(dev, res: PrintResult, note, timeout_s: float, settle_s: float = 0.6) -> None:
    """Poll status every 0.1 s until the job has finished.

    "Finished" means the printer left idle at least once (it started) and has
    then been idle again for settle_s seconds (so a brief idle between pages
    is not mistaken for the end). Each poll also checks for problems such as
    the cover being opened, which the printer itself does not treat as an error.
    """
    t0 = time.time()
    idle_since = None
    while time.time() - t0 < timeout_s:
        raw = _status(dev)
        a = raw[1]
        why = Status(raw).problem
        if why and why not in res.problems:
            # The PX900 completes its print cycle with the lid open and reports
            # success, but nothing (or only part) reaches the tape.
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
    """Print one job containing one or more pages. This is the core entry point.

    dev        from open_device()
    pages      list of pages; each page is a list of columns (see raster())
    opts       JobOptions (cut, density, ...); None = the app's defaults
    geom       tape geometry; None = look it up from the printer's status
    say        callback for progress lines, e.g. ``say=print``

    Returns a PrintResult; check ``.ok`` and ``.problems``.
    """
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

    # Send the job the same way the app does: job env, then for each page its
    # env and raster, a status read, and the form feed; finally the end frame.
    dev.write(OUT_EP, chunks[0], timeout=3000)
    for i in range(len(pages)):
        pe, ras, ff = chunks[1 + 3 * i: 4 + 3 * i]
        dev.write(OUT_EP, pe, timeout=3000)
        dev.write(OUT_EP, ras, timeout=30000)        # large; allow time
        _status(dev)
        dev.write(OUT_EP, ff, timeout=3000)
    dev.write(OUT_EP, chunks[-1], timeout=3000)

    _wait_done(dev, res, note, timeout_s)
    res.disengage = bytes(dev.ctrl_transfer(0xC1, 3, 0, 0, 3, timeout=2000))   # DISENGAGE
    res.final = Status(_status(dev))
    note(f"disengage -> {res.disengage.hex(' ')}")

    # With no cut, feed extra tape so the label can be cut by hand. This must
    # be feed commands: blank raster rows at the end of a page are dropped by
    # the printer and do not move the tape.
    for i in range(tail_feeds(opts) if res.ok else 0):
        f = feed(dev, cut=False)
        note(f"tail feed {i + 1}: " + ("ok" if f.disengage == DISENGAGED else str(f.transitions)))
    release(dev)
    return res


# Measured: one no-cut feed command advances about 9.5 mm.
FEED_STEP_MM = 9.5
# Measured: a label asked to be 60 mm long came out 64 mm, so the printer adds
# about 4 mm; text_pages() subtracts it.
LENGTH_OVERHEAD_MM = 4.0


def tail_feeds(opts: JobOptions | None) -> int:
    """How many feed commands to send after a job (see JobOptions.tail_mm)."""
    o = opts or JobOptions()
    tail = o.tail_mm if o.tail_mm is not None else (20.0 if o.cut == "none" else 0.0)
    return max(0, round(tail / FEED_STEP_MM))


def feed(dev, cut: bool = True, timeout_s: float = 30.0, say=lambda s: None) -> PrintResult:
    """Feed the tape (and cut it, if cut=True) in its own session.

    Sends the SDK's tape-feed frame ``{ 2B 01 }`` (feed and cut) or
    ``{ 2B 00 }`` (feed only). Activity goes 01 feeding -> 04 feed end -> 00.
    The printer has no reverse feed.
    """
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


# =============================================================================
# 6. High-level helpers
# =============================================================================

def cap_ratio(font_path: str | None = None) -> float:
    """Height of a capital letter divided by the full "HgÅ" box for the font.

    render_text() sizes text by the full box (accent top to descender bottom),
    but people measure capital letters. This ratio (~0.68 for Arial Bold)
    converts between the two.
    """
    from PIL import Image, ImageDraw, ImageFont
    f = ImageFont.truetype(font_path or default_font(), 96)

    def bb(t):
        im = Image.new("1", (400, 200), 0)
        ImageDraw.Draw(im).text((10, 10), t, font=f, fill=1)
        return im.getbbox()
    a, h = bb("HgÅ"), bb("H")
    return (h[3] - h[1]) / (a[3] - a[1])


def text_band(geom: Geometry, height_mm: float | None) -> tuple[int, int]:
    """Choose the dot band for text.

    No height: the whole printable band (text fills the tape).
    With height_mm: a band centred on the tape, sized so CAPITAL letters come
    out height_mm tall (what a ruler on a "T" measures). Raises PX900Error if
    that does not fit on the loaded tape.
    """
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
    """Render text into `copies` identical pages for the given tape geometry.

    length_mm is the finished label length; the printer's own ~4 mm addition
    is subtracted here so the cut label measures what was asked for.
    """
    rows = round((length_mm - LENGTH_OVERHEAD_MM) * DOTS_PER_MM) if length_mm else None
    lo, hi = text_band(geom, height_mm)
    cols = render_text(lines, lo, hi, mirror=mirror, length_rows=rows, align=align)
    return [cols] * copies


def print_text(lines: str | list[str], opts: JobOptions | None = None, copies: int = 1,
               mirror: bool = False, length_mm: float | None = None, align: str = "center",
               height_mm: float | None = None, dry_run: bool = False,
               say=print) -> tuple[bytes, PrintResult | None]:
    """One call to print text: find the printer, check the tape, render, print.

    Returns (job_bytes, result). With dry_run=True nothing is sent, 12 mm tape
    is assumed, and result is None - useful for tests or saving a job file.
    """
    dev = None if dry_run else open_device()
    # For a dry run, fake a status reply that says "12 mm normal tape".
    st = Status(bytes([0x14, 0, 0, 0x03]) + bytes(74)) if dry_run else Status(_status(dev))
    geom = st.geometry
    if geom is None:
        raise PX900Error(f"{st.tape_width} / {st.tape_kind_guess} not calibrated yet")
    pages = text_pages(lines, geom, copies, mirror, length_mm, align, height_mm)
    job = b"".join(build_job(pages, opts, geom))
    if dry_run:
        return job, None
    return job, print_pages(dev, pages, opts, geom, say=say)
