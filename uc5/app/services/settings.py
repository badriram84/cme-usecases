"""Workspace facts: config/dev.yaml, overridden by the env vars Databricks Apps sets from the bound resources. No secret is read or stored."""
import os

from core.config import load_config


def cfg() -> dict:
    return load_config()


def app_cfg() -> dict:
    """config/uc5/app.yaml: how long a screen waits for the model, and the texts shown on a timeout."""
    import yaml
    from services import paths
    return yaml.safe_load((paths.ROOT / "config" / "uc5" / "app.yaml").read_text(encoding="utf-8"))


def catalog_schema() -> tuple[str, str]:
    c = cfg()
    return c["catalog"], c["uc5"]["schema"]


def fq() -> str:
    return ".".join(catalog_schema())


def warehouse_id() -> str:
    return os.environ.get("DATABRICKS_WAREHOUSE_ID") or cfg()["workspace"]["warehouse_id"]


def endpoints() -> dict:
    c = cfg()["llm"]
    return {"small": os.environ.get("LLM_SMALL") or c["small"], "mid": os.environ.get("LLM_MID") or c["mid"]}
