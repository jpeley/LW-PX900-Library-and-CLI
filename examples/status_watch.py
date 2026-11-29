"""Watch the printer's status and log every change - a tool for decoding status bits.

Run it, then do things to the printer (open and close the cover, remove or
swap the cartridge) and see which status bytes change. This is how the cover,
no-tape and tape-kind bytes in docs/PROTOCOL.md were found.

Output goes to the terminal and is appended to status_watch.log.

Usage (run from the repository root):
  python examples/status_watch.py [SECONDS]      # default: watch for 900 s
"""
import sys
import time

from lwpx900 import px900

LOG = "status_watch.log"
end = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 900)
last, dev = None, None      # last status seen (or "gone" when the printer vanished)

with open(LOG, "a") as f:
    def out(s):
        """Print a timestamped line and append it to the log."""
        line = f"{time.strftime('%H:%M:%S')} {s}"
        print(line, flush=True)
        f.write(line + "\n")
        f.flush()

    out("=== watch start ===")
    while time.time() < end:
        try:
            dev = dev or px900.open_device()
            raw = px900._status(dev)
        except Exception as e:  # noqa: BLE001  (asleep / unplugged / USB error)
            if last != "gone":
                out(f"no status: {e}")
                last = "gone"
            dev = None
            time.sleep(1)
            continue
        # Compare only bytes 0-36: bytes 37-38 are a counter that always changes.
        if not isinstance(last, bytes) or last[:37] != raw[:37]:
            st = px900.Status(raw)
            if isinstance(last, bytes):
                d = [(i, a, b) for i, a, b in px900.diff_status(last, raw) if i < 37]
                out(f"{st.activity_name} tape={st.tape_width} changes={[(i, f'{a:02x}->{b:02x}') for i, a, b in d]}")
            else:
                out(f"{st.activity_name} tape={st.tape_width} full={raw[:40].hex(' ')}")
            last = raw
        time.sleep(0.3)
    out("=== watch end ===")
