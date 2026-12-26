# engines/diagram/: the « schéma animé » edit (#510 to #517)

One diagram filmed by a camera. For now only the drawing toolbox (#511): pure functions, no layout rule, no tie to a video.

**Imports**: `core/`, and `motion2d/curves.py` (pure maths). Never `montage`, `workflow` nor `app`. NumPy and OpenCV only, in the submodules: `__init__.py` stays free of them. No video file is read or written here.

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
