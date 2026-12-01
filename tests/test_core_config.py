import pytest

from core import config


def test_table_name():
    assert config.table_name("uc1", "x") == "workspace.cme_uc1.x"
    assert config.table_name("uc5", "y") == "workspace.cme_uc5.y"


def test_volume_path():
    assert config.volume_path("uc1") == "/Volumes/workspace/cme_uc1/raw"
    assert config.volume_path("uc1", "a", "b.csv") == "/Volumes/workspace/cme_uc1/raw/a/b.csv"


def test_unknown_uc():
    with pytest.raises(KeyError):
        config.table_name("uc9", "x")


def test_llm_endpoint():
    assert config.llm_endpoint("small") == "databricks-gpt-oss-20b"
