from datetime import timedelta

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload

from src.models import Booking, Idempotency, Resource, User, WaitlistEntry

ACTIVE = ("pending", "confirmed")


class Store:
    """All database access; transaction ownership belongs to the service."""

    def __init__(self, session):
        self.session = session

    async def lock_writes(self):
        # Shared by API mutations and the expiry worker, across processes.
        await self.session.execute(text("SELECT pg_advisory_xact_lock(84712061)"))

    async def add(self, obj):
        self.session.add(obj)
        await self.session.flush()
        await self.session.refresh(obj)
        return obj

    async def flush(self):
        await self.session.flush()

    async def seed_user(self, username, password_hash, role):
        await self.session.execute(
            insert(User)
            .values(username=username, password_hash=password_hash, role=role)
            .on_conflict_do_nothing(index_elements=[User.username])
        )

    async def user_by_name(self, username):
        return await self.session.scalar(select(User).where(User.username == username))

    async def user(self, user_id):
        return await self.session.get(User, user_id)

    async def resource(self, resource_id):
        return await self.session.get(Resource, resource_id)

    async def booking(self, booking_id):
        return await self.session.get(
            Booking, booking_id, options=[selectinload(Booking.resource)]
        )

    async def idempotency(self, user_id, key):
        return await self.session.scalar(
            select(Idempotency).where(
                Idempotency.user_id == user_id, Idempotency.key == key
            )
        )

    async def active_count(self, user_id):
        return await self.session.scalar(
            select(func.count())
            .select_from(Booking)
            .where(Booking.user_id == user_id, Booking.status.in_(ACTIVE))
        )

    def busy_query(self, resource_id, start, end):
        return select(Booking).where(
            Booking.resource_id == resource_id,
            Booking.status.in_(ACTIVE),
            Booking.starts_at < end,
            Booking.ends_at > start,
        )

    async def busy(self, resource_id, start, end):
        return (
            await self.session.scalars(
                self.busy_query(resource_id, start, end).order_by(Booking.starts_at)
            )
        ).all()

    async def overlaps(self, resource_id, start, end):
        return (
            await self.session.scalar(self.busy_query(resource_id, start, end).limit(1))
            is not None
        )

    async def page(self, query, ordering, limit, offset):
        total = await self.session.scalar(
            select(func.count()).select_from(query.subquery())
        )
        rows = (
            await self.session.scalars(
                query.order_by(*ordering).limit(limit).offset(offset)
            )
        ).all()
        return rows, total

    async def resources(self, active, limit, offset):
        query = select(Resource)
        if active is not None:
            query = query.where(Resource.is_active == active)
        return await self.page(query, [Resource.id], limit, offset)

    async def bookings(
        self, user_id, resource_id, state, start, end, sort, descending, limit, offset
    ):
        query = select(Booking).where(Booking.user_id == user_id)
        if resource_id is not None:
            query = query.where(Booking.resource_id == resource_id)
        if state is not None:
            query = query.where(Booking.status == state)
        if start is not None:
            query = query.where(Booking.starts_at >= start)
        if end is not None:
            query = query.where(Booking.starts_at < end)
        column = {"starts_at": Booking.starts_at, "created_at": Booking.created_at}[
            sort
        ]
        order = column.desc() if descending else column.asc()
        return await self.page(query, [order, Booking.id], limit, offset)

    async def duplicate_waiter(self, user_id, rid, start, end):
        return await self.session.scalar(
            select(WaitlistEntry).where(
                WaitlistEntry.user_id == user_id,
                WaitlistEntry.resource_id == rid,
                WaitlistEntry.starts_at == start,
                WaitlistEntry.ends_at == end,
                WaitlistEntry.status == "waiting",
            )
        )

    async def waiters(self, rid, start, end):
        return (
            await self.session.scalars(
                select(WaitlistEntry)
                .where(
                    WaitlistEntry.resource_id == rid,
                    WaitlistEntry.status == "waiting",
                    WaitlistEntry.starts_at < end,
                    WaitlistEntry.ends_at > start,
                )
                .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
            )
        ).all()

    async def expired(self, now):
        return (
            await self.session.scalars(
                select(Booking)
                .options(selectinload(Booking.resource))
                .where(
                    Booking.status == "pending",
                    Booking.created_at <= now - timedelta(minutes=15),
                )
                .order_by(Booking.id)
            )
        ).all()
