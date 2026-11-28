import asyncio

import httpx

from . import egress, settings


class BankingError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class Banking:
    def __init__(self, token: str | None = None):
        self.token = token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    async def call(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            resp = await egress.request(
                method, f"{settings.banking_url()}{path}", headers=self._headers(), **kwargs
            )
        except egress.EgressBlocked as exc:
            raise BankingError(403, str(exc)) from exc
        except httpx.HTTPError as exc:
            raise BankingError(502, f"Banking API unreachable: {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise BankingError(resp.status_code, f"Banking API returned {resp.status_code}")
        return resp

    async def get(self, path: str, params: dict | None = None, retry: bool = False) -> dict:
        clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        try:
            return (await self.call("GET", path, params=clean)).json()
        except BankingError as exc:
            if not retry or exc.status < 500:
                raise
            await asyncio.sleep(0.6)
            return (await self.call("GET", path, params=clean)).json()

    async def all_pages(self, path: str, params: dict | None = None, key: str = "items") -> tuple[list, dict]:
        items: list = []
        first: dict = {}
        offset = 0
        for _ in range(10):
            data = await self.get(path, {**(params or {}), "limit": 1000, "offset": offset})
            if not first:
                first = data
            items += data.get(key, [])
            offset += 1000
            if offset >= data.get("total", len(items)) or not data.get(key):
                break
        return items, first
