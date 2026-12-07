"""Main pipeline orchestrator with human validation points."""

from __future__ import annotations

import json
from pathlib import Path

from loguru import logger

from .assembler import Assembler, split_duration
from .captions import CaptionsGenerator
from .config import Settings
from .script_generator import ScriptGenerator
from .utils import create_run_directory, probe_duration
from .visuals import VisualsFetcher
from .voice_generator import VoiceGenerator


class Pipeline:
    """Orchestrates the full semi-automatic video generation pipeline."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.script_gen = ScriptGenerator(settings)
        self.voice_gen = VoiceGenerator(settings)
        self.visuals = VisualsFetcher(settings)
        self.captions = CaptionsGenerator(settings)
        self.assembler = Assembler(settings)

    def generate_assets(self, topic: str) -> Path:
        """Generate all assets and pause for human validation."""
        run_dir = create_run_directory(self.settings.output_dir, topic)
        logger.info(f"Starting asset generation in {run_dir}")

        # 1. Script
        script_path = run_dir / "script.json"
        script = self.script_gen.generate(topic, script_path)
        full_text = " ".join(scene["text"] for scene in script.get("scenes", []))

        # 2. Voice
        voice_path = run_dir / "voice.mp3"
        self.voice_gen.generate(full_text, voice_path)

        # 3. Visuals
        visuals_dir = run_dir / "visuals"
        visual_paths = self.visuals.fetch_for_scenes(script.get("scenes", []), visuals_dir)

        # 4. Captions (with fallback if faster-whisper is missing)
        captions_path = run_dir / "captions.ass"
        self.captions.generate(voice_path, captions_path, script_text=full_text)

        # Metadata
        metadata = {
            "topic": topic,
            "run_dir": str(run_dir),
            "script_path": str(script_path),
            "voice_path": str(voice_path),
            "visuals": [str(p) for p in visual_paths],
            "captions_path": str(captions_path),
            "voice_engine": self.voice_gen.engine_used,
            "status": "assets_ready",
        }
        (run_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

        logger.success("Assets generated. Please validate before assembling.")
        logger.info(f"Run directory: {run_dir}")
        self._print_validation_checklist(run_dir)
        return run_dir

    def assemble(self, run_dir: Path) -> Path:
        """Assemble final video after human validation."""
        logger.info(f"Assembling video from {run_dir}")
        metadata_path = run_dir / "metadata.json"
        if not metadata_path.exists():
            raise FileNotFoundError("metadata.json not found. Run generate first.")

        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        visuals = [Path(p) for p in metadata["visuals"]]
        voice = Path(metadata["voice_path"])
        captions = Path(metadata["captions_path"])
        output = run_dir / "final.mp4"

        # Each image stays on screen for a share of the voice-over proportional
        # to the length of its scene text.
        script = json.loads(Path(metadata["script_path"]).read_text(encoding="utf-8"))
        texts = [scene["text"] for scene in script.get("scenes", [])]
        if len(texts) != len(visuals):
            raise ValueError(f"{len(texts)} scènes dans script.json mais {len(visuals)} visuels")
        durations = split_duration(texts, probe_duration(voice))

        # Optional music (place a file named background.mp3 in assets/music/)
        music = Path("assets/music/background.mp3")
        music_path = music if music.exists() else None

        self.assembler.assemble(visuals, durations, voice, captions, output, music_path)
        metadata["status"] = "assembled"
        metadata["final_video"] = str(output)
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        logger.success(f"Final video ready: {output}")
        return output

    @staticmethod
    def _print_validation_checklist(run_dir: Path) -> None:
        print("\n" + "=" * 60)
        print("VALIDATION HUMAINE REQUISE")
        print("=" * 60)
        print(f"Dossier : {run_dir}")
        print("Vérifiez :")
        print("  1. script.json → exactitude des faits + hook")
        print("  2. voice.mp3 → naturel et prononciation")
        print("  3. visuals/ → pertinence des images")
        print("  4. captions.ass → lisibilité et synchronisation")
        print("  5. Durée totale cible : 45-60 secondes")
        print("\nUne fois validé, lancez :")
        print(f"  video-gen assemble {run_dir}")
        print("=" * 60 + "\n")
