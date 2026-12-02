"""When a stated annual pay range clears a pay floor, and the card note for it.

Owner ruling Dec 2 2026 ("range"): a job passes a floor when the top of its
stated range reaches it. A $174k-$222k posting passes a $200k floor even
though its midpoint ($198k) sits under it, and the card says "$200k near top
of range" so the seeker knows the number is a negotiation, not a given.

Pure: numbers in, bool or text out. Annualizing, currency, estimate and
per-session exemptions belong to the callers (pipeline and SQL filter).
"""

from __future__ import annotations


def range_reaches_floor(lo: float | None, hi: float | None, floor: float) -> bool:
    """True when stated annual pay can reach ``floor``.

    Both ends stated: the top decides. One end stated: that end decides, so a
    max-only posting under the floor still drops. Nothing stated: kept, since
    "no pay stated" is not "below the floor".
    """
    if hi is not None:
        return hi >= floor
    if lo is not None:
        return lo >= floor
    return True


def pay_floor_note(lo: float | None, hi: float | None, floor: float | None) -> str:
    """"$200k near top of range" when the floor sits above the midpoint of a
    fully stated range it still reaches; "" otherwise."""
    if floor is None or lo is None or hi is None:
        return ""
    if not (lo + hi) / 2 < floor <= hi:
        return ""
    return f"${round(floor / 1000):,}k near top of range"
