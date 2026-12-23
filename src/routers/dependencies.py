from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.domain import DomainError

bearer = HTTPBearer(auto_error=False)


def booking_service(request: Request):
    return request.app.state.booking_service


def auth_service(request: Request):
    return request.app.state.auth_service


async def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    auth=Depends(auth_service),
):
    if credentials is None:
        raise DomainError("UNAUTHORIZED", "Требуется авторизация")
    return await auth.authenticate(credentials.credentials)
