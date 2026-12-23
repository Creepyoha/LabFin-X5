from datetime import datetime, timedelta, timezone

import pytest

from src.domain import DomainError
from src.services.rules import free_intervals, sort_order, validate_interval

START = datetime(2035, 1, 1, 10, tzinfo=timezone.utc)
NOW = START - timedelta(days=1)


@pytest.mark.parametrize("minutes", [15, 60, 480])
def test_valid_duration(minutes):
    validate_interval(START, START + timedelta(minutes=minutes), NOW)


@pytest.mark.parametrize("minutes", [-1, 0, 14, 481])
def test_invalid_duration(minutes):
    with pytest.raises(DomainError, match="Длительность"):
        validate_interval(START, START + timedelta(minutes=minutes), NOW)


def test_past():
    with pytest.raises(DomainError, match="прошлое"):
        validate_interval(START, START + timedelta(hours=1), START)


def test_quarter_hour():
    with pytest.raises(DomainError, match="кратно"):
        validate_interval(START + timedelta(minutes=1), START + timedelta(hours=1), NOW)


def test_naive():
    with pytest.raises(DomainError, match="часовой пояс"):
        validate_interval(START.replace(tzinfo=None), START + timedelta(hours=1), NOW)


def test_free_intervals_merge_and_clip():
    day = START.replace(hour=0)
    end = day + timedelta(days=1)
    occupied = [
        (day - timedelta(hours=1), day + timedelta(hours=1)),
        (START, START + timedelta(hours=1)),
        (START + timedelta(hours=1), START + timedelta(hours=2)),
        (end - timedelta(hours=1), end + timedelta(hours=1)),
    ]
    assert list(free_intervals(day, end, occupied)) == [
        (day + timedelta(hours=1), START),
        (START + timedelta(hours=2), end - timedelta(hours=1)),
    ]


def test_free_day():
    end = START + timedelta(days=1)
    assert list(free_intervals(START, end, [])) == [(START, end)]


@pytest.mark.parametrize(
    "value, expected",
    [("starts_at", ("starts_at", False)), ("-created_at", ("created_at", True))],
)
def test_sort(value, expected):
    assert sort_order(value) == expected


def test_invalid_sort():
    with pytest.raises(DomainError):
        sort_order("--starts_at")
