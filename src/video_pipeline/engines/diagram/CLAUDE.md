# engines/diagram/: the « schéma animé » edit (#510 to #517)

One diagram filmed by a camera. Drawing toolbox (#511, pure functions), layout of one block (#512), the film (#513): used with `assembler.montage: diagram`, `classic` is the default.

**Imports**: `core/`, `connectors/claude.py` (the two calls only), and `motion2d/` (`curves.py`, `layer.load_bgr`). Never `montage`, `workflow` nor `app`. NumPy and OpenCV only, in the submodules: `__init__.py` stays free of them. No video file is read or written here (`montage/diagram_segments.py` encodes).

## Rules
- `ENGINE_VERSION` (`__init__.py`): **bump it for any change that alters an image**.
- Colours are BGR. Sprites are BGRA **premultiplied**: `result = frame × (1 − alpha) + sprite`. Draw them through `paste`, which halves them when small (else they flicker).
- Outlines are drawn with `shift=4` (else arrows tremble).
- `cv2.FontFace` accepts a missing file silently and writes with another font: always go through `lettering.font`.
- `framed_again` with the same image gives the same pixels.
- `Backdrop` reads a window of an extended tile: keep it (the whole world took 1.9 GB; `BORDER_WRAP` is twice as slow).
- The camera interpolates the zoom as a logarithm; `motion_blur` gives the energy of the travels, do not simplify it.
- OpenCV's thread setting is global: set it around a render (`camera.single_thread`), never at import.
- Deterministic: no unseeded randomness, no clock.
- The reference is the branch `reference/schema-anime` (never merged): formulas, constants and drawing order come from it.

## Blocks (#512)
- `figures.build_block(BlockInputs) -> Block`: no file is read. One module per figure in `figures/`, registered in `FIGURES`; its `layout` says how the picture shares the block. Adding one: a value of `core.diagram_plan.Figure`, its line of `FIGURES` there, a module here.
- `BlockBuilder` (`block.py`) holds what figures share: frame, obstacles, `pose`, `place`, `trigger`, `stamp_date`, `copy_of`.
- No label goes below `lowest` (the captions). A label covers as little as possible of heads, object and other labels.
- An object is cut out (`cutout.py`) only when safe; in doubt, a round magnifier.
- Parity with the reference is held by `tests/test_diagram_layout.py` (frames, boxes and instants of 48 scenes): keep the formulas and the drawing order.

## The film (#513)
`route.py` (serpentine, background, dives, captions) → `shots.py` (camera, dive) and `links.py` (arrows) → `world.py`; `film.py` reads a run.
- **A frame is a pure function of its instant**: nothing carried from one frame to the next. The per-scene cache depends on it.
- `World.shown_during` must list every block that reaches a pixel of a scene: the segment key hashes their facts. A new thing drawn over blocks enters that key.
- Measured with the three stories (stand-in drawings): 16 scenes, 76 s of video = 230 s of rendering on 2 cloud cores, 0.84 GB. Not measured on the Mac.
- Parity: `tests/test_diagram_film.py` (exact with OpenCV 5.0; other versions draw text a few pixels wider).
- A picture may move (`living.py`, #514): `Block.picture.living`. Over a clip (`moving`) nothing may point at a place of the picture: the magnifier becomes a round copy, the measure a label, and no dive touches the scene. 2D scenes keep everything.
- Claude calls (#515): `sighting.py` (vision, images at 756 × 1344 so no model resizes them; answers in pixels, kept in thousandths) and `planner.py` (text, a second call for the refused scenes only). Never re-read an unchanged drawing or sentence, never replace what is `by: hand`. Prompts: `prompts/diagram_*_system.txt`; no judged story may appear in them. Measure: `scripts/eval_diagram.py` (paying).
- App (#516): `workflow/diagram_choice.py` writes, `workflow/diagram_fields.py` says which fields each figure shows (the front knows no rule: a new field goes there). A box drawn on a replaced drawing is kept in `SceneSighting.previous` until confirmed; boxes read on another drawing are ignored by `film.py`. An entry made by hand before the first reading is `unread`: the drawing is still sent.
