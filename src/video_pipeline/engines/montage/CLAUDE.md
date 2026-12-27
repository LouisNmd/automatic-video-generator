# engines/montage/: captions, assembly of the « schéma animé »

**Imports**: `connectors/`, `core/`, `engines/sound`, `engines/clips`, `engines/motion2d`, `engines/diagram` (late).

## Invariants
- **One montage** (#517): the « schéma animé », filmed by one camera without any cut. `diagram_segments.py` draws `segments/diagram_NN.mp4`; voice, captions, music and sounds are laid over them.
- **Nothing shifts an image against the voice** (#82): no overlap; each segment lasts its scene, to the frame.
- **Never more than 3 flashes in any second** (WCAG 2.3.1). The montage makes none; anything that would must keep this limit.
- Moving pictures (#514): `diagram_sources.py` renders 2D scenes and clips in `segments/sources`. It gets `render_scene` as an argument (no import cycle). A neighbour only needs the kept first or last image; an animation that fails leaves the drawing, with a note.
- **One progress per assembly** (#525, `progress.py`): it never goes back and reaches 1 only once `final.mp4` is in place. A new long step of the assembly must feed it (`on_frame`); the weights are in one table, set from the journal of the Mac. It changes no key and no file.
- Montage choices (music, pauses) live in `assembly.json` and are part of the `assemble` fingerprint; an option not used must not enter it.
- Videos made by the removed montage stay as they are: the fields of `AssemblyOptions` and `AssemblerConfig` marked legacy are only read by `workflow/fingerprints.py`. The plan of the diagram enters the fingerprint of a video only once `segments/concat.txt` shows the diagram assembled it (`workflow/legacy_edit.py`).
- `RunState.edit_fingerprint` tells « Réassembler »; the front never guesses.

## Captions
`captions.py`: scene 1's whole sentence from the first frame (≤ 3 lines); key word in its own font (at most `project.max_key_words`); `group_lines` is the only place cutting lines; `caption_widths.py` sizes the fonts; `core/numbers_fr.py` writes digits in captions only. Reading speed warns, never blocks (`scripts/measure_reading.py` before changing the threshold).

## Previews (#288, #378)
`preview_state.py` hashes the facts of **that scene** (never a whole common file, never NumPy/OpenCV). Whatever changes a segment key or what a preview plays enters its fingerprint. A preview is shown only while up to date.

Before keeping several full-size planes in one FFmpeg graph, measure it on the Mac.

**Run files**: `captions.ass`, `assembly.json`, `segments/`, `final.mp4`. Old `trans_NN.mp4` files are left where they are.
