"""Проверки индивидуального расширения — очереди ожидания."""

import pytest

from .conftest import idem

pytestmark = pytest.mark.asyncio


async def test_waitlist_requires_occupied_slot(alice, resource, slot_payload):
    response = await alice.post("/waitlist", json=slot_payload(resource["id"]))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SLOT_NOT_TAKEN"


async def test_waitlist_accepts_occupied_slot(alice, resource, slot_payload):
    payload = slot_payload(resource["id"])
    booking = await alice.post("/bookings", json=payload, headers=idem())
    assert booking.status_code == 201
    response = await alice.post(
        "/waitlist",
        json={k: payload[k] for k in ("resource_id", "starts_at", "ends_at")},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "waiting"


async def test_duplicate_waitlist_entry_conflicts(alice, resource, slot_payload):
    payload = slot_payload(resource["id"])
    await alice.post("/bookings", json=payload, headers=idem())
    wait = {k: payload[k] for k in ("resource_id", "starts_at", "ends_at")}
    assert (await alice.post("/waitlist", json=wait)).status_code == 201
    second = await alice.post("/waitlist", json=wait)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "WAITLIST_DUPLICATE"


async def test_different_users_can_join_same_waitlist(
    alice, bob, resource, slot_payload
):
    payload = slot_payload(resource["id"])
    await alice.post("/bookings", json=payload, headers=idem())
    wait = {k: payload[k] for k in ("resource_id", "starts_at", "ends_at")}
    assert (await alice.post("/waitlist", json=wait)).status_code == 201
    assert (await bob.post("/waitlist", json=wait)).status_code == 201


async def test_waitlist_response_exposes_persisted_identifier(
    alice, resource, slot_payload
):
    payload = slot_payload(resource["id"])
    await alice.post("/bookings", json=payload, headers=idem())
    wait = {k: payload[k] for k in ("resource_id", "starts_at", "ends_at")}
    response = await alice.post("/waitlist", json=wait)
    assert response.status_code == 201
    assert response.json()["id"] > 0
    assert response.json()["status"] == "waiting"


async def test_cancellation_promotes_fifo(alice, bob, admin, resource, slot_payload):
    payload = slot_payload(resource["id"])
    booking = await alice.post("/bookings", json=payload, headers=idem())
    assert booking.status_code == 201
    assert (await bob.post("/waitlist", json=payload)).status_code == 201
    assert (await admin.post("/waitlist", json=payload)).status_code == 201
    assert (
        await alice.post(f"/bookings/{booking.json()['id']}/cancel")
    ).status_code == 200
    params = {"resource_id": resource["id"], "status": "pending"}
    first = (await bob.get("/bookings", params=params)).json()["data"]
    assert len(first) == 1
    assert not (await admin.get("/bookings", params=params)).json()["data"]
    assert (await bob.post(f"/bookings/{first[0]['id']}/cancel")).status_code == 200
    assert len((await admin.get("/bookings", params=params)).json()["data"]) == 1


async def test_waitlist_missing_resource(alice, slot_payload):
    response = await alice.post("/waitlist", json=slot_payload(99999999))
    assert response.status_code == 404


async def test_waitlist_invalid_interval(alice, resource, slot_payload):
    payload = slot_payload(resource["id"])
    payload["ends_at"] = payload["starts_at"]
    assert (await alice.post("/waitlist", json=payload)).status_code == 422
