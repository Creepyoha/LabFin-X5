import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import yaml
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from src.calendar import ProductionCalendar
from src.db import SessionLocal, engine
from src.domain import DomainError
from src.routers.api import router
from src.services.auth import AuthService
from src.services.booking import BookingService

logger = logging.getLogger(__name__)

ERROR_STATUS = {
    "UNAUTHORIZED": 401,
    "FORBIDDEN": 403,
    "NOT_FOUND": 404,
    "INVALID_REQUEST": 400,
    "VALIDATION_ERROR": 422,
    "NON_WORKING_DAY": 422,
    "SLOT_TAKEN": 409,
    "RESOURCE_INACTIVE": 409,
    "BOOKING_LIMIT_REACHED": 409,
    "IDEMPOTENCY_MISMATCH": 409,
    "INVALID_STATE": 409,
    "SLOT_NOT_TAKEN": 409,
    "WAITLIST_DUPLICATE": 409,
}


async def expiry_worker(service, stop):
    while not stop.is_set():
        try:
            await service.expire_pending()
        except Exception:
            logger.exception("Ошибка фоновой отмены просроченных броней")
        try:
            await asyncio.wait_for(stop.wait(), timeout=30)
        except TimeoutError:
            pass


@asynccontextmanager
async def lifespan(app):
    calendar = ProductionCalendar()
    stop = asyncio.Event()
    task = None
    try:
        app.state.auth_service = AuthService(SessionLocal)
        app.state.booking_service = BookingService(SessionLocal, calendar)
        await app.state.auth_service.seed()
        task = asyncio.create_task(expiry_worker(app.state.booking_service, stop))
        yield
    finally:
        stop.set()
        if task:
            await task
        await calendar.close()
        await engine.dispose()


app = FastAPI(title="Meeting Room Booking API", version="1.0.0", lifespan=lifespan)
app.include_router(router)


def contract():
    if app.openapi_schema is None:
        path = Path(__file__).resolve().parents[1] / "openapi.yaml"
        app.openapi_schema = yaml.safe_load(path.read_text(encoding="utf-8"))
    return app.openapi_schema


app.openapi = contract


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request.state.request_id = "req_" + uuid.uuid4().hex[:12]
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


def error_response(request, status_code, code, message, details=None):
    request_id = getattr(request.state, "request_id", "unknown")
    return JSONResponse(
        status_code=status_code,
        headers={"X-Request-ID": request_id},
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details or [],
                "request_id": request_id,
            }
        },
    )


@app.exception_handler(DomainError)
async def domain_error_handler(request, exc):
    return error_response(
        request, ERROR_STATUS[exc.code], exc.code, exc.message, exc.details
    )


@app.exception_handler(HTTPException)
async def http_error_handler(request, exc):
    code = "NOT_FOUND" if exc.status_code == 404 else "INVALID_REQUEST"
    return error_response(request, exc.status_code, code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def validation_handler(request, exc):
    details = [
        {
            "field": ".".join(str(x) for x in e.get("loc", ())[1:]),
            "issue": e["type"],
            "message": e["msg"],
        }
        for e in exc.errors()
    ]
    return error_response(
        request, 422, "VALIDATION_ERROR", "Некорректные данные запроса", details
    )


@app.exception_handler(Exception)
async def generic_error_handler(request, exc):
    logger.error("Необработанная ошибка запроса", exc_info=exc)
    return error_response(request, 500, "INTERNAL_ERROR", "Внутренняя ошибка сервиса")
