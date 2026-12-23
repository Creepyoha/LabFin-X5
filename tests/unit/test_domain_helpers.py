from datetime import date

import httpx
import pytest

from src.calendar import ProductionCalendar
from src.services.booking import body_hash


def test_hash_ignores_key_order():
    assert body_hash({"a": 1, "b": 2}) == body_hash({"b": 2, "a": 1})


def test_hash_changes_with_body():
    assert body_hash({"a": 1}) != body_hash({"a": 2})


@pytest.mark.asyncio
async def test_calendar_cache():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, text="0")

    calendar = ProductionCalendar(httpx.MockTransport(handler))
    try:
        assert await calendar.is_working_day(date(2035, 1, 1)) == (True, False)
        assert await calendar.is_working_day(date(2035, 1, 1)) == (True, False)
        assert len(calls) == 1
    finally:
        await calendar.close()


@pytest.mark.asyncio
async def test_calendar_4xx_does_not_retry():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(404)

    calendar = ProductionCalendar(httpx.MockTransport(handler))
    try:
        assert await calendar.is_working_day(date(2035, 1, 1)) == (True, True)
        assert len(calls) == 1
    finally:
        await calendar.close()


@pytest.mark.asyncio
async def test_calendar_5xx_retries():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500 if len(calls) < 3 else 200, text="0")

    calendar = ProductionCalendar(httpx.MockTransport(handler))
    try:
        assert await calendar.is_working_day(date(2035, 1, 1)) == (True, False)
        assert len(calls) == 3
    finally:
        await calendar.close()
