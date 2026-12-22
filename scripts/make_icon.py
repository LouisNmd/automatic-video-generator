"""Build ``assets/icon/icon.icns`` and the browser favicon from ``assets/icon/icon.svg`` (#367).

    python scripts/make_icon.py

Run by hand when the drawing changes (both outputs are versioned): needs ``rsvg-convert``, the build does not.
"""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets/icon/icon.svg"
ICNS = ROOT / "assets/icon/icon.icns"
FAVICON = ROOT / "frontend/public/favicon.png"
#: ICNS entry types holding a PNG, and their size in pixels: 16, 32, 128, 256 and 512 points at 1x and 2x.
ENTRIES = {
    "icp4": 16,
    "ic11": 32,
    "icp5": 32,
    "ic12": 64,
    "ic07": 128,
    "ic13": 256,
    "ic08": 256,
    "ic14": 512,
    "ic09": 512,
    "ic10": 1024,
}


def render(size: int) -> bytes:
    command = ["rsvg-convert", "-w", str(size), "-h", str(size), str(SOURCE)]
    return subprocess.run(command, check=True, capture_output=True).stdout


def main() -> None:
    images = {size: render(size) for size in sorted(set(ENTRIES.values()))}
    body = b"".join(
        kind.encode() + struct.pack(">I", 8 + len(images[size])) + images[size] for kind, size in ENTRIES.items()
    )
    ICNS.write_bytes(b"icns" + struct.pack(">I", 8 + len(body)) + body)
    FAVICON.write_bytes(images[64])


if __name__ == "__main__":
    main()
