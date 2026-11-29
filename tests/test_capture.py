"""The bundled USB capture reassembles to exactly the job fixture the driver is tested against.

This ties the whole chain together: the raw capture of Epson's app
(captures/mac-label-editor-hello.pcapng) -> tools/extract_bulk.py ->
tests/fixtures/app_job_correct_5980.bin -> tests/test_px900.py, which checks the
driver against that fixture byte for byte.
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAPTURE = ROOT / "captures" / "mac-label-editor-hello.pcapng"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "app_job_correct_5980.bin"

# tools/ is not a package, so load extract_bulk.py directly from its path.
spec = importlib.util.spec_from_file_location("extract_bulk", ROOT / "tools" / "extract_bulk.py")
eb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eb)


def test_capture_reassembles_to_fixture():
    tx = eb.transactions(eb.read_packets(str(CAPTURE)))
    # Keep host-to-printer data on bulk endpoint 1 that the printer accepted (ACK).
    pipe = [x for x in tx if x["hs"] == "ACK" and x["pid"] and x["kind"] == "OUT" and x["ep"] == 1]
    toggles = [x["pid"] for x in pipe]
    assert all(a != b for a, b in zip(toggles, toggles[1:])), "DATA0/DATA1 must alternate"
    assert b"".join(x["data"] for x in pipe) == FIXTURE.read_bytes()
