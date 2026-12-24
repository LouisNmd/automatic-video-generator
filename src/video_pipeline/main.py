"""CLI entry point for the video pipeline (``video-gen``, ``python -m video_pipeline.main``)."""

from __future__ import annotations

from .app import cli
from .worker import run_worker


def main(argv: list[str] | None = None) -> None:

    def open_window(browser: bool, headless: bool, port: int) -> None:
        # Late: the app loads the server, NumPy and OpenCV.
        from .app.launcher import run_app

        run_app(browser=browser, headless=headless, port=port)

    cli.dispatch(argv, open_window, run_worker)


if __name__ == "__main__":
    main()
