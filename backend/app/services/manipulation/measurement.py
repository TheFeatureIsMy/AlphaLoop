"""Which figures in a manipulation snapshot an upstream actually published."""
from __future__ import annotations


def is_measured(snapshot: dict, key: str) -> bool:
    """False when the producer marked `key` as unmeasured in this snapshot.

    A snapshot without the marker (mocks, older producers) counts as fully measured, so their
    numeric defaults keep the meaning they always had.
    """
    unmeasured = snapshot.get("unmeasured")
    return not (isinstance(unmeasured, (list, tuple)) and key in unmeasured)


def all_measured(snapshots: list[dict], key: str) -> bool:
    return all(is_measured(s, key) for s in snapshots)


def measured_values(snapshots: list[dict], key: str) -> list[float]:
    """Values a producer actually published for `key`, in the order the snapshots arrive.

    A row that never carried the field, or that the producer marked unmeasured, is skipped, so a
    statistic over the result is computed from real observations instead of placeholder zeros.
    """
    values: list[float] = []
    for snapshot in snapshots:
        if key not in snapshot or not is_measured(snapshot, key):
            continue
        try:
            values.append(float(snapshot[key]))
        except (TypeError, ValueError):
            continue
    return values


def latest_measured(snapshots: list[dict], *keys: str) -> dict | None:
    """The most recent snapshot that published every key in `keys`, or None."""
    for snapshot in reversed(snapshots):
        if all(key in snapshot and is_measured(snapshot, key) for key in keys):
            return snapshot
    return None
