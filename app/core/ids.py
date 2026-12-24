import uuid


def is_valid_id(v: str) -> bool:
    """Validate a UUID-formatted ID string."""
    try:
        uuid.UUID(str(v))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def valid_uuids(ids: list[str]) -> list[uuid.UUID]:
    """The ids that are real UUIDs; anything else is silently dropped."""
    return [uuid.UUID(i) for i in ids if is_valid_id(i)]
