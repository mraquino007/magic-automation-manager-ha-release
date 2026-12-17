"""Validation and pure context mapping decisions."""

Key = tuple[str, int, int]
Links = dict[str, Key]


def normalize_uuid(value: object) -> str:
    """Normalize an exact hyphenated iBeacon UUID without altering its syntax."""
    if not isinstance(value, str):
        raise ValueError("Expected a UUID string")
    groups = value.split("-")
    if tuple(map(len, groups)) != (8, 4, 4, 4, 12) or any(
        char not in "0123456789abcdefABCDEF" for group in groups for char in group
    ):
        raise ValueError("Invalid beacon UUID")
    return value.lower()


def validate_number(value: object) -> int:
    """Accept only integers in the unsigned 16-bit range."""
    if type(value) is not int or not 0 <= value <= 65535:
        raise ValueError("Expected an integer from 0 through 65535")
    return value


def identity(beacon: object) -> tuple[str, int, int]:
    """Build the canonical identity from exactly three validated fields."""
    if not isinstance(beacon, dict) or set(beacon) != {"uuid", "major", "minor"}:
        raise ValueError("Expected uuid, major and minor")
    return (
        normalize_uuid(beacon["uuid"]),
        validate_number(beacon["major"]),
        validate_number(beacon["minor"]),
    )


def has_conflict(by_area: dict[str, tuple[str, int, int]], area_id: str, key: tuple[str, int, int]) -> bool:
    for area, stored_key in by_area.items():
        if area != area_id and stored_key == key:
            return True
    return False


def resolve_area(area_ids: set[str], area_id: str) -> str:
    if area_id in area_ids:
        return area_id
    else:
        raise ValueError("area_not_found")


def plan_add(by_area: Links, area_id: str, key: Key) -> Links:
    if area_id in by_area:
        existing_key = by_area[area_id]
        if existing_key == key:
            raise ValueError("already_assigned")
        else:
            raise ValueError("area_occupied")

    if has_conflict(by_area, area_id, key):
        raise ValueError("beacon_in_use")

    new_by_area = by_area.copy()
    new_by_area[area_id] = key
    return new_by_area


def plan_replace(by_area: Links, area_id: str, key: Key) -> Links:
    if area_id not in by_area:
        raise ValueError("not_assigned")

    if by_area[area_id] == key:
        raise ValueError("already_assigned")

    if has_conflict(by_area, area_id, key):
        raise ValueError("beacon_in_use")

    updated_by_area = by_area.copy()
    updated_by_area[area_id] = key

    return updated_by_area


def plan_remove(by_area: Links, area_id: str) -> Links:
    if area_id not in by_area:
        raise ValueError("not_assigned")

    updated_by_area = by_area.copy()
    del updated_by_area[area_id]

    return updated_by_area


def context_diagnostics(area_ids: set[str], by_area: dict) -> dict[str, int]:
    if area_ids is None or by_area is None:
        raise ValueError("unavailable")

    assigned = 0
    free = 0
    pending = 0

    for area_id in area_ids:
        if area_id in by_area:
            assigned += 1
        else:
            free += 1

    for key in by_area:
        if key not in area_ids:
            pending += 1

    return {"assigned": assigned, "free": free, "pending": pending}
