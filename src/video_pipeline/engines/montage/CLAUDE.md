# engines/montage/: captions, camera, assembly

**Imports**: `connectors/`, `core/`, `engines/sound`, `engines/clips`, `engines/motion2d`, `engines/diagram` (late).

## Invariants
- **Nothing shifts an image against the voice** (#82): no xfade or overlap; duration and every cut are the same with and without effects (tested to the frame).
- **Never more than 3 flashes in any second** (WCAG 2.3.1, `effects.limit_flashes`). Flash is per scene, off by default.
- **The zoom of a scene is monotone, bounded** (#89, `assembler.max_zoom_step`) from frame 1; only the cut jumps. Change formulas in `core/camera.py` only: tests compare the FFmpeg expressions to the Python curve.
- Montage choices live in `assembly.json` and are part of the `assemble` fingerprint; an option not used must not enter it.
- `RunState.edit_fingerprint` tells « Réassembler »; the front never guesses.

- `assembler.from_segments: false` is refused with transitions or a 2D scene. A transition is built from two segments, which stay untouched.
- No fade-in on the opening: a flash on scene 1 is ignored with a warning.

- `assembler.montage: diagram` (#513): `diagram_segments.py` draws `segments/diagram_NN.mp4` instead; no camera per scene, slide, flash nor punch-in. Voice, captions, music and sounds are unchanged. `classic` never enters a key.
- Moving pictures (#514): `diagram_sources.py` renders 2D scenes and clips still (no camera, punch-in, flash nor slide; depth untouched, it lights the flames) in `segments/sources`, apart from the classic segments. It gets `render_scene` as an argument (no import cycle). A neighbour only needs the kept first or last image; an animation that fails leaves the drawing, with a note.

## Captions
`captions.py`: scene 1's whole sentence from the first frame (≤ 3 lines); key word in its own font (at most `project.max_key_words`); `group_lines` is the only place cutting lines; `caption_widths.py` sizes the fonts; `core/numbers_fr.py` writes digits in captions only. Reading speed warns, never blocks (`scripts/measure_reading.py` before changing the threshold).

## Previews (#288, #378)
`preview_state.py` hashes the facts of **that scene** (never a whole common file, never NumPy/OpenCV). Whatever changes a segment key or what a preview plays enters its fingerprint. A preview is shown only while up to date.

Before keeping several full-size planes in one FFmpeg graph, measure it on the Mac.

**Run files**: `captions.ass`, `assembly.json`, `segments/`, `final.mp4`.
