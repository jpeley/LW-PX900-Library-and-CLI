# LW-PX900 USB protocol

What this driver sends, why, and how each part was confirmed. All byte values are hex.

Sources:
- A USB capture of Epson's Mac Label Editor printing one label, taken with a Cynthion analyzer. It was reassembled one USB transaction at a time; see `tools/extract_bulk.py`.
- Community notes on Epson's LabelWorks SDK in [tyalie/RE-epson-label-printer](https://github.com/tyalie/RE-epson-label-printer), which name the frames.
- Test prints on a real LW-PX900 (labels T10–T41).

## Device

| Item | Value |
| --- | --- |
| USB ID | `04b8:0705` (shared by the whole LabelWorks family) |
| Endpoints | bulk OUT `0x01` for job data; control endpoint 0 for status and session |
| Resolution | 360 dpi across and along the tape (14.17 dots/mm) |
| Power | Sleeps after inactivity and drops off USB; press power to wake |

## Session

```
getStatus        ctrl IN  bmRequestType C1, bRequest 1, length 78
ENGAGE           ctrl IN  C1, 2, length 3      -> 02 00 00 (ready)
SOFT_RESET       ctrl OUT 21, 2, no data
GET_PORT_STATUS  ctrl IN  A1, 1, length 1      -> 18
getStatus
  ... bulk job ...
poll getStatus every ~100 ms until activity returns to idle
DISENGAGE        ctrl IN  C1, 3, length 3      -> 03 00 00 (03 01 00 = still busy)
```

Don't disengage while the printer reports activity `02` (printing). One label takes about 5–9 s.

## Job

Every control frame is `1B 7B <len> <cmd> <params…> <sum> 7D`, where `len = len(params) + 3` and `sum = (cmd + Σparams) & FF`.

```
job environment   @   {00 00 'S' 'T'   C <cut ×4>   D <brightness>   G
per page          L <rows u32 LE>   T <margin u16 LE>   H 05   s <speed>
                  raster records…
                  0C                       (form feed: end of page)
end of job        @
```

| Frame | Meaning | Values |
| --- | --- | --- |
| `@` (40) | Print end / feed | none |
| `{` (7B) `00 00 53 54` | Constant ("ST") | none |
| `C` (43) | Cut options | after each label + half cut `02 02 01 01` (app default); after each, full cut `01 01 01 01`; once after the job `02 00 01 01` or `01 00 01 01`; never `00 00 00 00` |
| `D` (44) | **Brightness**: lower is hotter, so ink spreads more | `05` default. The driver's `density` setting sends `5 − density` |
| `G` (47) | Constant | none |
| `L` (4C) | Page length in raster rows | u32 LE |
| `T` (54) | Margin | `42` (app default) |
| `H` (48) | Constant | `05` |
| `s` (73) | Print speed | `00` (app default) |
| `{ 2B 00/01 }` | Feed / feed and cut (separate command) | activity goes `01` feeding → `04` feed end |

A raster record is `1B 2E 00 00 00 01 <dots u16 LE>`, then `dots/8` bitmap bytes, most significant bit first. There's one record per feed row. Dot 0 is at one tape edge, and the tops of letters point toward the high-dot end.

Several pages in one job print as separate labels: copies, batches. With cut mode "once after the job", they come out joined on one strip.

The printer **drops trailing blank rows**. To push extra tape out (for example, to cut shrink tube with scissors), send feed commands after the job. Each feed moves about 9.5 mm.

## Status (78 bytes)

| Byte | Meaning |
| --- | --- |
| 1 | Activity: `00` idle, `01` feeding, `02` printing, `04` feed end, `05` print end |
| 2 | `21` while the top cover is open |
| 3 | Raw tape-width code (see below) |
| 4 | Tape kind: `00` normal, `70` heat-shrink tube |
| 5 | Bit 7 set while the cover is open |
| 17–18 | `0a 0a` with tape, `ff ff` with tube |
| 37–38 | Free-running counter; ignore |

The tape color isn't reported.

**With the cover open, the printer still runs a full print cycle and reports success**, but nothing reaches the tape. The driver refuses to start when the cover is open or no tape is loaded. It also polls during the job and reports failure if the cover opens.

### Tape-width codes

The SDK maps the raw code to a width index before using it. Tables that list the index read raw `03` as 9 mm. The raw codes are:

| Raw | Tape | Verified |
| --- | --- | --- |
| `0B` | 4 mm | no |
| `01` | 6 mm (also 3 mm tube) | tube yes |
| `02` | 9 mm | no |
| `03` | 12 mm | **yes** |
| `04` | 18 mm | no |
| `05` | 24 mm (also 21 mm tube) | tube yes |
| `06` | 36 mm | no |

Tube codes don't follow from the tube's flattened width. Only add pairs you've measured.

## Printer functions vs. host-side features

The printer itself only handles tape handling and print settings: cut modes, half cut, density, speed, margin, feed, and pages per job. Everything in the printer's own label menus is drawing done on the host and sent as raster: fonts, frames, tables, backgrounds, symbols, barcodes, QR codes, serial numbers, mirror, enlarge print, and the cable templates.

The printer also stores up to 100 labels and custom symbols, written over USB with the `M` slot command. This driver doesn't implement that.
