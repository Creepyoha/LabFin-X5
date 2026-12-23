from secrets import token_urlsafe

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+asyncpg://booking@localhost:5432/booking"
    secret_key: str = Field(default_factory=lambda: token_urlsafe(32))
    calendar_base_url: str = "http://localhost:9000"
    calendar_connect_timeout: float = 2.0
    calendar_read_timeout: float = 3.0


settings = Settings()
