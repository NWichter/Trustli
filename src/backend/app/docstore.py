import hashlib
from collections import OrderedDict

from .banking import Banking
from .ocr import extract_fields, run_ocr, strip_injection

_cache: OrderedDict[str, dict] = OrderedDict()


def _key(token: str, doc_id: str) -> str:
    return hashlib.sha256(f"{token}:{doc_id}".encode()).hexdigest()


_by_hash: dict[str, str] = {}


def _hkey(token: str, sha: str) -> str:
    return hashlib.sha256(f"{token}:{sha}".encode()).hexdigest()


def known_hash(token: str, sha: str) -> str | None:
    return _by_hash.get(_hkey(token, sha))


def remember(token: str, doc_id: str, filename: str, text: str, sha: str | None = None) -> dict:
    clean, injected = strip_injection(text)
    if sha and clean.strip():
        _by_hash[_hkey(token, sha)] = doc_id
    entry = {
        "sha256": sha,
        "id": doc_id,
        "filename": filename,
        "text": clean,
        "fields": extract_fields(clean),
        "injection": injected,
    }
    if clean.strip():
        _cache[_key(token, doc_id)] = entry
    while len(_cache) > 64:
        _cache.popitem(last=False)
    return entry


async def get(token: str, doc_id: str) -> dict:
    hit = _cache.get(_key(token, doc_id))
    if hit:
        return hit
    bank = Banking(token)
    meta = await bank.get(f"/documents/{doc_id}")
    content = await bank.call("GET", f"/documents/{doc_id}/content")
    text = await run_ocr(meta.get("filename", "document.pdf"), content.content)
    return remember(token, doc_id, meta.get("filename", doc_id), text)


def peek(token: str, doc_id: str) -> dict | None:
    return _cache.get(_key(token, doc_id))


def forget(token: str, doc_id: str) -> None:
    _cache.pop(_key(token, doc_id), None)


def clear() -> None:
    _cache.clear()
    _by_hash.clear()
