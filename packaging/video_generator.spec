# PyInstaller specification of "Video Generator.app" (macOS x86_64).
#
# Built by .github/workflows/release.yml on macos-15-intel:
#     pyinstaller packaging/video_generator.spec --noconfirm
# Expects the compiled front in frontend/dist and the static ffmpeg/ffprobe in build/ffmpeg/.
#
# The bundle never contains .env nor config/settings.yaml: the app reads its settings from
# ~/Library/Application Support/Video Generator/settings.json and its keys from the keychain.
# The smoke test (packaging/smoke_test.py) fails if either file is found in the app.
# ruff: noqa
import json
import os
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
# Floor raised to macOS 15 on Louis's decision of 15 December 2026 ("the app may require macOS 15, I am the only
# user", #177): opencv-python-headless 5.1 ships a macOS x86_64 wheel that needs it, and the 2D engine uses it.
# The smoke test checks that no bundled binary needs a newer macOS than this.
MIN_MACOS = "15.0"
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "src/video_pipeline/__init__.py").read_text()).group(1)

# The depth model of the parallax (#422): downloaded and checked by scripts/fetch_depth_model.py, never in git.
if not (ROOT / "assets/models/midas-v21-small.onnx").is_file():
    raise SystemExit("Modèle de profondeur absent : lancez python scripts/fetch_depth_model.py")

datas = [
    (str(ROOT / "assets/models"), "assets/models"),
    (str(ROOT / "prompts"), "prompts"),
    (str(ROOT / "assets/fonts"), "assets/fonts"),
    (str(ROOT / "assets/music"), "assets/music"),  # CC0 music catalogue (#94), empty until tracks are added
    (str(ROOT / "frontend/dist"), "frontend/dist"),
    (str(ROOT / "packaging/THIRD_PARTY.md"), "."),
    (str(ROOT / "src/video_pipeline/app/swap.sh"), "src/video_pipeline/app"),  # self update (#366)
]
# Only for the end-to-end update test (.github/workflows/release.yml sets it for the old version only, never for the published app).
if os.environ.get("VIDEO_GEN_UPDATE_TEST_FEED"):
    feed = Path(SPECPATH).parent / "build" / "update_test.json"
    feed.parent.mkdir(parents=True, exist_ok=True)
    feed.write_text(json.dumps({"url": os.environ["VIDEO_GEN_UPDATE_TEST_FEED"]}))
    datas.append((str(feed), "."))
datas += collect_data_files("certifi")
datas += collect_data_files("edge_tts")
for package in ("automatic-video-generator", "fastapi", "uvicorn", "keyring", "pywebview", "anthropic", "elevenlabs",
                "edge-tts", "pydantic", "numpy", "opencv-python-headless"):
    datas += copy_metadata(package)

binaries = [
    (str(ROOT / "build/ffmpeg/ffmpeg"), "bin"),
    (str(ROOT / "build/ffmpeg/ffprobe"), "bin"),
]

hiddenimports = [
    *collect_submodules("video_pipeline"),
    *collect_submodules("keyring.backends"),
    *collect_submodules("uvicorn"),
    *collect_submodules("webview.platforms.cocoa"),
    "webview.platforms.cocoa",
]

a = Analysis(
    [str(ROOT / "packaging/app_entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "mypy", "ruff"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Video Generator",
    console=False,
    target_arch="x86_64",
    codesign_identity=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Video Generator")
app = BUNDLE(
    coll,
    name="Video Generator.app",
    icon=str(ROOT / "assets/icon/icon.icns"),
    bundle_identifier="io.github.louisnmd.videogenerator",
    version=VERSION,
    info_plist={
        "CFBundleDisplayName": "Video Generator",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": MIN_MACOS,
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.video",
    },
)
