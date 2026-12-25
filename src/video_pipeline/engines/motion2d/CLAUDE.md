# engines/motion2d/: animating a drawing without a paid clip

**Imports**: `connectors/`, `core/` (no other engine); never `montage` nor `publishing`. Runs in the worker only.

## Dependencies
NumPy (`>=2.2`) and `opencv-python-headless>=5.0` (never `opencv-python`), imported lazily, here and in `engines/images/layers/`; small image work such as thumbnails uses them too. **OpenCV never reads nor writes a video**: FFmpeg only, frames on stdin. No PyTorch nor ONNX Runtime; the only models are the two parallax ones (`parallax.py`, `cv2.dnn`).

## Rules of the render
- `ENGINE_VERSION` (`__init__.py`) enters the segment key: **bump it for any change that alters an image**. Cache key = drawing hashes, marks, recipe, frames, size, flash, camera, version, encoding; never a render hash.
- Renders are byte-identical on one machine (fixed seeds). One scene at a time (8 GB of RAM); measure memory and time on the Mac.
- A chosen clip wins over 2D. Without a choice of effects or size, keys and pixels must not move.
- `scene2d_effects.EFFECTS` is the only registry of effects, played in a fixed order.
- **Find, never invent**: beam, sky, smoke, water, flames are animated only when found in the drawing; in doubt, no effect (better miss one flame than animate a collar). « Fumée » moves the drawn smoke, adds none. A motion must be seen in a 3 s scene (#398).
- Zones `person_1`…`person_4` are placed by hand; the picture is kept pixel for pixel inside; without a zone, water, foliage, birds, smoke and ripple are off. The zones guard against **deformations**: the light of a flame (`flame_glow.py`, #474), which deforms nothing, falls in them too.
- Parallax (#422): each character is one rigid block with one depth; the decor one depth per row of the **drawing**. Silhouette, depth and fill computed once per drawing in the worker (`visuals/layers/depth/`); a missing model = flat camera and a French note.
- What a render has to say goes to `SegmentEntry.notes`; effect availability to `visuals/layers/effects.json`. The server only reads them.
- Choosing a plan or a mode is free and starts nothing; only « Lancer l'animation 2D » draws (#272). « Draw all » is resolved by the server, never a list from the front.
- Tests never use the real models; `scripts/demo_motion2d.py` films each plan.

**Run files**: `segments/`, `visuals/layers/choices.json`, `visuals/layers/effects.json`, `visuals/layers/depth/`.
