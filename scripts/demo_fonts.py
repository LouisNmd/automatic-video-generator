"""Five candidate fonts for the captions, on the same picture and the same words (#322). No network, no API.

Usage: ``python scripts/demo_fonts.py OUTPUT_DIR``: one PNG per font and ``comparaison.png``. Nothing the app
uses changes: the candidates stay in ``scripts/fonts/`` until one is chosen.
"""

from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from video_pipeline.core.config import Settings  # noqa: E402
from video_pipeline.core.tools import ffmpeg  # noqa: E402
from video_pipeline.engines.montage import captions  # noqa: E402

CANDIDATES = ROOT / "scripts" / "fonts"
#: The current font first, as the reference.
REFERENCE = ROOT / "assets" / "fonts" / "Montserrat-ExtraBold.ttf"
FILES = ["LilitaOne-Regular", "TitanOne-Regular", "Bangers-Regular", "PaytoneOne-Regular", "Anton-Regular"]
#: Every French character the captions may draw.
FRENCH = "ABCDEFGHIJKLMNOPQRSTUVWXYZÀÂÇÉÈÊËÎÏÔÙÛÜŒÆ0123456789«»’'…?!-€"


def _tables(data: bytes) -> dict[str, int]:
    count = struct.unpack(">H", data[4:6])[0]
    return {
        data[12 + 16 * i : 16 + 16 * i].decode("latin-1"): struct.unpack(">I", data[20 + 16 * i : 24 + 16 * i])[0]
        for i in range(count)
    }


def family(path: Path) -> str:
    """The family name libass looks a font up by (``name`` table, id 1, Windows entry)."""
    data = path.read_bytes()
    base = _tables(data)["name"]
    count, strings = struct.unpack(">HH", data[base + 2 : base + 6])
    for i in range(count):
        platform, _, _, name_id, length, offset = struct.unpack(">6H", data[base + 6 + 12 * i : base + 18 + 12 * i])
        if platform == 3 and name_id == 1:
            return data[base + strings + offset : base + strings + offset + length].decode("utf-16-be")
    raise ValueError(f"Nom de famille introuvable dans {path.name}")


def missing(path: Path, text: str = FRENCH) -> str:
    """The characters of ``text`` the font has no glyph for (``cmap`` format 4)."""
    data = path.read_bytes()
    base = _tables(data)["cmap"]
    for i in range(struct.unpack(">H", data[base + 2 : base + 4])[0]):
        platform, encoding, offset = struct.unpack(">HHI", data[base + 4 + 8 * i : base + 12 + 8 * i])
        sub = base + offset
        if (platform, encoding) == (3, 1) and struct.unpack(">H", data[sub : sub + 2])[0] == 4:
            break
    else:
        raise ValueError(f"Table de caractères non lue dans {path.name}")
    n = struct.unpack(">H", data[sub + 6 : sub + 8])[0] // 2
    ends = struct.unpack(f">{n}H", data[sub + 14 : sub + 14 + 2 * n])
    starts = struct.unpack(f">{n}H", data[sub + 16 + 2 * n : sub + 16 + 4 * n])
    spans = list(zip(starts, ends, strict=True))
    return "".join(c for c in text if not any(a <= ord(c) <= b for a, b in spans))


def _sheet(name: str, single_weight: bool) -> str:
    config = Settings().captions
    config.font = name
    size = (1080, 1920)

    def line(y: int, text: str) -> str:
        return f"Dialogue: 0,0:00:00.00,0:00:05.00,Default,,0,0,0,,{{\\an5\\pos(540,{y})}}{text}\n"

    word, high = captions._word, captions._highlight
    text = captions._header(config, size) + "".join(
        [
            line(200, f"{{\\fs60}}{captions._clean(name)}"),
            line(560, r"EN 1518, UNE VILLE\NENTIÈRE SE MET\NÀ " + high("danser", config)),
            line(1000, high("l'été", config) + " " + word("meurtrier", config, current=False, key=True)),
            line(1400, r"{\fs64}é è ê à ç œ É À\N« » ’ … 1945 ? !".upper()),
        ]
    )
    # A font with one weight has no real bold: ``Bold = -1`` would smear it.
    return text.replace(",-1,0,0,0,", ",0,0,0,0,") if single_weight else text


def main(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    pictures = []
    for path in [REFERENCE, *(CANDIDATES / f"{stem}.ttf" for stem in FILES)]:
        lost = missing(path)
        if lost:
            raise SystemExit(f"{path.name} : caractères absents : {lost}")
        ass = output / f"{path.stem}.ass"
        ass.write_text(_sheet(family(path), path != REFERENCE), encoding="utf-8")
        picture = output / f"{path.stem}.png"
        subprocess.run(
            [
                ffmpeg(),
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=0x3a4a6b:s=1080x1920",
                "-vf",
                f"ass={ass}:fontsdir={path.parent}",
                "-frames:v",
                "1",
                str(picture),
            ],
            check=True,
        )
        ass.unlink()
        pictures.append(picture)
    inputs = [part for p in pictures for part in ("-i", str(p))]
    scaled = "".join(f"[{i}]scale=360:640[s{i}];" for i in range(len(pictures)))
    layout = "|".join(f"{360 * (i % 3)}_{640 * (i // 3)}" for i in range(len(pictures)))
    graph = scaled + "".join(f"[s{i}]" for i in range(len(pictures))) + f"xstack=inputs={len(pictures)}:layout={layout}"
    subprocess.run(
        [
            ffmpeg(),
            "-v",
            "error",
            "-y",
            *inputs,
            "-filter_complex",
            graph,
            "-frames:v",
            "1",
            str(output / "comparaison.png"),
        ],
        check=True,
    )
    print(f"Planches écrites dans {output}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "demo-polices"))
