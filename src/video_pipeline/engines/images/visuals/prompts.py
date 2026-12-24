"""Image prompts built from the script: one per cast member, one per scene.

Claude only writes what changes from one shot to the next (the action, the
framing, the light). Everything that must stay identical in every shot (the
drawing style, the palette, the era, the characters' looks) is added here, so
that no shot drifts towards another style.
"""

from __future__ import annotations

from ....core.script_models import Character, Scene, Script

PALETTES = {
    "warm": "Warm dusty palette of peach, ochre and burnt orange.",
    "cold": "Cold palette of deep blues and greys with one single warm light source.",
}

CAMERA_FRAMING = {
    "static": "",
    "slow_push_in": "Framed for a slow push-in towards the subject.",
    "slow_pull_out": "Framed with room around the subject for a slow pull-out.",
    "slow_pan": "Wide composition with room for a slow sideways pan.",
    "crash_zoom": "Strong central subject, framed for a sudden crash-zoom.",
}

NO_TEXT = "No text, no letters, no captions, no signs, no logos, no watermark."


def _palette(script: Script) -> str:
    return PALETTES.get(script.palette, PALETTES["warm"])


def _real_people(characters: list[Character]) -> str:
    """Real historical figures are drawn as caricatures, never as realistic portraits."""
    names = [c.name for c in characters if c.real_person]
    if not names:
        return ""
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return (
        f"{who} {'is' if len(names) == 1 else 'are'} drawn as stylised cartoon caricatures of the historical "
        "figures, recognisable by costume, hairstyle and attributes, not realistic portraits and not photographs."
    )


def character_prompt(style: str, script: Script, character: Character) -> str:
    """Prompt of the reference image of one character (a character sheet)."""
    parts = [
        style,
        _palette(script),
        f"Era and place: {script.setting}.",
        "Character reference: one single character, full body, standing, three-quarter view, "
        "plain light background, even light so every detail is visible.",
        f"{character.look.rstrip('.')}.",
        _real_people([character]),
        "Vertical 9:16 frame.",
        NO_TEXT,
    ]
    return " ".join(p for p in parts if p)


def _references(cast: list[Character]) -> str:
    return " ".join(
        f"Reference image {n} shows {c.name}: draw them with exactly the same face, hairstyle, clothes and "
        f"signature detail."
        for n, c in enumerate(cast, 1)
    )


def keyframe_prompt(style: str, script: Script, scene: Scene) -> str:
    """Prompt of the key frame of one scene: with the text written by the user, else the generated one.

    The text written for a scene replaces only what is specific to it (frame, light, camera). The common part
    (style, palette, era and place) is always sent (#293), then the references, the style and real-people rules.
    A common part the text already holds word for word (it was written from the whole generated prompt) is not
    sent twice. A scene without a text of its own keeps the same prompt, byte for byte: nothing is drawn again.
    """
    text = (scene.image_prompt or "").strip()
    if not text:
        return generated_keyframe_prompt(style, script, scene)
    cast = scene_cast(script, scene)
    common = [part for part in _common(style, script) if part and part not in text]
    parts = [
        *common,
        text,
        _references(cast),
        "Keep the drawing style, line work and palette of the reference images." if cast else "",
        _real_people(cast),
        "" if "Vertical 9:16" in text else "Vertical 9:16 cinematic frame.",
        "" if NO_TEXT in text else NO_TEXT,
    ]
    return " ".join(p for p in parts if p)


def _common(style: str, script: Script) -> list[str]:
    """What every image of the video shares."""
    return [style, _palette(script), f"Era and place: {script.setting}."]


def common_prompt(style: str, script: Script) -> str:
    """The common part of every key frame prompt, as the app shows it (#293)."""
    return " ".join(part for part in _common(style, script) if part)


def generated_keyframe_prompt(style: str, script: Script, scene: Scene) -> str:
    """The key frame prompt built from the shot, without the text written by the user."""
    cast = scene_cast(script, scene)
    references = _references(cast)
    parts = [
        style,
        _palette(script),
        f"Era and place: {script.setting}.",
        f"Film frame: {scene.shot.frame.rstrip('.')}.",
        f"Light: {scene.shot.light.rstrip('.')}." if scene.shot.light.strip() else "",
        CAMERA_FRAMING.get(scene.shot.camera, ""),
        references,
        "Keep the drawing style, line work and palette of the reference images." if cast else "",
        _real_people(cast),
        "Vertical 9:16 cinematic frame.",
        NO_TEXT,
    ]
    return " ".join(p for p in parts if p)


def scene_cast(script: Script, scene: Scene) -> list[Character]:
    """Cast members visible in ``scene``, in the order of ``cast`` (unknown ids are ignored)."""
    wanted = set(scene.shot.characters)
    return [c for c in script.cast if c.id in wanted]


CAMERA_MOTION = {
    "static": "Static camera.",
    "slow_push_in": "Very slow camera push-in.",
    "slow_pull_out": "Very slow camera pull-out.",
    "slow_pan": "Very slow sideways camera pan.",
    "crash_zoom": "One quick crash-zoom onto the subject, then hold.",
}


def motion_prompt(script: Script, scene: Scene, style: str = "scene") -> str:
    """Prompt of the animated clip of one scene: the text written by the user, else the generated one.

    The silence rule of the generated prompt is kept after a replacement: nobody speaks in a clip.
    """
    text = (scene.motion_prompt or "").strip()
    if not text:
        return generated_motion_prompt(script, scene, style)
    return f"{text} No speech, no lip-sync, no on-screen text, no logos, no watermark."


def generated_motion_prompt(script: Script, scene: Scene, style: str = "scene") -> str:
    """Prompt of the animated clip built from the scene, without the text written by the user.

    ``style`` is ``clips.motion_style``. ``scene`` animates what ``shot.motion`` describes, from the first
    frame. ``legacy``, or a scene without a motion (a script of the previous format), keeps the prompt that
    only asks for small movements: the clips of those scripts are not made again.
    """
    if style == "legacy" or not scene.shot.motion.strip():
        return _legacy_motion_prompt(scene)
    return _scene_motion_prompt(scene)


def _scene_motion_prompt(scene: Scene) -> str:
    """The whole scene: its action, played in one take, then a held pose."""
    parts = [
        "2D cel-animated shot in the exact style of the first frame: bold ink outlines, crosshatch shading, "
        "flat painted background, same character design and palette.",
        f"Starting from the first frame: {scene.shot.motion.rstrip('.')}.",
        "Play the whole action in one continuous take, then end on a held pose.",
        CAMERA_MOTION.get(scene.shot.camera, CAMERA_MOTION["static"]),
        f"Light: {scene.shot.light.rstrip('.')}." if scene.shot.light.strip() else "",
        "The characters keep the same faces and clothes for the whole shot, and no one enters or leaves the frame.",
        "No speech, no lip-sync, no on-screen text, no logos, no watermark.",
    ]
    return " ".join(p for p in parts if p)


def _legacy_motion_prompt(scene: Scene) -> str:
    """Prompt of the previous format: the shot as a still, with small movements only."""
    parts = [
        "2D cel-animated shot in the exact style of the first frame: bold ink outlines, crosshatch shading, "
        "flat painted background, same character design and palette.",
        f"{scene.shot.frame.rstrip('.')}.",
        "Limited animation: held pose with subtle movement (breath, blink, hand, hair, cloth, smoke, snow).",
        CAMERA_MOTION.get(scene.shot.camera, CAMERA_MOTION["static"]),
        f"Light: {scene.shot.light.rstrip('.')}." if scene.shot.light.strip() else "",
        "Cinematic framing. Characters keep the same faces and clothes for the whole shot.",
        "No speech, no lip-sync, no on-screen text, no logos, no watermark.",
    ]
    return " ".join(p for p in parts if p)
