from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Response
from pydantic import BaseModel, Field

from src.routers.dependencies import auth_service, booking_service, current_user

router = APIRouter(prefix="/api/v1")


class TokenIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class ResourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    capacity: int = Field(ge=1, le=500)
    is_active: bool = True


class WaitlistIn(BaseModel):
    resource_id: int = Field(gt=0)
    starts_at: datetime
    ends_at: datetime


class BookingIn(WaitlistIn):
    comment: str | None = Field(default=None, max_length=500)


class ResourceOut(ResourceIn):
    id: int
    created_at: datetime


class BookingOut(BookingIn):
    id: int
    user_id: int
    status: Literal["pending", "confirmed", "cancelled"]
    created_at: datetime
    calendar_data_stale: bool


class WaitlistOut(WaitlistIn):
    id: int
    status: Literal["waiting", "fulfilled", "cancelled"]
    booking_id: int | None


@router.post("/auth/token")
async def token(data: TokenIn, auth=Depends(auth_service)):
    return await auth.login(data.username, data.password)


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.post("/resources", status_code=201, response_model=ResourceOut)
async def create_resource(
    data: ResourceIn,
    response: Response,
    user=Depends(current_user),
    service=Depends(booking_service),
):
    result = await service.create_resource(user, data.model_dump())
    response.headers["Location"] = f"/api/v1/resources/{result['id']}"
    return result


@router.get("/resources")
async def resources(
    limit: int = Query(20, ge=1),
    offset: int = Query(0, ge=0),
    is_active: bool | None = None,
    user=Depends(current_user),
    service=Depends(booking_service),
):
    return await service.list_resources(is_active, limit, offset)


@router.get("/resources/{resource_id}", response_model=ResourceOut)
async def resource(
    resource_id: int = Path(gt=0),
    user=Depends(current_user),
    service=Depends(booking_service),
):
    return await service.get_resource(resource_id)


@router.get("/resources/{resource_id}/availability")
async def availability(
    resource_id: int = Path(gt=0),
    day: date = Query(alias="date"),
    user=Depends(current_user),
    service=Depends(booking_service),
):
    return await service.availability(resource_id, day)


@router.post("/bookings", status_code=201, response_model=BookingOut)
async def create_booking(
    data: BookingIn,
    response: Response,
    key: str = Header(alias="Idempotency-Key"),
    user=Depends(current_user),
    service=Depends(booking_service),
):
    result = await service.create_booking(user, data.model_dump(), key)
    response.headers["Location"] = f"/api/v1/bookings/{result['id']}"
    return result


@router.get("/bookings")
async def bookings(
    resource_id: int | None = None,
    status: Literal["pending", "confirmed", "cancelled"] | None = None,
    start: datetime | None = Query(None, alias="from"),
    end: datetime | None = Query(None, alias="to"),
    limit: int = Query(20, ge=1),
    offset: int = Query(0, ge=0),
    sort: str = "starts_at",
    user=Depends(current_user),
    service=Depends(booking_service),
):
    return await service.list_bookings(
        user, resource_id, status, start, end, sort, limit, offset
    )


@router.get("/bookings/{booking_id}", response_model=BookingOut)
async def booking(
    booking_id: int = Path(gt=0),
    user=Depends(current_user),
    service=Depends(booking_service),
):
    return await service.get_booking(user, booking_id)


@router.post("/bookings/{booking_id}/confirm", response_model=BookingOut)
async def confirm(
    booking_id: int = Path(gt=0),
    user=Depends(current_user),
    service=Depends(booking_service),
):
    return await service.transition(user, booking_id, "confirmed")


@router.post("/bookings/{booking_id}/cancel", response_model=BookingOut)
async def cancel(
    booking_id: int = Path(gt=0),
    user=Depends(current_user),
    service=Depends(booking_service),
):
    return await service.transition(user, booking_id, "cancelled")


@router.post("/waitlist", status_code=201, response_model=WaitlistOut)
async def waitlist(
    data: WaitlistIn, user=Depends(current_user), service=Depends(booking_service)
):
    return await service.join_waitlist(
        user, data.resource_id, data.starts_at, data.ends_at
    )
