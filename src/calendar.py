import asyncio
import random
from datetime import date

import httpx

from src.config import settings


class ProductionCalendar:
    def __init__(self, transport=None):
        self.client = httpx.AsyncClient(
            base_url=settings.calendar_base_url,
            timeout=httpx.Timeout(
                settings.calendar_read_timeout,
                connect=settings.calendar_connect_timeout,
            ),
            transport=transport,
            trust_env=False,
        )
        self.cache: dict[date, tuple[bool, bool]] = {}
        self.lock = asyncio.Lock()

    async def close(self):
        await self.client.aclose()

    async def is_working_day(self, day):
        async with self.lock:
            if day in self.cache:
                return self.cache[day]
            for attempt in range(3):
                try:
                    response = await self.client.get("/" + day.strftime("%Y%m%d"))
                    if response.status_code >= 500:
                        response.raise_for_status()
                    if response.status_code != 200:
                        break
                    value = response.text.strip()
                    if value in {"0", "1"}:
                        result = (value == "0", False)
                        self.cache[day] = result
                        return result
                    break
                except (httpx.TransportError, httpx.HTTPStatusError):
                    if attempt < 2:
                        await asyncio.sleep(0.15 * 2**attempt + random.random() * 0.1)
            # Do not cache approximations: allow recovery on the next request.
            return day.weekday() < 5, True
