"""The Mac app: a local FastAPI server, a React front and a pywebview window.

The app is a validation cockpit on top of the unchanged engine. It never reads
``.env`` nor ``config/settings.yaml``: API keys live in the macOS keychain
(:mod:`.keys`), settings in ``~/Library/Application Support/Video Generator/
settings.json`` (:mod:`.store`), and engine tasks run in a ``video-gen
worker`` subprocess that receives the keys through its environment.
"""
