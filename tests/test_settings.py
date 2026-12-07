"""Tests for JSON user settings."""

from pathlib import Path

import pytest

from safesync.data.settings import Settings, SettingsStore


def test_settings_round_trip_and_default_load(tmp_path: Path) -> None:
    """Settings defaults and saved preferences round-trip through JSON."""
    store = SettingsStore(tmp_path / "config" / "settings.json")
    assert store.load() == Settings()
    settings = Settings(
        theme="dark",
        default_destination=tmp_path / "backups",
        default_retention_count=7,
        default_compress=True,
    )

    store.save(settings)

    assert store.load() == settings


def test_invalid_settings_are_reported(tmp_path: Path) -> None:
    """Invalid settings JSON and preference values do not silently default."""
    path = tmp_path / "settings.json"
    path.write_text('{"theme": "neon"}', encoding="utf-8")

    with pytest.raises(ValueError, match="Invalid theme"):
        SettingsStore(path).load()
    with pytest.raises(ValueError, match="default_retention_count"):
        SettingsStore(path).save(Settings(default_retention_count=0))
