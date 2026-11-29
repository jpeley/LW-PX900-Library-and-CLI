#!/usr/bin/env python3
"""Extract USB transfers from a Packetry (Cynthion) packet-level pcapng.

Rewritten 2026-11-29 (Claude) after the old version mis-decoded the LW-PX900
capture. Packetry records individual USB *packets*, not transfers. A transfer is
rebuilt from transactions:

    token (SETUP 0x2D / OUT 0xE1 / IN 0x69, with addr+endpoint)
      -> data packet (DATA0 0xC3 / DATA1 0x4B; one per transaction)
      -> handshake (ACK 0xD2 / NAK 0x5A / STALL 0x1E)

Rules that matter:
  * DATA0 and DATA1 ALTERNATE on every successful packet of a pipe. Both are
    real data; never filter by PID.
  * A NAKed transaction is retried with the SAME data and SAME PID: keep only
    ACKed transactions (for OUT/SETUP the device ACKs; for IN the host ACKs).
  * Direction comes from the token, not the data PID. An IN reply on EP0 (e.g.
    the tail of a 78-byte status read) is NOT a host write.
  * Handshakes are 1-byte EPBs: do not drop short EPBs.
  * A transfer ends at a short packet (< wMaxPacketSize) or a ZLP.

Usage:
  extract_bulk.py capture.pcapng [--ep 1] [--out job.bin] [--mps 64] [--timeline]
Prints: PID census, per-endpoint byte counts, NAK counts, the transfer list for
the chosen OUT endpoint, and (with --timeline) control SETUPs interleaved.
"""
from __future__ import annotations

import argparse
import collections
import struct

PID = {0xE1: "OUT", 0x69: "IN", 0x2D: "SETUP", 0xA5: "SOF", 0xC3: "DATA0", 0x4B: "DATA1",
       0x87: "DATA2", 0x0F: "MDATA", 0xD2: "ACK", 0x5A: "NAK", 0x1E: "STALL", 0x96: "NYET",
       0xB4: "PING"}


def read_packets(path: str):
    data = open(path, "rb").read()
    bom = data[8:12]
    e = "<" if bom == b"\x4d\x3c\x2b\x1a" else ">"
    off, out = 0, []
    while off + 8 <= len(data):
        bt, tl = struct.unpack_from(e + "II", data, off)
        if tl < 12 or off + tl > len(data):
            break
        if bt == 6:
            _, th, tlo, incl = struct.unpack_from(e + "IIII", data, off + 8)
            out.append(((th << 32) | tlo, data[off + 28: off + 28 + incl]))
        off += tl
    return out


def token_ep(tok: bytes) -> tuple[int, int]:
    v = tok[0] | (tok[1] << 8)
    return v & 0x7F, (v >> 7) & 0xF


def transactions(pk):
    pk = [(t, d) for t, d in pk if d and d[0] != 0xA5]
    i, out = 0, []
    while i < len(pk):
        t, d = pk[i]
        if d[0] in (0xE1, 0x69, 0x2D) and len(d) >= 3:
            addr, ep = token_ep(d[1:3])
            kind = PID[d[0]]
            nxt = pk[i + 1][1] if i + 1 < len(pk) else b""
            if nxt and nxt[0] in (0xC3, 0x4B):
                hs = pk[i + 2][1][0] if i + 2 < len(pk) else None
                out.append(dict(t=t, kind=kind, addr=addr, ep=ep, pid=PID[nxt[0]],
                                data=nxt[1:-2], hs=PID.get(hs, hs)))
                i += 3
                continue
            if nxt and nxt[0] in (0x5A, 0x1E):
                out.append(dict(t=t, kind=kind, addr=addr, ep=ep, pid=None, data=b"",
                                hs=PID[nxt[0]]))
                i += 2
                continue
        i += 1
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("capture")
    ap.add_argument("--ep", type=int, default=1, help="OUT endpoint number to extract")
    ap.add_argument("--mps", type=int, default=64, help="wMaxPacketSize of that endpoint")
    ap.add_argument("--out")
    ap.add_argument("--timeline", action="store_true")
    a = ap.parse_args()
    pk = read_packets(a.capture)
    print("PID census:", dict(collections.Counter(PID.get(d[0], hex(d[0])) for _, d in pk if d)))
    tx = transactions(pk)
    acked = [x for x in tx if x["hs"] == "ACK" and x["pid"]]
    c = collections.Counter((x["kind"], x["ep"], x["hs"]) for x in tx)
    for k, v in sorted(c.items(), key=str):
        print(f"  {k[0]:5} ep{k[1]} {k[2]}: {v}")
    pipe = [x for x in acked if x["kind"] == "OUT" and x["ep"] == a.ep]
    toggles = [x["pid"] for x in pipe]
    bad = sum(1 for p, q in zip(toggles, toggles[1:]) if p == q)
    print(f"OUT ep{a.ep}: {len(pipe)} ACKed packets, toggle errors {bad} (should be 0)")
    stream, transfers, cur = b"", [], b""
    for x in pipe:
        stream += x["data"]; cur += x["data"]
        if len(x["data"]) < a.mps:
            transfers.append((x["t"], cur)); cur = b""
    if cur:
        transfers.append((pipe[-1]["t"], cur))
    t0 = pk[0][0] if pk else 0
    events = [(t, f"OUT ep{a.ep} {len(s)}B {s[:12].hex(' ')}") for t, s in transfers]
    if a.timeline:
        for x in acked:
            if x["kind"] == "SETUP":
                s = x["data"]
                events.append((x["t"], f"SETUP bmRequestType={s[0]:02x} bRequest={s[1]} "
                                       f"wValue={s[2] | s[3] << 8} wLength={s[6] | s[7] << 8}"))
    for t, e in sorted(events):
        print(f"{(t - t0) / 1e9:12.6f}s  {e}")
    print(f"total OUT ep{a.ep} bytes: {len(stream)}")
    if a.out:
        open(a.out, "wb").write(stream)
        print("wrote", a.out)


if __name__ == "__main__":
    main()
