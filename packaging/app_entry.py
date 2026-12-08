"""Entry point of the packaged app (PyInstaller).

No argument: opens the window. Any argument: a ``video-gen`` command, which is
how the app runs its engine tasks (``Video Generator worker …``).
"""

from video_pipeline.app.launcher import frozen_main

frozen_main()
