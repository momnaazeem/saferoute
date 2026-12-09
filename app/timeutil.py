from datetime import datetime, timezone


def utcnow() -> datetime:
    """Naive UTC now (matches the naive datetimes stored in SQLite)
    without triggering datetime.utcnow()'s deprecation warning."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
