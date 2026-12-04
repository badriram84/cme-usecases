"""Workspace facts: config/dev.yaml, overridden by the env vars Databricks Apps sets from the bound resources. No secret is read or stored."""
import os

from services import paths  # noqa: F401
from core.config import load_config


def cfg() -> dict:
    return load_config()


def values() -> dict:
    c = cfg()
    return {"catalog": c["catalog"], "schema": c["uc1"]["schema"]}


def fq() -> str:
    v = values()
    return f"{v['catalog']}.{v['schema']}"


def warehouse_id() -> str:
    return os.environ.get("DATABRICKS_WAREHOUSE_ID") or cfg()["workspace"]["warehouse_id"]


def endpoints() -> dict:
    c = cfg()["llm"]
    return {"small": os.environ.get("LLM_SMALL") or c["small"], "mid": os.environ.get("LLM_MID") or c["mid"]}
