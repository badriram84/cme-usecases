"""U5-4a: the uc5 generator is split into single-purpose modules; clean-mode output for the same seed is unchanged."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import uc5_digest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "src/uc5_venue_studio/gen"


def test_clean_mode_output_matches_the_digest_pinned_before_the_split():
    pinned = json.loads((ROOT / "tests/fixtures/uc5_clean_digest.json").read_text(encoding="utf-8"))
    assert uc5_digest.clean_digest() == pinned


def test_generator_parts_are_separate_modules_and_stay_small():
    names = {p.stem for p in GEN.glob("*.py")}
    assert {"common", "event_parts", "sales", "guardrail_plants", "event", "assign", "model"} <= names
    for p in GEN.glob("*.py"):
        assert len(p.read_text(encoding="utf-8").splitlines()) <= 400, p.name
