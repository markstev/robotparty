"""Persistence helpers for remembering the user's selected camera feed."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from .state import CameraConfig

DEFAULT_SETTINGS_PATH = Path(__file__).resolve().parents[2] / "camera_settings.json"


def load_camera_config(path: Path | None = None) -> CameraConfig | None:
    """Load persisted camera config if present and valid; return None otherwise."""
    target = path or DEFAULT_SETTINGS_PATH
    try:
        if not target.exists():
            return None
        raw = json.loads(target.read_text(encoding="utf-8"))
        return CameraConfig(**raw)
    except Exception:
        return None


def save_camera_config(config: CameraConfig, path: Path | None = None) -> None:
    """Atomically save camera config to disk so restarts preserve UI camera choice."""
    target = path or DEFAULT_SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = config.model_dump_json(indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=".camera_settings_",
        suffix=".tmp",
        dir=str(target.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
