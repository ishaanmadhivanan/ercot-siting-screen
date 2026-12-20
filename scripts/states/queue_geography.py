"""Conservative crosswalk for Berkeley Lab state builds against current Census IDs."""


def queue_county(raw: str, state: str, valid: set[str], by_name: str | None) -> str | None:
    raw = raw.strip()
    if raw in valid:
        return raw
    # 2015 rename without a boundary change (Census TIGER/Line 2020, p. 14).
    if state == "46" and raw == "46113":
        return "46102" if "46102" in valid else None
    # An old CT county can span multiple planning regions. A county label,
    # POI name, or an out-of-state code cannot establish a current location.
    if state == "09" or raw:
        return None
    return by_name if by_name in valid else None
