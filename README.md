# lwpx900

A Python driver and command-line tool for the **Epson LabelWorks LW-PX900** label printer over USB. It covers text, graphics, barcodes, QR codes, cut modes and heat-shrink tube. It doesn't need Epson's software.

> Not affiliated with or endorsed by Seiko Epson. "Epson" and "LabelWorks" are trademarks of Seiko Epson Corporation. This project contains no Epson code, firmware or documentation. The protocol was worked out from USB traffic for interoperability.

## Install

```bash
pip install -e .            # Python ≥ 3.9; pulls pyusb, Pillow, python-barcode, segno
```

libusb must be installed (`brew install libusb` on macOS, `apt install libusb-1.0-0` on Linux). Text uses a bold sans font. The driver finds Arial Bold or DejaVu Sans Bold, or you can set `LWPX900_FONT=/path/to/font.ttf`.

## Use

```bash
lwpx900 status                                   # activity, tape width/kind, cover
lwpx900 print "Rack 4" "Port 12"                 # two lines, filling the tape
lwpx900 print --height 5 --copies 3 "SERVER-01"  # 5 mm capitals, 3 labels
lwpx900 print --cut none "Cable A"                # no cut, extra feed for scissors (tube)
lwpx900 barcode code128 "PX900-0042" --caption "Asset"
lwpx900 qr "https://example.com" --caption "Docs"
lwpx900 ruler T42 --dots 512                     # calibrate a new tape width
lwpx900 feed                                     # feed and cut
```

Common options:
- `--cut each|job|none`: after each label (default), once after the job, or never.
- `--no-half-cut`: full cut through the backing.
- `--density -5..5`: positive is darker.
- `--mirror`, `--length MM`, `--align left|center|right`.
- `--dry-run --save job.bin`: write the bytes without printing.

From Python:

```python
from lwpx900 import px900, codes

job, result = px900.print_text(["Line one", "Line two"], px900.JobOptions(cut="job"), copies=2)
print(result.ok, result.problems)

dev = px900.open_device()
st = px900.read_status(dev)                     # st.tape_width, st.geometry, st.problem
geom = st.geometry
img = codes.qr_image("hello", geom.hi - geom.lo + 1)   # any 1-bit PIL image works
px900.print_pages(dev, [px900.image_to_columns(img, geom.hi)], geom=geom)
```

## Layout

| Path | What it is |
| --- | --- |
| `lwpx900/px900.py` | The driver: status decoding, tape geometry, job encoding, the USB session, text rendering, rulers, feed |
| `lwpx900/codes.py` | Barcodes (Code 128/39, EAN-13/8, UPC-A, ITF, Codabar) and QR codes as images, with bar-width correction |
| `lwpx900/cli.py` | The `lwpx900` command |
| `tests/` | Unit tests, including a byte-for-byte check against the official app's job (`fixtures/app_job_correct_5980.bin`) |
| `docs/PROTOCOL.md` | The USB protocol: session, frames, status bytes, tape codes |
| `docs/CALIBRATION.md` | Measured tapes and how to add one |
| `tools/extract_bulk.py` | Rebuilds bulk transfers from a Cynthion/Packetry USB capture |
| `captures/mac-label-editor-hello.pcapng` | The reference capture: Epson's Mac Label Editor printing "Hello" on 12 mm tape. Open it in Packetry or Wireshark; `tests/test_capture.py` rebuilds the job fixture from it |
| `examples/` | Icon drawing, a density sweep, barcode samples, a status logger |

**Where to start reading:** the docstring at the top of `lwpx900/px900.py`. It explains the terms (dot, column, band, page) and the USB session, and the module follows the same order: tape tables → status → job encoding → rendering → device I/O → high-level helpers. Then read `print_pages()`, the core entry point. `docs/PROTOCOL.md` has the byte-level details.

Everything you print is an image. Text, icons and codes render to 1-bit images whose height is the tape's printable band. `image_to_columns` turns an image into raster rows, and `print_pages` sends one or more pages as a single job.

## Supported tapes

| Tape | Status |
| --- | --- |
| 12 mm tape | ✅ |
| 3 mm heat-shrink tube | ✅ |
| 21 mm heat-shrink tube | ✅ |

Other widths are refused until calibrated (`lwpx900 ruler`, then add a row to `GEOMETRY`); see `docs/CALIBRATION.md`.

## Tests

```bash
pip install pytest && pytest -q
```

The tests don't need a printer.

## Credits

Frame names and the tape-width mapping come from [tyalie/RE-epson-label-printer](https://github.com/tyalie/RE-epson-label-printer). Related LabelWorks projects: [aki263/lw-px900](https://github.com/aki263/lw-px900), [eoleedi/ha-epson-labelworks](https://github.com/eoleedi/ha-epson-labelworks) and [igrbtn/LW700Print](https://github.com/igrbtn/LW700Print).
