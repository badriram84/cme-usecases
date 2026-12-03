"""Reference integrity of stored manifest versions: every seat id of every version must exist in the seat map loaded for that event."""


def seat_reference_violations(store, event_ids) -> list[tuple]:
    """[(event_id, version_no, seats_missing_from_the_map)] over all versions of the given events; empty = intact."""
    return [(e, no, n) for e in event_ids for no, n in store.seat_reference_gaps(e)]
