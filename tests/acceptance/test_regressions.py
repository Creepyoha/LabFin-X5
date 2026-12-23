"""Regression tests for contract omissions and write races."""

import asyncio
from datetime import datetime, time, timedelta, timezone

import pytest

from .conftest import assert_error_shape, idem, next_working_day, slot

pytestmark = pytest.mark.asyncio


async def test_resource_location_get_and_active_filter(admin, alice):
    created = await admin.post(
        "/resources", json={"name": "Inactive", "capacity": 3, "is_active": False}
    )
    assert created.status_code == 201
    rid = created.json()["id"]
    assert created.headers["Location"] == f"/api/v1/resources/{rid}"
    assert (await alice.get(f"/resources/{rid}")).json() == created.json()
    missing = await alice.get("/resources/99999999")
    assert missing.status_code == 404
    assert_error_shape(missing.json(), "NOT_FOUND")
    page = (
        await alice.get("/resources", params={"is_active": False, "limit": 100})
    ).json()
    assert all(not row["is_active"] for row in page["data"])
    assert page["pagination"]["total"] >= 1


async def test_booking_range_and_descending_sort(alice, resource):
    for hour in (10, 11, 12):
        result = await alice.post(
            "/bookings", json=slot(resource["id"], hour=hour), headers=idem()
        )
        assert result.status_code == 201
    params = {
        "resource_id": resource["id"],
        "from": slot(resource["id"], hour=10)["starts_at"],
        "to": slot(resource["id"], hour=12)["starts_at"],
        "sort": "-starts_at",
    }
    response = await alice.get("/bookings", params=params)
    assert response.status_code == 200
    rows = response.json()["data"]
    assert len(rows) == 2
    assert datetime.fromisoformat(rows[0]["starts_at"]) > datetime.fromisoformat(
        rows[1]["starts_at"]
    )


async def test_availability_is_complement_of_whole_day(alice, resource):
    day = next_working_day()
    response = await alice.post(
        "/bookings", json=slot(resource["id"], day=day), headers=idem()
    )
    assert response.status_code == 201
    data = (
        await alice.get(
            f"/resources/{resource['id']}/availability",
            params={"date": day.isoformat()},
        )
    ).json()
    slots = [
        (datetime.fromisoformat(s["starts_at"]), datetime.fromisoformat(s["ends_at"]))
        for s in data["slots"]
    ]
    midnight = datetime.combine(day, time.min, tzinfo=timezone.utc)
    assert slots == [
        (midnight, datetime.fromisoformat(response.json()["starts_at"])),
        (
            datetime.fromisoformat(response.json()["ends_at"]),
            midnight + timedelta(days=1),
        ),
    ]


async def test_concurrent_same_key(alice, booking_payload):
    key = idem()
    results = await asyncio.gather(
        *[alice.post("/bookings", json=booking_payload, headers=key) for _ in range(5)]
    )
    assert all(r.status_code == 201 for r in results)
    assert len({r.json()["id"] for r in results}) == 1
    assert all(r.json() == results[0].json() for r in results)


async def test_idempotent_response_after_cancel(alice, booking_payload):
    key = idem()
    first = await alice.post("/bookings", json=booking_payload, headers=key)
    assert first.status_code == 201
    assert (
        await alice.post(f"/bookings/{first.json()['id']}/cancel")
    ).status_code == 200
    replay = await alice.post("/bookings", json=booking_payload, headers=key)
    assert replay.status_code == 201
    assert first.json() == replay.json()


async def test_concurrent_limit(alice, resource):
    results = await asyncio.gather(
        *[
            alice.post(
                "/bookings", json=slot(resource["id"], hour=hour), headers=idem()
            )
            for hour in range(8, 15)
        ]
    )
    assert [r.status_code for r in results].count(201) == 5
    conflicts = [r for r in results if r.status_code != 201]
    assert len(conflicts) == 2
    for response in conflicts:
        assert response.status_code == 409
        assert_error_shape(response.json(), "BOOKING_LIMIT_REACHED")


async def test_admin_cannot_read_other_booking(admin, alice, booking_payload):
    first = await alice.post("/bookings", json=booking_payload, headers=idem())
    assert first.status_code == 201
    assert (await admin.get(f"/bookings/{first.json()['id']}")).status_code == 403
