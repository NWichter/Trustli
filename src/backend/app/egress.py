"""Central outbound HTTP client. Only the configured on-premises hosts are reachable."""

import logging
from collections import Counter
from urllib.parse import urlparse

import httpx

from . import settings

log = logging.getLogger("egress")
calls: Counter[str] = Counter()
blocked: Counter[str] = Counter()


class EgressBlocked(Exception):
    pass


def allowed_hosts() -> dict[str, str]:
    hosts = {
        urlparse(settings.banking_url()).netloc.lower(): "banking-api",
        urlparse(settings.ocr_url()).netloc.lower(): "ocr",
        urlparse(settings.llm_url()).netloc.lower(): "llm (Apertus)",
    }
    return hosts


def check(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if host not in allowed_hosts():
        blocked[host] += 1
        log.warning("egress blocked: %s", host)
        raise EgressBlocked(f"Outbound call to {host or url} is not allowed")
    return host


async def request(method: str, url: str, timeout: float = 60, **kwargs) -> httpx.Response:
    host = check(url)
    calls[host] += 1
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        return await client.request(method, url, **kwargs)


def report() -> dict:
    return {
        "allowed": [
            {"host": h, "role": role, "calls": calls[h]} for h, role in allowed_hosts().items()
        ],
        "blocked": [{"host": h, "calls": n} for h, n in blocked.items()],
    }
