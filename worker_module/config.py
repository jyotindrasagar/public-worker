"""Loads the worker registry and routing table, and resolves environment variables."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml

MODULE_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = MODULE_ROOT / "config"
TEMPLATES_DIR = MODULE_ROOT / "templates"
LOG_DIR = MODULE_ROOT / "logs"


def env(name: str) -> str | None:
    """Read an environment variable. Falls back to the Windows user registry so values
    set after the app started (e.g. FREELLMAPI_KEY) are still found."""
    value = os.environ.get(name)
    if value:
        return value
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, _ = winreg.QueryValueEx(key, name)
                return str(value) if value else None
        except OSError:
            return None
    return None


def expand(text: str) -> str:
    """Expand %VAR% / $VAR in a path string."""
    return os.path.expandvars(text)


def merge(base: dict, own: dict) -> dict:
    """own wins; blocks inside blocks are merged, lists are replaced."""
    return {**base, **{k: merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v for k, v in own.items()}}


def load_yaml(name: str) -> dict:
    """config/<name>, with this PC's own settings from config/<name>.local.yaml on top (never committed)."""
    out: dict = {}
    for f in (CONFIG_DIR / name, CONFIG_DIR / name.replace(".yaml", ".local.yaml")):
        if f.exists():
            out = merge(out, yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    return out


def load_workers() -> dict[str, dict]:
    """Read fresh each call, so edits to workers.yaml apply without a restart."""
    workers = load_yaml("workers.yaml").get("workers", {}) or {}
    for name, cfg in workers.items():
        cfg["name"] = name
    return workers


def load_routing() -> dict:
    return load_yaml("routing.yaml")


def core_rules() -> str:
    path = CONFIG_DIR / "core-rules.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""
