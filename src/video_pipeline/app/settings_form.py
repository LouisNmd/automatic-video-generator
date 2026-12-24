"""The settings page: a form generated from the JSON schema of :class:`Settings`, with French labels.

The schema comes from the Pydantic model, so a setting added to the engine
shows up in the app without touching the front; it is labelled here in
French (without a label, its name is shown). Secrets and folders are never
part of the form: keys live in the keychain, folders are the app's.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from ..clip_models import MAGI_ID, catalog
from ..config import SECRET_FIELDS, Settings, settings_to_json

#: Never shown nor saved through the form.
HIDDEN = (*SECRET_FIELDS, "output_dir", "temp_dir")

SECTIONS: dict[str, tuple[str, str]] = {
    "general": ("Général", "Voix ElevenLabs utilisée et niveau des journaux."),
    "project": ("Projet et rythme", "Règles du format court : durée, nombre de scènes, longueur des phrases."),
    "llm": ("Claude", "Modèles pour les scripts et les suggestions de thèmes."),
    "review": (
        "Relecture du script",
        "Un second lecteur découvre l'histoire comme un spectateur et signale ce qui reste flou.",
    ),
    "proofreading": ("Orthographe", "La relecture proposée par le bouton « Relire l'orthographe »."),
    "hook": (
        "Accroche",
        "Un moteur propose, filtre et classe des accroches (jamais de modification du script à sa place).",
    ),
    "titles": ("Titres", "Titre YouTube et texte de miniature proposés à la demande, à « Publication »."),
    "archive": (
        "Images d'archive",
        "Photos réelles de Wikimedia Commons, choisies à la main à l'étape Scènes, avec leur crédit.",
    ),
    "factcheck": ("Vérification des faits", "Recherche web avant la voix ; une affirmation fausse bloque le run."),
    "voice": ("Voix", "Modèle, débit et expressivité. Changer un réglage de voix refait toute la prise."),
    "music": ("Musique générée", "Eleven Music : modèle et durée proposée sur la page « Voix et sons »."),
    "visuals": ("Images", "Style et taille des images clés (Gemini). Changer le style ou la taille redessine tout."),
    "clips": ("Clips animés", "MAGI-2 : fournisseur, durées, prix à la seconde."),
    "captions": ("Sous-titres", "Police, taille, couleur du mot prononcé, position."),
    "assembler": ("Montage", "Effet Ken Burns, musique de fond, volumes, résolution."),
    "pricing": ("Tarifs", "Grille utilisée pour calculer le coût de chaque appel (page Coûts)."),
}

LABELS: dict[str, tuple[str, str]] = {
    "elevenlabs_voice_id": (
        "Identifiant de la voix ElevenLabs",
        "Choisissez-la dans Voix. Défaut : « Adam », américaine.",
    ),
    "use_elevenlabs": ("Utiliser ElevenLabs", "Sinon, voix de secours gratuite edge-tts."),
    "log_level": ("Niveau des journaux", "DEBUG, INFO, WARNING ou ERROR."),
    "project.name": ("Nom de la chaîne", ""),
    "project.language": ("Langue", "Code ISO (fr)."),
    "project.target_duration_seconds": ("Durée cible (min, max) en secondes", ""),
    "project.scene_count": ("Nombre de scènes (min, max)", ""),
    "project.words_per_second": ("Mots par seconde", "Sert à estimer la durée d'un script avant la voix."),
    "project.max_scene_words": ("Mots maximum par scène", ""),
    "project.max_hook_words": ("Mots maximum de l'accroche", "12 mots font environ 4,5 secondes de voix."),
    "project.pacing": (
        "Rythme des scènes",
        "« regular » : scènes de longueur proche (défaut). « varied » (test) : scènes courtes dans la montée, une plus "
        "longue avant la chute. Un clip dure au moins la durée minimale : une scène plus courte coûte autant.",
    ),
    "project.writing_style": (
        "Style d'écriture",
        "Comment le narrateur doit écrire, pour chaque nouveau script. Ne passe jamais avant l'exactitude ni la durée.",
    ),
    "project.max_key_words": ("Mots clés par vidéo", "Dans un nouveau script. À la main, plus est permis."),
    "project.style_pass": (
        "Passe de style",
        "Claude retravaille le phrasé d'un nouveau script (environ 0,05 à 0,12 $).",
    ),
    "project.aspect_ratio": ("Format", "9:16 pour la vidéo verticale."),
    "llm.model": ("Modèle des scripts", ""),
    "llm.suggest_model": ("Modèle des suggestions", ""),
    "llm.effort": (
        "Effort de réflexion de Claude",
        "low, medium, high, xhigh ou max. Plus haut réfléchit plus longtemps et coûte plus cher. Sans effet sur Haiku.",
    ),
    "llm.max_tokens": ("Longueur maximale d'une réponse (tokens)", ""),
    "llm.script_max_output_tokens": (
        "Longueur maximale de l'écriture du script (tokens)",
        "La réflexion du modèle compte dans cette limite (128000 au plus). Seuls les tokens produits sont facturés : "
        "64000 coûte au pire environ 0,64 $ par essai.",
    ),
    "proofreading.model": ("Modèle d'orthographe", "Un petit modèle suffit (~0,001 $ par relecture)."),
    "archive.enabled": ("Proposer des images d'archive", "Ajoute « Archive » à l'écran des scènes."),
    "archive.max_per_video": ("Images d'archive par vidéo", "Au plus."),
    "archive.licenses": ("Licences acceptées", "Domaine public, CC0, CC BY, CC BY-SA."),
    "archive.query_model": ("Modèle des mots-clés", "Un petit modèle suffit (~0,001 $ par demande)."),
    "review.enabled": ("Relire le script", "Un appel de plus (~0,02 $) après l'écriture."),
    "review.model": ("Modèle de relecture", "Un modèle plus faible que celui du script rate les problèmes de clarté."),
    "titles.model": ("Modèle des titres", "Juger une tournure française demande plus que le petit modèle."),
    "titles.candidates": ("Paires écrites", "Titres et textes de miniature écrits par recherche, avant les juges."),
    "hook.enabled": ("Chercher des accroches", "Une dizaine d'appels (~0,45 $ au plus par vidéo)."),
    "hook.model": ("Modèle de l'accroche", "Un juge plus faible laisse passer une accroche fade."),
    "hook.candidates": ("Accroches écrites", "12 par défaut, dont 4 au moins qui défient le bon sens."),
    "factcheck.enabled": ("Vérifier les faits", ""),
    "factcheck.model": ("Modèle de vérification", ""),
    "factcheck.max_searches": ("Recherches web maximum par script", "10 $ pour 1 000 recherches."),
    "factcheck.block_on_false": ("Bloquer si une affirmation est fausse", ""),
    "voice.fallback_voice": ("Voix de secours edge-tts", ""),
    "voice.elevenlabs_model": ("Modèle ElevenLabs", "eleven_v4 : le plus naturel."),
    "voice.sfx_model": (
        "Modèle des bruitages générés",
        "eleven_text_to_sound_v3 (défaut) ; eleven_text_to_sound_v2 en repli. Page « Voix et sons ».",
    ),
    "music.model": (
        "Modèle de musique",
        "music_v2_5 (défaut) ; music_v2 ou music_v1 en repli. Toujours instrumental.",
    ),
    "music.default_seconds": ("Durée proposée (s)", "De 15 à 90 secondes ; le montage boucle une musique plus courte."),
    "voice.language": ("Langue de la voix", ""),
    "voice.direction": ("Direction de jeu", "Balise lue par v3/v4, jamais prononcée."),
    "voice.scene_pause": ("Pause entre scènes (edge-tts)", "En secondes."),
    "voice.speed": ("Vitesse", "1.0 = normale (0.7 à 1.2)."),
    "voice.beat_pauses": (
        "Respiration entre les temps du récit (test)",
        "Une ligne vide entre deux temps du récit (pause plus longue). À écouter : la voix peut l'ignorer.",
    ),
    "voice.stability": ("Stabilité", "Plus bas = plus expressif, plus haut = plus régulier."),
    "voice.similarity_boost": ("Fidélité à la voix", ""),
    "visuals.model": ("Modèle d'image", ""),
    "visuals.image_size": ("Taille des images", "0.5K, 1K, 2K ou 4K (le prix change)."),
    "visuals.style": ("Style de dessin", "En anglais ; le même pour toutes les vidéos."),
    "visuals.label": ("Mention incrustée", "Vide : aucune mention sur l'image."),
    "visuals.max_workers": ("Images générées en parallèle", ""),
    "visuals.fit": ("Cadrage", "auto, cover ou blur."),
    "visuals.blur_above_ratio": ("Seuil du fond flouté", ""),
    "clips.enabled": ("Animer les images clés", "Sinon, images fixes avec effet Ken Burns (gratuit)."),
    "clips.provider": ("Fournisseur", "wavespeed (WaveSpeedAI) ou sandai (Sand AI)."),
    "clips.model": ("Modèle", ""),
    "clips.sandai": ("Sand AI", ""),
    "clips.wavespeed": ("WaveSpeedAI", ""),
    "clips.sandai.base_url": ("Sand AI : adresse de l'API", ""),
    "clips.sandai.enhance_prompt": ("Sand AI : réécrire le prompt", ""),
    "clips.sandai.requests_per_minute": ("Sand AI : requêtes par minute", ""),
    "clips.wavespeed.base_url": ("WaveSpeedAI : adresse de l'API", ""),
    "clips.wavespeed.requests_per_minute": ("WaveSpeedAI : créations par minute", "5 sur un compte neuf."),
    "clips.min_duration": ("Durée minimale d'un clip (s)", ""),
    "clips.max_duration": ("Durée maximale d'un clip (s)", ""),
    "clips.margin": ("Marge ajoutée à la scène (s)", ""),
    "clips.min_speed": ("Ralenti maximal", "0.8 = 80 % de la vitesse."),
    "clips.motion_style": (
        "Mouvement de l'animation",
        "scene : la scène entière, depuis son image de départ ; legacy : ancien prompt de petits mouvements.",
    ),
    "clips.max_workers": ("Clips générés en parallèle", ""),
    "clips.poll_interval": ("Intervalle de suivi (s)", ""),
    "clips.timeout_minutes": ("Attente maximale d'un clip (min)", "La tâche continue ; elle est reprise ensuite."),
    "clips.price_per_second": ("Prix par seconde (USD)", ""),
    "clips.hook_min_motion": (
        "Mouvement minimal du hook",
        "Sous cette valeur, le clip du hook est signalé comme presque fixe (0 = pas d'avertissement).",
    ),
    "captions.lines": ("Lignes de sous-titres", "1 ou 2 lignes affichées ensemble."),
    "captions.font": ("Police", ""),
    "captions.font_size": ("Taille", ""),
    "captions.fonts_dir": ("Dossier des polices", ""),
    "captions.highlight_color": ("Couleur du mot prononcé", "Format ASS (&HBBGGRR&)."),
    "captions.highlight_scale": ("Grossissement du mot prononcé (%)", ""),
    "captions.outline": ("Contour", ""),
    "captions.margin_v": ("Distance au bas de l'image", ""),
    "captions.words_per_group": ("Mots maximum par ligne", ""),
    "captions.max_chars_per_group": ("Caractères maximum par ligne", ""),
    "captions.digits": (
        "Nombres en chiffres dans les sous-titres",
        "Les nombres à partir de 10 et les années s'affichent en chiffres. La voix les lit toujours en toutes lettres.",
    ),
    "captions.warn_reading": (
        "Signaler les sous-titres trop rapides",
        "Une alerte par scène concernée, jamais bloquante. La vidéo ne change pas.",
    ),
    "captions.max_cps": (
        "Vitesse de lecture maximale (car./s)",
        "Au-dessus, un groupe de mots est signalé (jamais bloquant) : lire vite fait perdre le sens.",
    ),
    "assembler.ken_burns": ("Effet Ken Burns", ""),
    "assembler.ken_burns_zoom": ("Zoom Ken Burns", ""),
    "assembler.motion2d_zoom": ("Zoom des scènes 2D à plat", "0,10 = 10 %, sans profondeur."),
    "assembler.motion2d_depth": ("Profondeur des scènes 2D", "soft = douce, strong = forte, flat = à plat."),
    "assembler.music_path": (
        "Musique de fond",
        "Importez-la ci-dessous (dossier de travail). Prenez une musique instrumentale : des paroles gênent la voix.",
    ),
    "assembler.music_folder": (
        "Dossier de musiques",
        "Les musiques de ce dossier apparaissent au Montage sous « Ma musique ». Elles ne sont pas copiées : "
        "si le dossier est déplacé ou le disque débranché, elles ne sont plus trouvées. "
        "Musique instrumentale conseillée.",
    ),
    "assembler.music_volume": (
        "Volume de la musique",
        "La musique baisse sous la voix (voir « Baisse sous la voix »).",
    ),
    "assembler.music_default": (
        "Musique par défaut",
        "Identifiant d'une musique du catalogue, « mine » (votre musique), « none » (aucune) ou vide.",
    ),
    "assembler.music_fade_in": ("Fondu d'entrée de la musique (s)", ""),
    "assembler.music_fade_out": ("Fondu de sortie de la musique (s)", "Sur les dernières secondes de la vidéo."),
    "assembler.music_credit": (
        "Citer la musique dans la légende",
        "Facultatif : la licence CC0 n'exige aucune mention.",
    ),
    "assembler.voice_volume": ("Volume de la voix", ""),
    "assembler.fps": ("Images par seconde", ""),
    "assembler.resolution": ("Résolution", "1080x1920."),
    "assembler.from_segments": (
        "Assembler à partir des scènes rendues",
        "Chaque scène est rendue une fois et gardée : changer une scène ou la musique ne refait que ce qui change. "
        "Décochez pour revenir à l'assemblage d'origine, en une seule passe.",
    ),
    "captions.emphasis_font": ("Police du mot clé", "Playball (calligraphie). Vide : la police des autres mots."),
    "assembler.transition_frames": ("Durée d'une transition (images)", "Glissé choisi au Montage."),
    "assembler.ken_burns_moves": ("Mouvements des images fixes", "Suite répétée : in, out, left, right."),
    "assembler.punch_in.enabled": ("Cadrage plus serré à chaque coupe", "Punch-in sur chaque scène sauf la première."),
    "assembler.max_zoom_step": (
        "Vitesse maximale du zoom (par image)",
        "Le zoom ne varie jamais de plus que cela entre deux images d'une scène (0,006 = 0,6 %).",
    ),
    "assembler.punch_in.zoom": ("Cadrage plus serré à la coupe", "0,08 = 8 %, gardé pendant toute la scène."),
    "assembler.flash.frames": ("Images du flash blanc", "Le flash se choisit à l'étape Montage."),
    "assembler.ducking.enabled": ("La musique baisse sous la voix", ""),
    "assembler.ducking.threshold": ("Seuil de la voix", "Niveau linéaire, de 0 à 1."),
    "assembler.ducking.ratio": ("Force de la baisse", ""),
    "assembler.ducking.release": ("Retour de la musique (ms)", ""),
    "assembler.ambience.ambience_volume": (
        "Volume des bruitages de scène",
        "Sous la voix, et baissé quand elle parle. Première estimation, à régler à l'oreille.",
    ),
    "assembler.ambience.ambience_fade": ("Fondu des bruitages (s)", "En entrée et en sortie de chaque scène."),
    "assembler.ambience.translate_model": (
        "Modèle de traduction des bruitages",
        "Claude traduit votre description en anglais avant l'envoi à ElevenLabs.",
    ),
    "pricing.version": ("Date de la grille", "Changez-la quand vous modifiez un prix."),
    "pricing.claude": ("Claude ($ par million de tokens)", ""),
    "pricing.web_search_per_1000": ("Recherche web ($ pour 1 000)", ""),
    "pricing.elevenlabs_per_1000_chars": ("ElevenLabs ($ pour 1 000 caractères)", ""),
    "pricing.elevenlabs_sfx_per_minute": ("ElevenLabs bruitages ($ la minute)", "Prix affiché le 11 décembre 2026."),
    "pricing.elevenlabs_sfx_price_source": ("Source du prix des bruitages", ""),
    "pricing.elevenlabs_sfx_price_date": ("Date du prix des bruitages", ""),
    "pricing.elevenlabs_music_per_minute": (
        "ElevenLabs musique ($ la minute)",
        "Prix affiché le 11 décembre 2026 ; facturation exacte à confirmer.",
    ),
    "pricing.elevenlabs_music_price_source": ("Source du prix de la musique", ""),
    "pricing.elevenlabs_music_price_date": ("Date du prix de la musique", ""),
    "pricing.gemini_image_by_size": ("Gemini ($ par image selon la taille)", ""),
    "pricing.gemini_input_per_million": ("Gemini : entrée ($ par million de tokens)", ""),
    "pricing.gemini_text_output_per_million": ("Gemini : sortie texte ($ par million de tokens)", ""),
    "pricing.usd_to_eur": ("Euros pour 1 dollar", "Saisi à la main."),
    "pricing.monthly_budget_eur": ("Budget mensuel (€)", "Tous services confondus."),
}


PROVIDER_LABELS = {"wavespeed": "WaveSpeedAI", "sandai": "Sand AI"}


class ShowCondition(BaseModel):
    """One condition on another field of the page: its value is ``equals``, or anything but ``differs``."""

    field: str
    equals: str | None = None
    differs: str | None = None


#: A block of the page is shown when one of its alternatives holds; an alternative holds when all its conditions do.
#: Hidden values are kept in the settings: hiding a block never clears it.
SHOW_WHEN: dict[str, list[list[ShowCondition]]] = {
    # Sand AI only serves MAGI-2 when it is the provider.
    "clips.sandai": [
        [ShowCondition(field="clips.provider", equals="sandai"), ShowCondition(field="clips.model", equals=MAGI_ID)]
    ],
    # WaveSpeedAI serves every model, and is the provider of every model but MAGI-2.
    "clips.wavespeed": [
        [ShowCondition(field="clips.provider", equals="wavespeed")],
        [ShowCondition(field="clips.model", differs=MAGI_ID)],
    ],
}


class PinRule(BaseModel):
    """The provider a model imposes.

    While ``field`` is not one of ``allowed``, the provider field shows ``value`` with ``note`` and cannot be changed.
    """

    field: str
    allowed: list[str]
    value: str
    note: str


#: Other models are only served by WaveSpeedAI, so the provider field is pinned to it for them.
PINNED: dict[str, PinRule] = {
    "clips.provider": PinRule(
        field="clips.model", allowed=[MAGI_ID], value="wavespeed", note="WaveSpeedAI (imposé par ce modèle)"
    ),
}


class SettingsForm(BaseModel):
    """What the settings page needs: the schema, French labels, current and default values."""

    json_schema: dict[str, Any]
    sections: dict[str, tuple[str, str]]
    labels: dict[str, tuple[str, str]]
    hidden: list[str]
    #: Effective values (stored ones over the defaults), without secrets nor folders.
    values: dict[str, Any]
    defaults: dict[str, Any]
    #: Text of each choice of a list (value → text), for the fields that are lists.
    choices: dict[str, dict[str, str]]
    show_when: dict[str, list[list[ShowCondition]]]
    pinned: dict[str, PinRule]


def _model_choices(current: Settings) -> dict[str, str]:
    """Each model of the catalogue with its price, as shown (the price is copied from the catalogue, never computed)."""
    choices = {
        model.id: f"{model.label} : {model.price_per_second:.4f}".replace(".", ",") + " $/s"
        for model in catalog(current).values()
    }
    if current.clips.model not in choices:
        choices[current.clips.model] = f"{current.clips.model} (hors catalogue)"
    return choices


def _strip(data: dict[str, Any]) -> dict[str, Any]:
    for path in HIDDEN:
        node: Any = data
        *parents, last = path.split(".")
        for part in parents:
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, dict):
            node.pop(last, None)
    return data


def form_values(settings: Settings) -> dict[str, Any]:
    return _strip(settings_to_json(settings))


def build_form(current: Settings) -> SettingsForm:
    return SettingsForm(
        json_schema=Settings.model_json_schema(),
        sections=SECTIONS,
        labels=LABELS,
        hidden=list(HIDDEN),
        values=form_values(current),
        defaults=form_values(Settings()),
        choices={
            "clips.provider": PROVIDER_LABELS,
            "clips.model": _model_choices(current),
        },
        show_when=SHOW_WHEN,
        pinned=PINNED,
    )
