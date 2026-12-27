"""The routes of the local server, one file per domain."""

from __future__ import annotations

from fastapi import FastAPI

from .. import keys as keystore
from ..balance_book import BalanceBook
from ..context import Api, current_workdir
from ..models_download import ModelDownloader
from . import (
    ambience,
    archive,
    assembly,
    auto,
    balances,
    clips,
    costs,
    diagram,
    engine2d,
    factcheck,
    hook,
    images,
    jobs,
    keys,
    models,
    music,
    publish,
    runs,
    scenes,
    script,
    settings,
    shots,
    stages,
    system,
    themes,
    titles,
    update,
    voices,
)


def register_routes(app: FastAPI, api: Api) -> None:
    """Add every route, in the order the API has always had (a test keeps it)."""
    common = (api.run_dir, api.editable, api.settings, api.start, api.needs_confirmation)
    system.register(app, api)
    api.balances = BalanceBook(api.settings, current_workdir)
    balances.register(app, api.balances, api.settings)
    runs.register(app, api)
    runs.register_new(app, api)
    themes.register(app, api)
    jobs.register_run(app, api)
    script.register_reading(app, api)
    scenes.register_motion(app, api)
    stages.register(app, api)
    auto.register(app, api)
    jobs.register_tasks(app, api)
    system.register_bug_report(app, api)
    engine2d.register(app, *common)
    hook.register(app, *common)
    titles.register(app, *common)
    shots.register(app, *common)
    diagram.register(app, *common)
    archive.register(app, *common)
    ambience.register(app, *common, lambda: keystore.get_key("ELEVENLABS_API_KEY"))
    script.register_check(app, api)
    scenes.register_image_text(app, api)
    script.register_save(app, api)
    factcheck.register(app, api)
    script.register_structure(app, api)
    images.register(app, api)
    clips.register_selection(app, api)
    scenes.register_preview(app, api)
    clips.register_scene(app, api)
    assembly.register(app, api)
    music.register(app, api)
    settings.register_folders(app, api)
    clips.register_models(app, api)
    images.register_characters(app, api)
    keys.register(app, api)
    settings.register(app, api)
    voices.register(app, api)
    music.register_generated(app, api)
    voices.register_samples(app, api)
    publish.register(app, api)
    system.register_desktop(app, api)
    costs.register(app, api)
    app.state.models = ModelDownloader()
    models.register(app, app.state.models)
    update.register(app, api.updater, keystore.confirm_started)
