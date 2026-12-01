"""Workspace config loader. Single source of catalog/schema/volume/endpoint values."""
import os
from functools import lru_cache
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "dev.yaml"


@lru_cache(maxsize=None)
def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_config(path=None) -> dict:
    """Load config/dev.yaml (override with `path` or the CME_CONFIG env var)."""
    p = path or os.environ.get("CME_CONFIG") or DEFAULT_CONFIG
    return _load(str(p))


def _uc(cfg: dict, uc: str) -> dict:
    if uc not in cfg or not isinstance(cfg[uc], dict):
        raise KeyError(f"unknown use case '{uc}' in config")
    return cfg[uc]


def table_name(uc: str, name: str, cfg: dict | None = None) -> str:
    """table_name('uc1', 'x') -> 'workspace.cme_uc1.x'."""
    cfg = cfg or load_config()
    return f"{cfg['catalog']}.{_uc(cfg, uc)['schema']}.{name}"


def volume_path(uc: str, *parts: str, cfg: dict | None = None) -> str:
    """volume_path('uc1', 'a', 'b') -> '/Volumes/workspace/cme_uc1/raw/a/b'."""
    cfg = cfg or load_config()
    base = _uc(cfg, uc)["volume_path"].rstrip("/")
    tail = "/".join(str(p).strip("/\\") for p in parts if str(p))
    return f"{base}/{tail}" if tail else base


def llm_endpoint(size: str = "small", cfg: dict | None = None) -> str:
    cfg = cfg or load_config()
    return cfg["llm"][size]
