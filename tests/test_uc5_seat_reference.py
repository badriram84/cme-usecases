"""U5-4b.2: Lakebase seat references. Root cause: event rows were inserted ON CONFLICT DO NOTHING, so after the source data changed, the
stored configuration of an event was stale and its versions (built from the current map) were read against another configuration's seats."""
import datetime as dt

import pandas as pd

from uc5_venue_studio.manifest.integrity import seat_reference_violations
from uc5_venue_studio.manifest.store import PgStore


class FakeCur:
    def __init__(self, log, stored):
        self.log, self.stored, self._rows = log, stored, []

    def execute(self, sql, params=None):
        self.log.append((sql, params))
        if sql.startswith("SELECT configuration_id, event_date FROM event"):
            self._rows = [self.stored[params[0]]] if params[0] in self.stored else []
        elif sql.startswith("SELECT name, section_id"):
            self._rows = [("101", 1)]
        else:
            self._rows = []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class FakeConn:
    def __init__(self, stored):
        self.log, self.stored = [], stored

    def cursor(self):
        return FakeCur(self.log, self.stored)

    def commit(self):
        pass

    def rollback(self):
        pass


def _ev(eid, cfg, d):
    return {"event_id": eid, "venue_id": "V", "configuration_id": cfg, "category": "concert", "event_date": d, "on_sale_date": d, "state": "S"}


def test_event_rows_are_upserted_and_changed_ones_reported():
    conn = FakeConn({"E1": ("CFG-BASKETBALL", dt.date(2027, 1, 13)), "E2": ("CFG-ENDSTAGE", dt.date(2027, 2, 1))})
    store = PgStore(conn, "uc5")
    seats = pd.DataFrame(columns=["section", "row", "seat_number", "seat_id", "x", "y", "is_accessible", "is_companion", "view_score", "distance_score"])
    changed = store.ensure_reference({"venue_id": "V", "name": "n", "state": "s"}, {"CFG-ENDSTAGE": "End"}, {"CFG-ENDSTAGE": seats},
                                     [_ev("E1", "CFG-ENDSTAGE", dt.date(2027, 1, 1)), _ev("E2", "CFG-ENDSTAGE", dt.date(2027, 2, 1)), _ev("E3", "CFG-ENDSTAGE", dt.date(2027, 3, 1))])
    assert changed == ["E1"]      # E2 is unchanged, E3 is new
    ins = [s for s, _ in conn.log if s.startswith("INSERT INTO event")]
    assert len(ins) == 3 and all("configuration_id = EXCLUDED.configuration_id" in s and "ON CONFLICT (event_id) DO UPDATE" in s and "DO NOTHING" not in s for s in ins)


def test_integrity_lists_every_version_that_holds_a_seat_the_map_lacks():
    class S:
        gaps = {"E1": [(1, 18000)], "E2": []}

        def seat_reference_gaps(self, e):
            return self.gaps[e]
    assert seat_reference_violations(S(), ["E1", "E2"]) == [("E1", 1, 18000)]
    assert seat_reference_violations(S(), ["E2"]) == []
