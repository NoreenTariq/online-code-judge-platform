from datetime import datetime, timedelta, timezone


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_effective_end_time(
    started_at: datetime,
    duration_minutes: int,
    test_end_time: datetime,
) -> datetime:
    s = ensure_utc(started_at)
    e = ensure_utc(test_end_time)
    personal_end = s + timedelta(minutes=duration_minutes)
    return min(e, personal_end)


def remaining_seconds(effective_end_time: datetime, now: datetime | None = None) -> int:
    current = ensure_utc(now or datetime.now(timezone.utc))
    end = ensure_utc(effective_end_time)
    diff = int((end - current).total_seconds())
    return max(0, diff)


def is_time_expired(effective_end_time: datetime, now: datetime | None = None, grace_seconds: int = 0) -> bool:
    current = ensure_utc(now or datetime.now(timezone.utc))
    end = ensure_utc(effective_end_time) + timedelta(seconds=grace_seconds)
    return current >= end
