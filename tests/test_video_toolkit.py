import pytest
from PIL import Image
from tools.video import specs, cards, emailcheck


@pytest.mark.parametrize("name", ["uc1", "uc5"])
def test_specs_load_and_every_scene_has_narration(name):
    spec = specs.load(name)
    assert spec["scenes"]
    for s in spec["scenes"]:
        assert s["lines"] and all(l.strip() for l in s["lines"]), s["id"]
        if s["type"] == "browser":
            assert s["steps"]
            assert sum(1 for st in s["steps"] if st["do"] == "say") <= len(s["lines"])


def test_validate_catches_missing_narration():
    assert specs.validate({"scenes": [{"id": "a", "type": "card"}]})


@pytest.mark.parametrize("name", ["uc1", "uc5"])
def test_cards_render_1920x1080(name):
    for s in specs.load(name)["scenes"]:
        if s["type"] != "browser":
            ims = cards.render_scene(s)
            assert ims and all(isinstance(i, Image.Image) and i.size == (1920, 1080) for i in ims)


def test_min_font_size_28():
    assert cards.font(10).size >= 28


def test_email_check_catches_planted_email():
    assert emailcheck.find_email("hello name@example.com bye") == "name@example.com"
    assert emailcheck.find_email("no address here") is None
    assert emailcheck.problems("[dev x] job") and emailcheck.problems("price $$5")
