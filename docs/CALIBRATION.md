# Calibration

The driver prints only on tapes it has a measured printable band for. It looks up the band in `px900.GEOMETRY` by raw width code, for normal tape. For other tape kinds it uses `px900.GEOMETRY_KIND`, looked up by width code and kind together.

## Measured so far

| Cartridge | Width code | Kind | Raster dots | Printable band | How measured |
| --- | --- | --- | --- | --- | --- |
| 12 mm tape | `03` | `00` | 144 | 6–137 | 144-dot ruler: all 18 bars printed, about 1 mm blank on each side (T11). Text confirmed (T14). |
| 3 mm heat-shrink tube | `01` | `70` | 144 | 3–66 | Ruler: bars 0–64 printed, 72 didn't (T22). Text confirmed (T23). |
| 21 mm heat-shrink tube | `05` | `70` | 288 | 3–278 | Numbered ruler: 0–280 printed, 288 cut off (T24). Text confirmed (T25). 0→256 measured 18.0 mm, so 360 dpi holds on tube too. |

Other findings:

- **Fixed length:** the printer adds about 4 mm to a fixed-length label, so `--length` subtracts 4 mm (`LENGTH_OVERHEAD_MM`).
- **Hand-cut tail:** with `--cut none`, two feed commands (about 20 mm) run after the job so the label can be cut with scissors.
- **Barcodes:** use bars and spaces at least 4 dots wide, with each black bar printed 1 dot narrower than nominal. Without that, 3-dot white spaces close up from ink spread. Code 128, EAN-13 and Code 39 then decode from photos.
- **QR codes:** 5-dot and 6-dot squares decode from photos.
- **Ink spread vs. density:** at the default density, 1-dot white gaps fill in. At the hottest setting, 2-dot gaps start to fill. These tests used a third-party cartridge whose ribbon wrinkles, so recheck them on Epson tape.

## Adding a tape

1. Load the cartridge and run `lwpx900 status`. Note the width code and the kind byte.
2. Run `lwpx900 ruler T<n> --cut none`. Use `--dots 512` for wide tape. The ruler prints numbered bars every 32 dots.
3. Find the highest and lowest bars that printed fully. Add an entry with a few dots of margin inside that range. For example:
   ```python
   GEOMETRY[0x05] = Geometry(dots=288, lo=3, hi=278)            # normal tape
   GEOMETRY_KIND[(0x05, 0x70)] = Geometry(dots=288, lo=3, hi=278)  # tube etc.
   ```
   For a kind other than `00`, also add a name to `KIND_WIDTH`.
4. Print one text label to confirm, then add a row to the table above.
