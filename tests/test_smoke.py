from pathlib import Path

import pytest
import yaml

CONFIG = Path(__file__).resolve().parents[1] / "config" / "dev.yaml"

REQUIRED_KEYS = [
    "workspace.host",
    "workspace.profile",
    "workspace.warehouse_id",
    "catalog",
    "uc1.schema",
    "uc1.volume",
    "uc1.volume_path",
    "uc5.schema",
    "uc5.volume",
    "uc5.volume_path",
    "llm.small",
    "llm.mid",
]


def _get(cfg, dotted):
    for part in dotted.split("."):
        cfg = cfg[part]
    return cfg


@pytest.fixture(scope="module")
def cfg():
    return yaml.safe_load(CONFIG.read_text())


@pytest.mark.parametrize("key", REQUIRED_KEYS)
def test_required_key_present(cfg, key):
    assert _get(cfg, key)


def test_volume_paths_match_catalog_schema(cfg):
    for uc in ("uc1", "uc5"):
        expected = f"/Volumes/{cfg['catalog']}/{cfg[uc]['schema']}/{cfg[uc]['volume']}"
        assert cfg[uc]["volume_path"] == expected
