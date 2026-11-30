"""lwpx900 - Python driver for the Epson LabelWorks LW-PX900 label printer over USB.

Modules:
  px900  the driver: status, tape geometry, job encoding, USB session, text
  codes  barcodes and QR codes as images
  cli    the `lwpx900` command-line tool

Quick start::

    from lwpx900 import print_text, JobOptions
    job, result = print_text(["Rack 4", "Port 12"], JobOptions(cut="each"))
    print(result.ok)

The most-used names are re-exported here so `from lwpx900 import ...` works.
"""
from .px900 import (  # noqa: F401
    Geometry, JobOptions, PrintResult, PX900Error, Status,
    image_to_columns, open_device, print_pages, print_text, read_status,
)

__version__ = "0.2.1"
