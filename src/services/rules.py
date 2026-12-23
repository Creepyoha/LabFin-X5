from datetime import datetime, timedelta, timezone

from src.domain import DomainError


def validate_interval(start, end, now=None):
    if start.utcoffset() is None or end.utcoffset() is None:
        raise DomainError("VALIDATION_ERROR", "Укажите часовой пояс", "starts_at")
    duration = end - start
    if not timedelta(minutes=15) <= duration <= timedelta(hours=8):
        raise DomainError(
            "VALIDATION_ERROR", "Длительность от 15 минут до 8 часов", "ends_at"
        )
    if start.minute % 15 or start.second or start.microsecond:
        raise DomainError("VALIDATION_ERROR", "Начало кратно 15 минутам", "starts_at")
    if start <= (now or datetime.now(timezone.utc)):
        raise DomainError("VALIDATION_ERROR", "Нельзя бронировать прошлое", "starts_at")


def free_intervals(start, end, occupied):
    """Complement of sorted, possibly overlapping half-open intervals."""
    cursor = start
    for busy_start, busy_end in sorted(occupied):
        if busy_end <= cursor or busy_start >= end:
            continue
        if busy_start > cursor:
            yield cursor, min(busy_start, end)
        cursor = max(cursor, min(busy_end, end))
    if cursor < end:
        yield cursor, end


def sort_order(value):
    field = value[1:] if value.startswith("-") else value
    if field not in {"starts_at", "created_at"}:
        raise DomainError("INVALID_REQUEST", "Недопустимое поле сортировки")
    return field, value.startswith("-")
