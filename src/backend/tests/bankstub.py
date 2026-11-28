
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "eval"))

import csvdata  # noqa: E402

from app import egress  # noqa: E402


class BankNet:
    def __init__(self, persona="lukas", llm_script=None):
        self.persona = persona
        self.bank = csvdata.FakeBanking(persona)
        self.llm_script = list(llm_script or [])
        self.created_widgets: list[dict] = []
        self.dashboards = [{"dashboard_id": "DASH-01", "name": "Home", "is_default": True, "widgets": []}]
        self.calls: list[tuple[str, str]] = []
        self.documents: dict[str, dict] = {}
        self.llm_bodies: list[dict] = []

    async def __call__(self, method, url, timeout=60, **kw):
        egress.check(url)
        self.calls.append((method, url))
        req = httpx.Request(method, url)

        def ok(data, status=200):
            return httpx.Response(status, json=data, request=req)

        if "chat/completions" in url:
            self.llm_bodies.append(kw.get("json") or {})
            return ok({"choices": [{"message": self.llm_script.pop(0)}]})
        path = url.split("/api", 1)[1] if "/api" in url else url
        params = kw.get("params") or {}
        if path == "/auth/login":
            return ok({"token": f"tok-{self.persona}", "customer_id": csvdata.FakeBanking(self.persona).table("customer")[0]["customer_id"]})
        if path == "/admin/reset" and method == "POST":
            self.resets = getattr(self, "resets", 0) + 1
            self.dashboards = [{"dashboard_id": "DASH-01", "name": "Home", "is_default": True, "widgets": []}]
            return ok({"status": "ok"})
        if path == "/customer":
            row = dict(self.bank.table("customer")[0])
            row["advisor"] = {"name": row.get("advisor_name"), "phone": row.get("advisor_phone"), "email": row.get("advisor_email")}
            return ok(row)
        if path == "/dashboards" and method == "GET":
            return ok({"items": self.dashboards})
        if path == "/dashboards" and method == "POST":
            d = {"dashboard_id": f"DASH-0{len(self.dashboards) + 1}", "name": kw["json"]["name"], "is_default": False, "widgets": []}
            self.dashboards.append(d)
            return ok(d, 201)
        if path.startswith("/dashboards/") and path.endswith("/widgets") and method == "POST":
            w = {"id": f"W-{len(self.created_widgets) + 1:04d}", **kw["json"]}
            self.created_widgets.append(w)
            return ok(w, 201)
        if path.startswith("/dashboards/") and path.count("/") == 2 and method == "GET":
            found = next((d for d in self.dashboards if d["dashboard_id"] == path.split("/")[2]), None)
            return ok({**found, "id": found["dashboard_id"]}) if found else ok({"detail": "not found"}, 404)
        if path.startswith("/dashboards/") and method == "PATCH":
            self.patches = [*getattr(self, "patches", []), kw["json"]]
            return ok({"dashboard_id": path.split("/")[2], **kw["json"]})
        if path == "/standing-orders" or path.startswith("/documents") or path == "/payees":
            if path.startswith("/documents"):
                return ok({"items": list(self.documents.values())})
        try:
            data = await self.bank.get(path, params)
        except KeyError:
            return httpx.Response(404, json={"detail": "not found"}, request=req)
        return ok(data)
