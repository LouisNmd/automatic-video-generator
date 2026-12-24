"""CLI entry point for the video pipeline (``video-gen``, ``python -m video_pipeline.main``)."""

from __future__ import annotations

from .app import cli


def main(argv: list[str] | None = None) -> None:
    from .worker import run_worker

    def open_window(browser: bool, headless: bool, port: int) -> None:
        from .app.launcher import run_app

        run_app(browser=browser, headless=headless, port=port)

    cli.dispatch(argv, open_window, run_worker)


if __name__ == "__main__":
    main()
