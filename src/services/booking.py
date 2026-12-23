import hashlib
import json
from datetime import datetime, time, timedelta, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from src.domain import DomainError
from src.models import Booking, Idempotency, Resource, WaitlistEntry
from src.repositories.store import Store
from src.services.rules import free_intervals, sort_order, validate_interval


def fields(obj, names):
    return {name: getattr(obj, name) for name in names.split()}


def as_resource(obj):
    return fields(obj, "id name capacity is_active created_at")


def as_booking(obj):
    return fields(
        obj,
        "id resource_id user_id starts_at ends_at status comment "
        "created_at calendar_data_stale",
    )


def as_waiter(obj):
    return fields(obj, "id resource_id starts_at ends_at status booking_id")


def page(rows, total, limit, offset, mapper):
    return {
        "data": [mapper(row) for row in rows],
        "pagination": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(rows) < total,
        },
    }


def body_hash(payload):
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode()
    ).hexdigest()


def constraint_name(error):
    # asyncpg exposes the original PostgreSQL exception as __cause__.
    original = error.orig
    return getattr(original, "constraint_name", None) or getattr(
        original.__cause__, "constraint_name", None
    )


class BookingService:
    def __init__(self, sessions, calendar):
        self.sessions = sessions
        self.calendar = calendar

    async def require_resource(self, repo, rid, active=False):
        resource = await repo.resource(rid)
        if resource is None:
            raise DomainError("NOT_FOUND", "Переговорка не найдена")
        if active and not resource.is_active:
            raise DomainError("RESOURCE_INACTIVE", "Переговорка неактивна")
        return resource

    async def create_resource(self, user, payload):
        if user.role != "admin":
            raise DomainError("FORBIDDEN", "Создание доступно администратору")
        async with self.sessions.begin() as session:
            repo = Store(session)
            return as_resource(await repo.add(Resource(**payload)))

    async def get_resource(self, rid):
        async with self.sessions() as session:
            return as_resource(await self.require_resource(Store(session), rid))

    async def list_resources(self, active, limit, offset):
        limit = min(limit, 100)
        async with self.sessions() as session:
            rows, total = await Store(session).resources(active, limit, offset)
            return page(rows, total, limit, offset, as_resource)

    async def create_booking(self, user, payload, key):
        try:
            key = str(UUID(key))
        except ValueError as exc:
            raise DomainError(
                "INVALID_REQUEST", "Idempotency-Key должен быть UUID"
            ) from exc
        digest = body_hash(payload)
        try:
            async with self.sessions.begin() as session:
                repo = Store(session)
                await repo.lock_writes()
                prior = await repo.idempotency(user.id, key)
                if prior:
                    if prior.body_hash != digest:
                        raise DomainError(
                            "IDEMPOTENCY_MISMATCH", "Ключ использован с другим телом"
                        )
                    return prior.response_body or as_booking(
                        await repo.booking(prior.booking_id)
                    )
                start, end = payload["starts_at"], payload["ends_at"]
                validate_interval(start, end)
                resource = await self.require_resource(
                    repo, payload["resource_id"], active=True
                )
                if await repo.overlaps(resource.id, start, end):
                    raise DomainError("SLOT_TAKEN", "Это время уже занято")
                if await repo.active_count(user.id) >= 5:
                    raise DomainError(
                        "BOOKING_LIMIT_REACHED", "Достигнут лимит активных броней"
                    )
                working, stale = await self.calendar.is_working_day(start.date())
                if not working:
                    raise DomainError(
                        "NON_WORKING_DAY", "Дата не является рабочим днём", "starts_at"
                    )
                booking = await repo.add(
                    Booking(
                        **payload,
                        user_id=user.id,
                        status="pending",
                        calendar_data_stale=stale,
                    )
                )
                result = as_booking(booking)
                await repo.add(
                    Idempotency(
                        user_id=user.id,
                        key=key,
                        body_hash=digest,
                        booking_id=booking.id,
                        response_body=json.loads(json.dumps(result, default=str)),
                    )
                )
                return result
        except IntegrityError as exc:
            if constraint_name(exc) == "ex_bookings_no_overlap":
                raise DomainError("SLOT_TAKEN", "Это время уже занято") from exc
            raise

    async def owned_booking(self, repo, user, bid):
        booking = await repo.booking(bid)
        if booking is None:
            raise DomainError("NOT_FOUND", "Бронь не найдена")
        if booking.user_id != user.id:
            raise DomainError("FORBIDDEN", "Нет доступа к этой брони")
        return booking

    async def get_booking(self, user, bid):
        async with self.sessions() as session:
            return as_booking(await self.owned_booking(Store(session), user, bid))

    async def list_bookings(self, user, rid, state, start, end, sort, limit, offset):
        field, descending = sort_order(sort)
        for value in (start, end):
            if value is not None and value.utcoffset() is None:
                raise DomainError("VALIDATION_ERROR", "Укажите часовой пояс", "from/to")
        if start is not None and end is not None and start >= end:
            raise DomainError("VALIDATION_ERROR", "from должен быть меньше to", "to")
        limit = min(limit, 100)
        async with self.sessions() as session:
            rows, total = await Store(session).bookings(
                user.id, rid, state, start, end, field, descending, limit, offset
            )
            return page(rows, total, limit, offset, as_booking)

    async def availability(self, rid, day):
        start = datetime.combine(day, time.min, tzinfo=timezone.utc)
        end = start + timedelta(days=1)
        async with self.sessions() as session:
            repo = Store(session)
            await self.require_resource(repo, rid)
            rows = await repo.busy(rid, start, end)
            slots = [
                {"starts_at": a, "ends_at": b}
                for a, b in free_intervals(
                    start, end, [(row.starts_at, row.ends_at) for row in rows]
                )
            ]
            return {"resource_id": rid, "date": day, "slots": slots}

    async def transition(self, user, bid, target):
        async with self.sessions.begin() as session:
            repo = Store(session)
            await repo.lock_writes()
            booking = await self.owned_booking(repo, user, bid)
            allowed = booking.status == "pending" or (
                booking.status == "confirmed" and target == "cancelled"
            )
            if not allowed:
                raise DomainError("INVALID_STATE", "Недопустимый переход статуса")
            booking.status = target
            await repo.flush()
            if target == "cancelled":
                await self.promote(repo, booking)
            return as_booking(booking)

    async def join_waitlist(self, user, rid, start, end):
        validate_interval(start, end)
        async with self.sessions.begin() as session:
            repo = Store(session)
            await repo.lock_writes()
            await self.require_resource(repo, rid, active=True)
            if await repo.duplicate_waiter(user.id, rid, start, end):
                raise DomainError("WAITLIST_DUPLICATE", "Вы уже стоите в очереди")
            if not await repo.overlaps(rid, start, end):
                raise DomainError("SLOT_NOT_TAKEN", "Слот свободен")
            working, stale = await self.calendar.is_working_day(start.date())
            if not working:
                raise DomainError(
                    "NON_WORKING_DAY", "Дата не является рабочим днём", "starts_at"
                )
            entry = await repo.add(
                WaitlistEntry(
                    resource_id=rid,
                    user_id=user.id,
                    starts_at=start,
                    ends_at=end,
                    calendar_data_stale=stale,
                    status="waiting",
                )
            )
            return as_waiter(entry)

    async def promote(self, repo, released):
        if not released.resource.is_active:
            return
        for waiter in await repo.waiters(
            released.resource_id, released.starts_at, released.ends_at
        ):
            if waiter.starts_at <= datetime.now(timezone.utc):
                waiter.status = "cancelled"
                continue
            if await repo.active_count(waiter.user_id) >= 5:
                continue
            if await repo.overlaps(
                waiter.resource_id, waiter.starts_at, waiter.ends_at
            ):
                continue
            booking = await repo.add(
                Booking(
                    resource_id=waiter.resource_id,
                    user_id=waiter.user_id,
                    starts_at=waiter.starts_at,
                    ends_at=waiter.ends_at,
                    status="pending",
                    calendar_data_stale=waiter.calendar_data_stale,
                )
            )
            waiter.status = "fulfilled"
            waiter.booking_id = booking.id
            await repo.flush()

    async def expire_pending(self):
        async with self.sessions.begin() as session:
            repo = Store(session)
            await repo.lock_writes()
            for booking in await repo.expired(datetime.now(timezone.utc)):
                booking.status = "cancelled"
                await repo.flush()
                await self.promote(repo, booking)
