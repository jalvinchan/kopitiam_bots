"""Paths, config.toml loading (with optional config.local.toml) and the .env reader."""

import os
import tomllib
import logging
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
LOG_DIR = HERE / "logs"
DATA_DIR = HERE / "data"
LOG_PATH = LOG_DIR / "kopitiam.log"
STATE_PATH = DATA_DIR / "state.json"
log = logging.getLogger("kopitiam")


def merge_config(base, override):
    """Deep merge: tables merge key by key; other values (scalars, lists) replace.
    One exception: two lists of tables that all have an "id" (the [[characters]] blocks)
    merge by id, so the local file can override one field of one character."""
    if isinstance(base, dict) and isinstance(override, dict):
        merged = dict(base)
        for key, value in override.items():
            merged[key] = merge_config(base[key], value) if key in base else value
        return merged
    if is_id_tables(base) and is_id_tables(override):
        by_id = {item["id"]: item for item in override}
        merged = [merge_config(item, by_id[item["id"]]) if item["id"] in by_id else item for item in base]
        return merged + [item for item in override if item["id"] not in {b["id"] for b in base}]
    return override


def is_id_tables(value):
    return isinstance(value, list) and bool(value) and all(isinstance(i, dict) and "id" in i for i in value)


def load_config(default_path, local_path):
    """config.toml holds the defaults; config.local.toml (optional) is merged on top."""
    with open(default_path, "rb") as f:
        config = tomllib.load(f)
    loaded = [Path(default_path).name]
    if Path(local_path).exists():
        with open(local_path, "rb") as f:
            config = merge_config(config, tomllib.load(f))
        loaded.append(Path(local_path).name)
    log.info("Config loaded from: %s", ", ".join(loaded))
    return config


def load_env(path):
    """Minimal .env reader: KEY=VALUE lines, existing environment wins."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))
