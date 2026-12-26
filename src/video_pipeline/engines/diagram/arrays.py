"""The shapes of the arrays used by the drawing toolbox. Colours are BGR."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt

#: A uint8 image: BGR, premultiplied BGRA or a single-channel mask.
Image = npt.NDArray[np.uint8]
#: A 2×3 affine matrix (world → screen).
Matrix = npt.NDArray[np.float64]
#: An ``(n, 2)`` list of points.
Points = npt.NDArray[np.floating[Any]]
Colour = tuple[int, int, int]
