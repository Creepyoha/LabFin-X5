import base64
import hashlib
import hmac
import json
import time

from src.config import settings
from src.domain import DomainError
from src.repositories.store import Store


def password_hash(password):
    return hashlib.sha256(password.encode()).hexdigest()


def issue_token(user):
    data = {"sub": user.id, "exp": int(time.time()) + 86400}
    payload = base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    signature = hmac.new(
        settings.secret_key.encode(), payload.encode(), hashlib.sha256
    ).hexdigest()
    return f"{payload}.{signature}"


class AuthService:
    def __init__(self, sessions):
        self.sessions = sessions

    async def seed(self):
        async with self.sessions.begin() as session:
            repo = Store(session)
            for name, password, role in (
                ("alice", "alice-secret", "employee"),
                ("bob", "bob-secret", "employee"),
                ("admin", "admin-secret", "admin"),
            ):
                await repo.seed_user(name, password_hash(password), role)

    async def login(self, username, password):
        async with self.sessions() as session:
            user = await Store(session).user_by_name(username)
            if not user or not hmac.compare_digest(
                user.password_hash, password_hash(password)
            ):
                raise DomainError("UNAUTHORIZED", "Неверный логин или пароль")
            return {"access_token": issue_token(user), "token_type": "bearer"}

    async def authenticate(self, token):
        try:
            payload, signature = token.split(".", 1)
            expected = hmac.new(
                settings.secret_key.encode(), payload.encode(), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(signature, expected):
                raise ValueError()
            data = json.loads(
                base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
            )
            if data["exp"] < time.time():
                raise ValueError()
            user_id = int(data["sub"])
        except (ValueError, KeyError, TypeError) as exc:
            raise DomainError("UNAUTHORIZED", "Недействительный токен") from exc
        async with self.sessions() as session:
            user = await Store(session).user(user_id)
            if not user:
                raise DomainError("UNAUTHORIZED", "Недействительный токен")
            return user
