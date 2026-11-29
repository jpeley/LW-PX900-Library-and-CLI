"""Lets the package run as a program: `python -m lwpx900 ...` behaves like `lwpx900 ...`."""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
