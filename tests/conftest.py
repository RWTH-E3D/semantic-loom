"""Shared test settings."""

import pytest


@pytest.fixture(autouse=True)
def _model_settings_dir(tmp_path, monkeypatch):
    """Tests never read or write the user's model settings (and API keys) in ~/.config/semantic-loom."""
    monkeypatch.setenv("LOOM_CONFIG_DIR", str(tmp_path / "loom-config"))
