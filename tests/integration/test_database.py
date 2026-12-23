"""Database-only checks; run against a dedicated migrated test PostgreSQL."""

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.db import SessionLocal, engine
from src.models import Booking, Resource, User
from src.services.auth import AuthService
from src.services.booking import BookingService, constraint_name

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.environ.get("RUN_DATABASE_TESTS") != "1",
        reason="Requires dedicated PostgreSQL; set RUN_DATABASE_TESTS=1",
    ),
]


class WorkingCalendar:
    async def is_working_day(self, day):
        return True, False


@pytest_asyncio.fixture
async def data():
    await AuthService(SessionLocal).seed()
    async with SessionLocal.begin() as session:
        alice = await session.scalar(select(User).where(User.username == "alice"))
        bob = await session.scalar(select(User).where(User.username == "bob"))
        resource = Resource(name=f"DB-test-{uuid4()}", capacity=5)
        session.add(resource)
        await session.flush()
        start = (datetime.now(timezone.utc) + timedelta(days=14)).replace(
            hour=10, minute=0, second=0, microsecond=0
        )
        payload = {
            "resource_id": resource.id,
            "starts_at": start,
            "ends_at": start + timedelta(hours=1),
        }
    yield alice, bob, payload
    await engine.dispose()


async def test_database_exclusion_without_service(data):
    alice, bob, payload = data
    async with SessionLocal.begin() as session:
        first = Booking(**payload, user_id=alice.id, status="confirmed")
        session.add(first)
    with pytest.raises(IntegrityError) as error:
        async with SessionLocal.begin() as session:
            session.add(Booking(**payload, user_id=bob.id, status="pending"))
    assert constraint_name(error.value) == "ex_bookings_no_overlap"
    async with SessionLocal.begin() as session:
        first = await session.get(Booking, first.id)
        first.status = "cancelled"


async def test_expiry_assigns_waiting_user(data):
    alice, bob, payload = data
    service = BookingService(SessionLocal, WorkingCalendar())
    first = await service.create_booking(alice, payload, str(uuid4()))
    waiter = await service.join_waitlist(
        bob, payload["resource_id"], payload["starts_at"], payload["ends_at"]
    )
    assert waiter["status"] == "waiting"
    async with SessionLocal.begin() as session:
        booking = await session.get(Booking, first["id"])
        booking.created_at = datetime.now(timezone.utc) - timedelta(minutes=16)
    await service.expire_pending()
    assert (await service.get_booking(alice, first["id"]))["status"] == "cancelled"
    result = await service.list_bookings(
        bob, payload["resource_id"], "pending", None, None, "starts_at", 20, 0
    )
    assert result["pagination"]["total"] == 1
    await service.transition(bob, result["data"][0]["id"], "cancelled")
