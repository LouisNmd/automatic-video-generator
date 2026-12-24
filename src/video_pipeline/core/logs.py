"""Where the logs go."""

from __future__ import annotations

import sys

from loguru import logger

from .config import data_path


def setup_logging(level: str = "INFO") -> None:
    """Configure loguru: console at ``level``, file log at DEBUG."""
    logger.remove()
    logger.add(
        sys.stderr,
        level=level.upper(),
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan> - <level>{message}</level>"
        ),
    )
    logger.add(data_path("logs") / "pipeline.log", rotation="10 MB", level="DEBUG")
