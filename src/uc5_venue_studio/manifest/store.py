"""Manifest versions: draft -> publish, parent_version_id kept, diff between any two versions.

Two stores with the same methods: MemoryStore (tests, local runs) and PgStore (Lakebase, tables from the db/migrations).
A version is a full snapshot of seat statuses. A published version is never edited: edits (ops.apply_ops) always save a
new draft whose parent is the version they started from.
"""
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from uc5_venue_studio.manifest.model import ManifestState, SeatMap, diff_states


@dataclass
class ManifestVersion:
    version_id: int
    version_no: int
    event_id: str
    parent_version_id: int | None
    status: str                 # draft | published
    created_by: str
    note: str | None
    state: ManifestState

    def meta(self) -> dict:
        return {"version_id": self.version_id, "version_no": self.version_no, "event_id": self.event_id,
                "parent_version_id": self.parent_version_id, "status": self.status, "created_by": self.created_by,
                "note": self.note}


def seat_map_hash(seat_ids) -> str:
    """Hash of a seat map: its seat ids, sorted. Equal maps hash equal whatever the order."""
    import hashlib
    return hashlib.sha256("\n".join(sorted(map(str, seat_ids))).encode("utf-8")).hexdigest()[:16]


class _Base:
    def diff(self, version_a: int, version_b: int) -> list[dict]:
        """Seat differences going from version_a to version_b (any two versions of the same event)."""
        a, b = self.get(version_a), self.get(version_b)
        if a.event_id != b.event_id:
            raise ValueError("versions belong to different events")
        return diff_states(a.state, b.state)


class MemoryStore(_Base):
    def __init__(self):
        self._v: dict[int, ManifestVersion] = {}
        self._next = 1

    def add_version(self, event_id, state, parent_version_id=None, status="draft", created_by="system", note=None):
        if parent_version_id is not None and self._v[parent_version_id].event_id != event_id:
            raise ValueError("parent version belongs to a different event")
        no = 1 + max([v.version_no for v in self._v.values() if v.event_id == event_id], default=0)
        v = ManifestVersion(self._next, no, event_id, parent_version_id, status, created_by, note, state.copy())
        self._v[v.version_id] = v
        self._next += 1
        return v

    def get(self, version_id) -> ManifestVersion:
        v = self._v[version_id]
        return ManifestVersion(v.version_id, v.version_no, v.event_id, v.parent_version_id, v.status, v.created_by,
                               v.note, v.state.copy())

    def publish(self, version_id) -> ManifestVersion:
        v = self._v[version_id]
        if v.status != "draft":
            raise ValueError(f"version {version_id} is already {v.status}")
        v.status = "published"
        return self.get(version_id)

    def version_seat_hash(self, version_id) -> str:
        return seat_map_hash(self.get(version_id).state.seatmap.seat_id)

    def seat_reference_gaps(self, event_id) -> list[tuple]:
        return []      # a version carries its own seat map in memory

    def versions(self, event_id) -> list[dict]:
        return [v.meta() for v in sorted(self._v.values(), key=lambda x: x.version_no) if v.event_id == event_id]


class PgStore(_Base):
    """Lakebase (Postgres). `conn` is an open psycopg connection whose search_path is set to the uc5 schema."""

    def __init__(self, conn, schema: str, deal_capacity: dict | None = None):
        self.conn, self.schema = conn, schema
        self.deal_capacity = deal_capacity or {}      # event_id -> deal capacity (not stored in Lakebase)
        self._maps: dict[str, SeatMap] = {}
        cur = conn.cursor()
        cur.execute(f"SET search_path TO {schema}")
        conn.commit()

    # ---- reference data
    def _copy(self, table, cols, rows):
        cur = self.conn.cursor()
        if hasattr(cur, "copy"):
            with cur.copy(f"COPY {table} ({', '.join(cols)}) FROM STDIN") as cp:
                for r in rows:
                    cp.write_row(r)
        else:
            cur.executemany(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})", rows)

    def ensure_reference(self, venue: dict, configs: dict, seats: dict, events: list[dict]) -> list[str]:
        """Insert the venue, configurations, sections and seats that are not there yet; upsert the events. Returns the ids of events whose
        configuration or date changed.
        `configs` {configuration_id: name}; `seats` {configuration_id: seats frame with x, y, scores}."""
        cur = self.conn.cursor()
        cur.execute("INSERT INTO venue (venue_id, name, state) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                    (venue["venue_id"], venue["name"], venue["state"]))
        for cid, name in configs.items():
            cur.execute("INSERT INTO configuration (configuration_id, venue_id, name) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                        (cid, venue["venue_id"], name))
            df = seats[cid]
            for sec in dict.fromkeys(df["section"]):
                cur.execute("INSERT INTO section (configuration_id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING", (cid, sec))
            cur.execute("SELECT name, section_id FROM section WHERE configuration_id = %s", (cid,))
            sid = dict(cur.fetchall())
            cur.execute("SELECT seat_id FROM seat WHERE configuration_id = %s", (cid,))
            have = {r[0] for r in cur.fetchall()}      # additive: seats already there stay, missing ones are added, nothing is removed
            rows = [(r.seat_id, cid, sid[r.section], r.row, int(r.seat_number), float(r.x), float(r.y), bool(r.is_accessible),
                     bool(r.is_companion), float(r.view_score), float(r.distance_score)) for r in df.itertuples(index=False) if r.seat_id not in have]
            if rows:
                self._copy("seat", ["seat_id", "configuration_id", "section_id", "row_label", "seat_number", "x", "y",
                                    "is_accessible", "is_companion", "view_score", "distance_score"], rows)
        changed = []
        for e in events:
            cur.execute("SELECT configuration_id, event_date FROM event WHERE event_id = %s", (e["event_id"],))
            had = cur.fetchone()
            # an upsert: the event row follows the source tables. DO NOTHING left old configuration/date values in place after the data was
            # regenerated, so a version built from the current map was read back against the wrong seat map.
            cur.execute("INSERT INTO event (event_id, venue_id, configuration_id, category, event_date, on_sale_date, state) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (event_id) DO UPDATE SET venue_id = EXCLUDED.venue_id, "
                        "configuration_id = EXCLUDED.configuration_id, category = EXCLUDED.category, event_date = EXCLUDED.event_date, "
                        "on_sale_date = EXCLUDED.on_sale_date, state = EXCLUDED.state",
                        (e["event_id"], e["venue_id"], e["configuration_id"], e["category"], e["event_date"],
                         e["on_sale_date"], e["state"]))
            if had and (had[0] != e["configuration_id"] or str(had[1]) != str(e["event_date"])[:10]):
                changed.append(e["event_id"])
        self.conn.commit()
        return changed

    def seat_reference_gaps(self, event_id) -> list[tuple]:
        """[(version_no, seats missing from the event's configuration)] for every version of the event that holds a seat id the map lacks."""
        cur = self.conn.cursor()
        cur.execute("SELECT v.version_no, count(*) FROM manifest_seat ms JOIN manifest_version v ON v.version_id = ms.version_id "
                    "JOIN manifest mf ON mf.manifest_id = v.manifest_id JOIN event e ON e.event_id = mf.event_id "
                    "LEFT JOIN seat s ON s.seat_id = ms.seat_id AND s.configuration_id = e.configuration_id "
                    "WHERE mf.event_id = %s AND s.seat_id IS NULL GROUP BY v.version_no ORDER BY v.version_no", (event_id,))
        out = [(int(a), int(b)) for a, b in cur.fetchall()]
        self.conn.commit()
        return out

    def _seatmap(self, configuration_id) -> SeatMap:
        if configuration_id not in self._maps:
            cur = self.conn.cursor()
            cur.execute("SELECT s.seat_id, sec.name, s.row_label, s.seat_number, s.is_accessible, s.is_companion "
                        "FROM seat s JOIN section sec ON sec.section_id = s.section_id "
                        "WHERE s.configuration_id = %s ORDER BY s.seat_id", (configuration_id,))
            df = pd.DataFrame(cur.fetchall(), columns=["seat_id", "section", "row", "seat_number", "is_accessible", "is_companion"])
            self.conn.commit()
            self._maps[configuration_id] = SeatMap(configuration_id, df)
        return self._maps[configuration_id]

    # ---- versions
    def add_version(self, event_id, state: ManifestState, parent_version_id=None, status="draft", created_by="system", note=None):
        cur = self.conn.cursor()
        try:
            cur.execute("INSERT INTO manifest (event_id) VALUES (%s) ON CONFLICT (event_id) DO NOTHING", (event_id,))
            cur.execute("SELECT manifest_id FROM manifest WHERE event_id = %s", (event_id,))
            mid = cur.fetchone()[0]
            cur.execute("SELECT COALESCE(max(version_no), 0) + 1 FROM manifest_version WHERE manifest_id = %s", (mid,))
            no = cur.fetchone()[0]
            cur.execute("INSERT INTO manifest_version (manifest_id, version_no, parent_version_id, status, created_by, note) "
                        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING version_id", (mid, no, parent_version_id, status, created_by, note))
            vid = cur.fetchone()[0]
            m = state.seatmap
            pl = state.price_level
            rows = [(vid, m.seat_id[i], state.status[i], state.hold_party[i], state.kill_reason[i],
                     None if np.isnan(pl[i]) else int(pl[i]), state.kill_status[i], state.hold_release[i])
                    for i in range(m.n)]
            self._copy("manifest_seat", ["version_id", "seat_id", "status", "hold_party", "kill_reason", "price_level",
                                         "kill_status", "hold_release_date"], rows)
            counts = pd.Series(pl[~np.isnan(pl)]).astype(int).value_counts().to_dict()
            self._copy("price_level", ["version_id", "level_no", "face_price", "all_in_price", "max_price", "seats_at_price"],
                       [(vid, int(k), float(p), None, state.max_price, int(counts.get(int(k), 0)))
                        for k, p in sorted(state.level_prices.items())])
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return ManifestVersion(vid, no, event_id, parent_version_id, status, created_by, note, state.copy())

    def get(self, version_id) -> ManifestVersion:
        cur = self.conn.cursor()
        cur.execute("SELECT v.version_id, v.version_no, e.event_id, v.parent_version_id, v.status, v.created_by, v.note, "
                    "e.configuration_id, e.event_date FROM manifest_version v JOIN manifest mf ON mf.manifest_id = v.manifest_id "
                    "JOIN event e ON e.event_id = mf.event_id WHERE v.version_id = %s", (version_id,))
        row = cur.fetchone()
        if not row:
            raise KeyError(f"no version {version_id}")
        vid, no, eid, parent, status, by, note, cid, edate = row
        m = self._seatmap(cid)
        n = m.n
        st = ManifestState(eid, edate, m, np.full(n, "sellable", object), np.full(n, None, object), np.full(n, None, object),
                           np.full(n, None, object), np.full(n, None, object), np.full(n, np.nan), {}, 0,
                           self.deal_capacity.get(eid))
        cur.execute("SELECT seat_id, status, hold_party, kill_reason, price_level, kill_status, hold_release_date "
                    "FROM manifest_seat WHERE version_id = %s", (version_id,))
        for sid, s, party, reason, lvl, ks, rel in cur.fetchall():
            i = m.by_id[sid]
            st.status[i], st.hold_party[i], st.kill_reason[i], st.kill_status[i], st.hold_release[i] = s, party, reason, ks, rel
            st.price_level[i] = np.nan if lvl is None else lvl
        cur.execute("SELECT level_no, face_price, max_price FROM price_level WHERE version_id = %s ORDER BY level_no", (version_id,))
        for lvl, price, mx in cur.fetchall():
            st.level_prices[int(lvl)] = float(price)
            st.max_price = None if mx is None else float(mx)
        st.scale_levels = len(st.level_prices)
        self.conn.commit()
        return ManifestVersion(vid, no, eid, parent, status, by, note, st)

    def publish(self, version_id) -> ManifestVersion:
        cur = self.conn.cursor()
        cur.execute("UPDATE manifest_version SET status = 'published' WHERE version_id = %s AND status = 'draft'", (version_id,))
        if cur.rowcount != 1:
            self.conn.rollback()
            raise ValueError(f"version {version_id} is not a draft")
        self.conn.commit()
        return self.get(version_id)

    def versions(self, event_id) -> list[dict]:
        cur = self.conn.cursor()
        cur.execute("SELECT v.version_id, v.version_no, mf.event_id, v.parent_version_id, v.status, v.created_by, v.note "
                    "FROM manifest_version v JOIN manifest mf ON mf.manifest_id = v.manifest_id WHERE mf.event_id = %s "
                    "ORDER BY v.version_no", (event_id,))
        cols = ["version_id", "version_no", "event_id", "parent_version_id", "status", "created_by", "note"]
        out = [dict(zip(cols, r)) for r in cur.fetchall()]
        self.conn.commit()
        return out

    def version_seat_hash(self, version_id) -> str:
        """Hash of the seat ids a stored version holds (read straight from manifest_seat, so a stale map cannot break the read)."""
        cur = self.conn.cursor()
        cur.execute("SELECT seat_id FROM manifest_seat WHERE version_id = %s", (version_id,))
        ids = [r[0] for r in cur.fetchall()]
        self.conn.commit()
        return seat_map_hash(ids)

    def delete_unchanged_drafts(self, event_id, created_by) -> int:
        """Remove drafts this job made earlier that nobody built on (no child version, still a draft), so a re-run
        leaves one draft per event instead of piling up."""
        cur = self.conn.cursor()
        cur.execute("SELECT v.version_id FROM manifest_version v JOIN manifest mf ON mf.manifest_id = v.manifest_id "
                    "WHERE mf.event_id = %s AND v.status = 'draft' AND v.created_by = %s AND v.parent_version_id IS NULL "
                    "AND NOT EXISTS (SELECT 1 FROM manifest_version c WHERE c.parent_version_id = v.version_id)",
                    (event_id, created_by))
        ids = [r[0] for r in cur.fetchall()]
        for vid in ids:
            cur.execute("DELETE FROM manifest_seat WHERE version_id = %s", (vid,))
            cur.execute("DELETE FROM price_level WHERE version_id = %s", (vid,))
            cur.execute("DELETE FROM manifest_version WHERE version_id = %s", (vid,))
        self.conn.commit()
        return len(ids)
