"""Stale manifest versions: when an event's current seat map hash differs from its latest stored version's, add a new baseline version
built from the current map. Versions are never deleted or edited; the old ones stay as history."""
from uc5_venue_studio.manifest.store import seat_map_hash


def is_stale(store, event_id: str, state) -> bool:
    vs = store.versions(event_id)
    return bool(vs) and store.version_seat_hash(vs[-1]["version_id"]) != seat_map_hash(state.seatmap.seat_id)


def rebuild_if_stale(store, event_id: str, state, created_by: str):
    """The new baseline ManifestVersion when the latest version's seat map differs from `state`'s, else None."""
    if not is_stale(store, event_id, state):
        return None
    latest = store.versions(event_id)[-1]
    return store.add_version(event_id, state, status="draft", created_by=created_by,
                             note=f"baseline rebuilt: seat map changed since version {latest['version_no']}")
