#!/usr/bin/env python3
"""Rebuild USB transfers from a packet-level capture (Cynthion + Packetry .pcapng).

Why this tool exists
--------------------
A hardware USB analyzer such as Cynthion records every individual USB *packet*
on the wire, not the higher-level transfers a program sends. To see what an
application actually sent to a device (here: the print job Epson's app sends to
the LW-PX900) you have to put the packets back together. Doing that naively
gives a corrupted job, which is exactly the mistake this tool was written to
avoid. The capture in captures/ reassembles to tests/fixtures/app_job_correct_5980.bin
(see tests/test_capture.py).

How USB moves data (just enough to follow the code)
---------------------------------------------------
Every data exchange is a *transaction* of up to three packets:

    token      SETUP (0x2D), OUT (0xE1) or IN (0x69)   - says who and which endpoint
    data       DATA0 (0xC3) or DATA1 (0x4B)             - the payload
    handshake  ACK (0xD2), NAK (0x5A) or STALL (0x1E)   - did the receiver take it?

Rules that matter for reassembly:
  * DATA0 and DATA1 ALTERNATE on each successful packet of a pipe ("data
    toggle"). Both carry real data - never drop one kind.
  * NAK means "busy, try again": the sender repeats the SAME data with the SAME
    PID. Keep only ACKed transactions or the data appears twice.
  * Direction comes from the TOKEN. Data following an IN token is the device's
    reply (e.g. the tail of a status read), not something the host sent.
  * Handshakes are 1-byte packets. Don't filter out short packets.
  * A transfer ends with a packet shorter than the endpoint's max packet size.

Usage
-----
  extract_bulk.py capture.pcapng [--ep 1] [--out job.bin] [--mps 64] [--timeline]

Prints a count of each packet type, per-endpoint transaction counts, a data-toggle
check (should report 0 errors), the list of transfers on the chosen OUT endpoint
and, with --timeline, the control SETUP requests in time order.
"""
from __future__ import annotations

import argparse
import collections
import struct

# USB packet IDs (first byte of every packet) -> names.
PID = {0xE1: "OUT", 0x69: "IN", 0x2D: "SETUP", 0xA5: "SOF", 0xC3: "DATA0", 0x4B: "DATA1",
       0x87: "DATA2", 0x0F: "MDATA", 0xD2: "ACK", 0x5A: "NAK", 0x1E: "STALL", 0x96: "NYET",
       0xB4: "PING"}


def read_packets(path: str):
    """Read a pcapng file and return [(timestamp, packet_bytes), ...].

    pcapng is a sequence of blocks: 4-byte type, 4-byte total length, body.
    Only Enhanced Packet Blocks (type 6) hold packets; their body is
    interface id (4), timestamp high (4), timestamp low (4), captured length
    (4), original length (4), then the packet itself at offset 28.
    The byte-order magic in the first block tells us the endianness.
    """
    data = open(path, "rb").read()
    bom = data[8:12]
    e = "<" if bom == b"\x4d\x3c\x2b\x1a" else ">"
    off, out = 0, []
    while off + 8 <= len(data):
        bt, tl = struct.unpack_from(e + "II", data, off)      # block type, total length
        if tl < 12 or off + tl > len(data):
            break                                             # truncated / corrupt
        if bt == 6:                                           # Enhanced Packet Block
            _, th, tlo, incl = struct.unpack_from(e + "IIII", data, off + 8)
            out.append(((th << 32) | tlo, data[off + 28: off + 28 + incl]))
        off += tl
    return out


def token_ep(tok: bytes) -> tuple[int, int]:
    """Decode the 2 bytes after a token PID: 7-bit device address, 4-bit endpoint."""
    v = tok[0] | (tok[1] << 8)
    return v & 0x7F, (v >> 7) & 0xF


def transactions(pk):
    """Group packets into transactions.

    Returns a list of dicts with:
      t     timestamp of the token
      kind  "OUT", "IN" or "SETUP"
      addr  device address; ep endpoint number
      pid   "DATA0"/"DATA1", or None if no data packet followed
      data  the payload (data packet minus its PID byte and 2-byte CRC)
      hs    the handshake: "ACK", "NAK", "STALL" (or the raw byte)
    Start-of-frame packets (0xA5) are timing markers and are skipped.
    """
    pk = [(t, d) for t, d in pk if d and d[0] != 0xA5]
    i, out = 0, []
    while i < len(pk):
        t, d = pk[i]
        if d[0] in (0xE1, 0x69, 0x2D) and len(d) >= 3:        # a token
            addr, ep = token_ep(d[1:3])
            kind = PID[d[0]]
            nxt = pk[i + 1][1] if i + 1 < len(pk) else b""
            if nxt and nxt[0] in (0xC3, 0x4B):                # token + data + handshake
                hs = pk[i + 2][1][0] if i + 2 < len(pk) else None
                out.append(dict(t=t, kind=kind, addr=addr, ep=ep, pid=PID[nxt[0]],
                                data=nxt[1:-2], hs=PID.get(hs, hs)))
                i += 3
                continue
            if nxt and nxt[0] in (0x5A, 0x1E):                # token + NAK/STALL, no data
                out.append(dict(t=t, kind=kind, addr=addr, ep=ep, pid=None, data=b"",
                                hs=PID[nxt[0]]))
                i += 2
                continue
        i += 1                                                # anything else: skip
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("capture")
    ap.add_argument("--ep", type=int, default=1, help="OUT endpoint number to extract")
    ap.add_argument("--mps", type=int, default=64, help="wMaxPacketSize of that endpoint")
    ap.add_argument("--out", help="write the reassembled byte stream here")
    ap.add_argument("--timeline", action="store_true", help="also list control SETUP requests")
    a = ap.parse_args()

    pk = read_packets(a.capture)
    print("PID census:", dict(collections.Counter(PID.get(d[0], hex(d[0])) for _, d in pk if d)))
    tx = transactions(pk)

    # Only ACKed transactions that carried data count; NAKed ones are retries.
    acked = [x for x in tx if x["hs"] == "ACK" and x["pid"]]
    c = collections.Counter((x["kind"], x["ep"], x["hs"]) for x in tx)
    for k, v in sorted(c.items(), key=str):
        print(f"  {k[0]:5} ep{k[1]} {k[2]}: {v}")

    # Sanity check: on one pipe, DATA0/DATA1 must strictly alternate. Two in a
    # row means a packet was dropped or duplicated during reassembly.
    pipe = [x for x in acked if x["kind"] == "OUT" and x["ep"] == a.ep]
    toggles = [x["pid"] for x in pipe]
    bad = sum(1 for p, q in zip(toggles, toggles[1:]) if p == q)
    print(f"OUT ep{a.ep}: {len(pipe)} ACKed packets, toggle errors {bad} (should be 0)")

    # Concatenate payloads; a short packet (< max packet size) ends a transfer.
    stream, transfers, cur = b"", [], b""
    for x in pipe:
        stream += x["data"]
        cur += x["data"]
        if len(x["data"]) < a.mps:
            transfers.append((x["t"], cur))
            cur = b""
    if cur:
        transfers.append((pipe[-1]["t"], cur))

    # Print transfers (and optionally SETUP requests) on one time axis.
    t0 = pk[0][0] if pk else 0
    events = [(t, f"OUT ep{a.ep} {len(s)}B {s[:12].hex(' ')}") for t, s in transfers]
    if a.timeline:
        for x in acked:
            if x["kind"] == "SETUP":
                s = x["data"]
                events.append((x["t"], f"SETUP bmRequestType={s[0]:02x} bRequest={s[1]} "
                                       f"wValue={s[2] | s[3] << 8} wLength={s[6] | s[7] << 8}"))
    for t, e in sorted(events):
        print(f"{(t - t0) / 1e9:12.6f}s  {e}")          # timestamps are nanoseconds
    print(f"total OUT ep{a.ep} bytes: {len(stream)}")
    if a.out:
        with open(a.out, "wb") as f:
            f.write(stream)
        print("wrote", a.out)


if __name__ == "__main__":
    main()
