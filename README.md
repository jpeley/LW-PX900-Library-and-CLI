# lwpx900

A Python driver and command-line tool for the **Epson LabelWorks LW-PX900** label printer over USB. It covers text, graphics, barcodes, QR codes, cut modes and heat-shrink tube. It doesn't need Epson's software.

> **Status:** tested on **macOS** with one LW-PX900 (labels T10–T41, Nov 2026). Linux and Windows are untested. Three cartridges are calibrated so far (12 mm tape, 3 mm and 21 mm heat-shrink tube); others are refused until measured. Reports from other setups are welcome.
>
> **Use at your own risk.** This drives real hardware through a protocol worked out from USB traffic, not from vendor documentation. It may waste tape or leave the printer needing a power cycle. There's no warranty; see [LICENSE](LICENSE).

> Not affiliated with or endorsed by Seiko Epson. "Epson" and "LabelWorks" are trademarks of Seiko Epson Corporation. This project contains no Epson code, firmware or documentation. The protocol was worked out from USB traffic for interoperability.

## The printer

The **LW-PX900** is Epson's top industrial label printer in the LabelWorks PX range. It's aimed at electricians, network installers and facilities teams. It has a keyboard and display for standalone use, and a USB port for printing from a computer.

| | |
| --- | --- |
| Print method | Thermal transfer: the cartridge holds the tape and an ink ribbon, so there's no separate ink |
| Resolution | 360 dpi (14.17 dots per mm), up to 35 mm/s |
| Tape widths | 4, 6, 9, 12, 18, 24 and 36 mm; heat-shrink tube up to 21 mm; labels up to 16 m long |
| Cutter | Automatic full cut, plus **half cut**: the label layer is cut but the backing isn't, so it peels easily |
| Connection | USB only (no Wi-Fi or Bluetooth). USB ID `04b8:0705` |
| Power | AC adapter, Li-ion pack, or 6 × AA. It switches itself off after inactivity and then drops off USB |
| Other | 100 saved labels in printer memory, magnetic mounting, front-loading cartridges |

### What it can do, and what this driver does about it

The printer's own menus offer many label types. Almost all of them are just **drawing**: the printer receives a bitmap either way. That means a host program can do all of them, and do more.

| Printer feature | In this driver |
| --- | --- |
| Text in any size, several lines, alignment | `print` (`--height`, `--align`, one argument per line); any TrueType font from Python |
| Fixed label length, copies, mirror | `--length`, `--copies`, `--mirror` |
| Barcodes (EAN-8/13, UPC-A/E, Code 128, Code 39, ITF, Codabar) and QR codes | `barcode`, `qr`; all except UPC-E |
| Symbols, frames, tables, backgrounds | Any 1-bit image via `image_to_columns()`; see `examples/` |
| Auto cut, half cut, cut once per job, no cut | `--cut`, `--no-half-cut` (handled by the printer) |
| Print density | `--density` (handled by the printer) |
| Feed / feed and cut | `feed` (handled by the printer) |
| Cable templates (wrap, flag, patch panel, Block-66, punch block, faceplate), serial numbers, enlarge print | Not built in yet. They're layouts, so they can be built from text and images |
| Die-cut labels (pre-cut circles, ovals, rounded rectangles) | Not yet; needs a die-cut cartridge to calibrate |
| Saved labels and custom symbols stored in the printer | Not implemented |

### Cartridges

The cartridge is the only consumable: a roll of pre-coloured tape plus its own ribbon. Epson sells over 250 PX cartridges. The main types (widths from Epson's US store, 2026-11-29):

| Type | Use | Widths |
| --- | --- | --- |
| Standard polyester | General and industrial labels, many colour combinations | 4–36 mm |
| Strong adhesive | Textured, painted or hard-to-stick surfaces | 9–36 mm |
| Vinyl | Outdoor, UV and weather resistant | 12–36 mm |
| Self-lamination overwrap | Printed band with a clear tail that wraps a cable | 24, 36 mm |
| Heat-shrink tube | Wire marking; shrink it with a heat gun after printing | 3, 5, 6, 10, 11, 14, 21 mm tube |
| Fluorescent | Safety and warning labels | 12, 18 mm |
| Clear | Black or white print on transparent tape | 6–36 mm |
| Magnetic | No adhesive; sticks to metal | 12–36 mm |
| Nylon cloth | Extreme abrasion and chemical resistance | 12–24 mm |
| Removable adhesive | Temporary labels | 12 mm |
| Designer / craft | Pastel, pearl, ribbon and craft-paper tapes | 9–36 mm |

SKUs encode the width: `212BWPX` is 12 mm, black on white. `221STBWPX` is 21 mm heat-shrink tube. Not for the PX900: 50 mm tape and LW-Z bulk rolls.

**What the printer reports:** it reads each cartridge's width and kind (byte 3 and byte 4 of the status), but not its colour. The driver prints only on cartridges it has a measured printable area for. Currently that's 12 mm tape, 3 mm tube and 21 mm tube. Adding another takes one ruler print (`docs/CALIBRATION.md`).

**Tips from use:**
- Cut heat-shrink tube with scissors (`--cut none` feeds extra tube for this).
- Turn the ribbon spool taut with a pencil before inserting a cartridge.
- Judge print quality on genuine Epson cartridges: a third-party cartridge tested here wrinkled its ribbon.

## Install

```bash
pip install -e .            # Python ≥ 3.9; pulls pyusb, Pillow, python-barcode, segno
```

libusb must be installed (`brew install libusb` on macOS, `apt install libusb-1.0-0` on Linux).

- **Linux** (tested on Ubuntu 26.04): non-root users need permission for the device. Add a udev rule, then replug the printer (or run `sudo udevadm trigger`). The kernel's `usblp` printer driver also claims the PX900; the driver detaches it automatically when it opens the printer, so nothing else is needed.
  ```bash
  echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="04b8", ATTR{idProduct}=="0705", MODE="0660", GROUP="plugdev"' \
    | sudo tee /etc/udev/rules.d/99-lw-px900.rules && sudo udevadm control --reload-rules
  ```
- **Windows (untested):** libusb needs the WinUSB driver bound to the printer, for example with [Zadig](https://zadig.akeo.ie/). That replaces Epson's driver for that device.
- **macOS:** quit Epson's Label Editor app first; it can hold the USB interface. Text uses a bold sans font. The driver finds Arial Bold or DejaVu Sans Bold, or you can set `LWPX900_FONT=/path/to/font.ttf`.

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
| `captures/mac-label-editor-hello.pcapng` | The reference capture: Epson's Mac Label Editor printing "Hello" on 12 mm tape. Open it in Packetry or Wireshark; `tests/test_capture.py` rebuilds the job fixture from it. The printer's USB serial number has been replaced with zeros (packet CRC recomputed) |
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

## License

MIT; see [LICENSE](LICENSE). The licence covers this project's own code and docs only.

## Credits

Frame names and the tape-width mapping come from [tyalie/RE-epson-label-printer](https://github.com/tyalie/RE-epson-label-printer). Related LabelWorks projects: [aki263/lw-px900](https://github.com/aki263/lw-px900), [eoleedi/ha-epson-labelworks](https://github.com/eoleedi/ha-epson-labelworks) and [igrbtn/LW700Print](https://github.com/igrbtn/LW700Print).
