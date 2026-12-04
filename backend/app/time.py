from datetime import datetime, timezone


def as_utc(value: datetime) -> datetime:
    """SQLite's naive values represent UTC, as do all application writes."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
