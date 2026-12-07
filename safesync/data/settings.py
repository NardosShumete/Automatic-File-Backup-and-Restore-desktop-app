"""JSON-backed user preferences."""

from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """Application preferences that are independent of backup job records."""

    theme: str = "system"
    default_destination: Path | None = None
    default_retention_count: int = 10
    default_compress: bool = False


class SettingsStore:
    """Load and atomically save settings in JSON format."""

    def __init__(self, path: Path) -> None:
        """Create a settings store at `path`."""
        self.path = Path(path).expanduser()
        self._lock = threading.RLock()

    def load(self) -> Settings:
        """Load validated settings, or return defaults when no file exists."""
        with self._lock:
            if not self.path.exists():
                return Settings()
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise ValueError(f"Could not read settings file {self.path}: {error}") from error
        if not isinstance(data, dict):
            raise ValueError("Settings file must contain a JSON object.")
        theme = data.get("theme", "system")
        retention = data.get("default_retention_count", 10)
        destination_value = data.get("default_destination")
        compress = data.get("default_compress", False)
        if theme not in ("light", "dark", "system"):
            raise ValueError(f"Invalid theme setting: {theme}")
        if not isinstance(retention, int) or isinstance(retention, bool) or retention < 1:
            raise ValueError("default_retention_count must be a positive integer.")
        if not isinstance(compress, bool):
            raise ValueError("default_compress must be a boolean.")
        if destination_value is not None and not isinstance(destination_value, str):
            raise ValueError("default_destination must be a path string or null.")
        return Settings(
            theme=theme,
            default_destination=(
                None if destination_value is None else Path(destination_value).expanduser()
            ),
            default_retention_count=retention,
            default_compress=compress,
        )

    def save(self, settings: Settings) -> None:
        """Validate and atomically save settings to disk."""
        _validate_settings(settings)
        payload = {
            "version": 1,
            "theme": settings.theme,
            "default_destination": (
                None
                if settings.default_destination is None
                else str(settings.default_destination.expanduser())
            ),
            "default_retention_count": settings.default_retention_count,
            "default_compress": settings.default_compress,
        }
        text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
            try:
                temporary.write_text(text, encoding="utf-8")
                os.replace(temporary, self.path)
            except OSError as error:
                try:
                    temporary.unlink(missing_ok=True)
                except FileNotFoundError:
                    pass
                except OSError as cleanup_error:
                    raise OSError(
                        f"Could not save settings ({error}) or remove temporary file "
                        f"{temporary} ({cleanup_error})."
                    ) from error
                raise


def _validate_settings(settings: Settings) -> None:
    if not isinstance(settings.theme, str) or settings.theme not in (
        "light",
        "dark",
        "system",
    ):
        raise ValueError(f"Invalid theme setting: {settings.theme}")
    if (
        not isinstance(settings.default_retention_count, int)
        or isinstance(settings.default_retention_count, bool)
        or settings.default_retention_count < 1
    ):
        raise ValueError("default_retention_count must be at least 1.")
    if not isinstance(settings.default_compress, bool):
        raise ValueError("default_compress must be a boolean.")
    if settings.default_destination is not None and not isinstance(
        settings.default_destination, Path
    ):
        raise ValueError("default_destination must be a pathlib.Path or None.")
