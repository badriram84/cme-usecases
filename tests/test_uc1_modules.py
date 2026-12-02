"""U1-3c: the uc1 generator is split into single-purpose modules; clean-mode output for the same seed is unchanged."""
import json
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import uc1_digest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "src/uc1_ad_revenue/gen"


def test_clean_mode_small_output_is_byte_identical_to_the_pinned_digest():
    pinned = json.loads((ROOT / "tests/fixtures/uc1_clean_digest.json").read_text(encoding="utf-8"))
    assert uc1_digest.clean_digest() == pinned


def test_generator_parts_are_separate_modules_and_stay_small():
    names = {p.stem for p in GEN.glob("*.py")}
    assert {"orders", "delivery", "invoices", "payments", "contract_sources", "noise", "decoys", "planted", "common"} <= names
    for p in GEN.glob("*.py"):
        assert len(p.read_text(encoding="utf-8").splitlines()) <= 400, p.name


def test_modules_over_400_lines_are_listed_as_warnings():
    big = {str(f.relative_to(ROOT)): n for f in (ROOT / "src").rglob("*.py") if (n := len(f.read_text(encoding="utf-8").splitlines())) > 400}
    if big:
        warnings.warn(f"modules over 400 lines: {big}")
