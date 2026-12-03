"""U5-4b.2: resolvers built from the seat map's own naming formats (gen/venue.py) and the reason list (ops_schema.json), not from holdout texts."""
import itertools

import pytest

from uc5_venue_studio.configs import load_edit_resolvers
from uc5_venue_studio.gen.model import load_gen_config
from uc5_venue_studio.gen.venue import build_seat_maps, row_label
from uc5_venue_studio.llm import resolvers as R
from uc5_venue_studio.llm.ambiguity import analyse
from uc5_venue_studio.manifest.ops import load_schema


@pytest.fixture(scope="module")
def names():
    maps = build_seat_maps(load_gen_config(small=True, hard_mode=False))
    secs = sorted({s for df in maps.values() for s in df["section"]})
    rows = sorted({r for df in maps.values() for r in df["row"]}) + [row_label(i) for i in (0, 9, 25, 26, 27, 51)]
    return secs, sorted(set(rows))


def test_seat_map_uses_bowl_and_floor_section_codes(names):
    secs, _ = names
    assert any(s.isdigit() for s in secs) and any(s.startswith("F") for s in secs)      # the formats the resolver must know


def test_every_section_name_resolves_in_every_written_form(names):
    secs, _ = names
    for s in secs:
        for form in (f"{s}", f"sec {s}", f"Sec. {s}", f"section {s}", f"Section {s}", f"kill section {s} row B seats 1-4"):
            assert R.sections(form) == {s}, form


def test_sections_ignore_dates_and_seat_numbers():
    assert R.sections("hold row C seats 5-8 until 2026-12-04") == set()
    assert R.sections("sections 105 and F2") == {"105", "F2"}


def test_every_row_label_resolves_with_a_row_word_and_after_a_section(names):
    secs, rows = names
    assert any(len(r) == 2 for r in rows)
    for r in rows:
        assert R.rows(f"Kill section 105 row {r} seats 5-8") == {r}
        assert R.rows(f"kill section 105 row {r.lower()} seats 5-8") == {r}
        assert R.rows(f"105 {r} 5-8 camera") == {r}
        assert R.rows(f"Row {r}, section F1") == {r}


def test_numeric_rows_and_not_seat_numbers():
    assert R.rows("kill section 105 row 12 seats 3-6") == {"12"}
    assert R.seat_numbers("kill section 105 row 12 seats 3-6") == {3, 6}
    assert R.seat_numbers("hold F2 row C seats 5-8") == {5, 8}      # the 2 of F2 is not a seat


def test_row_word_is_not_followed_by_a_stop_word():
    assert R.rows("release the row of seats in section 105") == set()


def test_seat_range_forms():
    for t in ("seats 5-8", "seat 7 only", "105 C 5-8", "F1 B 3 to 6", "the first four seats", "row C 5-8"):
        assert R.has_seat_range(t), t
    assert not R.has_seat_range("kill section 105 row C for the camera")


REASONS = load_schema()["items"]["oneOf"][0]["properties"]["reason"]["enum"]


def test_reason_list_names_resolve_to_themselves():
    for r in REASONS:
        assert R.reason_categories(f"reason: {r}") == {r}
    assert R.reason_categories("kill it (other)") == {"other"} and R.reason_categories("reason other") == {"other"}


def test_every_synonym_in_config_maps_to_its_category():
    syn = load_edit_resolvers()["reason_synonyms"]
    assert set(syn) <= set(REASONS)
    for cat, words in syn.items():
        for w in words:
            assert cat in R.reason_categories(f"because of the {w}"), (cat, w)


def test_unknown_reason_asks_and_other_words_are_not_the_category():
    assert R.reason_categories("because of the fog machine") == set()
    assert R.reason_categories("kill the other seats in row B") == set()
    g = analyse("Kill section 105 row C seats 1-4 for the fog machine")
    assert ("kill_range", "reason") in g.missing and "reason" in g.question()


def test_floor_section_request_is_complete():
    assert analyse("Hold F2 row AA seats 3-6 for the artist until 2026-12-10").complete
    assert analyse("kill sec 116 row F seats 6-11 reason (other)").complete
