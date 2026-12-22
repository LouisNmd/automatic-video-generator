"""The app icon (#367): every size is in the .icns, with a transparent margin."""

from __future__ import annotations

import struct
from pathlib import Path

import cv2
import numpy as np

ICNS = Path(__file__).resolve().parents[1] / "assets/icon/icon.icns"


def test_the_icns_holds_every_size() -> None:
    data = ICNS.read_bytes()
    assert data[:4] == b"icns" and struct.unpack(">I", data[4:8])[0] == len(data)
    sizes, position = {}, 8
    while position < len(data):
        kind, length = data[position : position + 4].decode(), struct.unpack(">I", data[position + 4 : position + 8])[0]
        png = np.frombuffer(data[position + 8 : position + length], np.uint8)
        image = cv2.imdecode(png, cv2.IMREAD_UNCHANGED)
        assert image is not None and image.shape[0] == image.shape[1] and image[0, 0, 3] == 0
        sizes[kind] = image.shape[0]
        position += length
    # 16, 32, 128, 256 and 512 points, each at 1x and 2x
    assert [sizes[k] for k in ("icp4", "ic11", "icp5", "ic12")] == [16, 32, 32, 64]
    assert [sizes[k] for k in ("ic07", "ic13", "ic08", "ic14", "ic09", "ic10")] == [128, 256, 256, 512, 512, 1024]
