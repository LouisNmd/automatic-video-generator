"""Utility functions for the video pipeline."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from pathlib import Path

from loguru import logger


def setup_logging(level: str = "INFO") -> None:
    """Configure loguru logger."""
    logger.remove()
    logger.add(
        lambda msg: print(msg, end=""),
        level=level,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan> - <level>{message}</level>",
    )
    logger.add("logs/pipeline.log", rotation="10 MB", level="DEBUG")


def slugify(text: str) -> str:
    """Convert text to a filesystem-safe slug."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^\w\s-]", "", text.lower())
    return re.sub(r"[-\s]+", "-", text).strip("-")[:50]


def create_run_directory(base_dir: Path, topic: str) -> Path:
    """Create a unique run directory."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    slug = slugify(topic)
    run_dir = base_dir / f"{timestamp}_{slug}"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "visuals").mkdir(exist_ok=True)
    logger.info(f"Created run directory: {run_dir}")
    return run_dir
