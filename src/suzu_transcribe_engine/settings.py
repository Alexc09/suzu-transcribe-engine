"""Reads the settings that the sound uses: data/config.json."""
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent


@lru_cache
def config() -> dict:
    return json.loads((ROOT / "data/config.json").read_text())
