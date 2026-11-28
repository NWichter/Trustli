import asyncio
import hmac
import io
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from datetime import date

from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import actions, agent, amounts, analysis, demo, docinfo, docstore, egress, explain, goalplan, headsup, identity, insights, products, lifeplan, memory, metrics, planner, profile, proposals, tone, recipes, samples, settings, uispec, visitor, watches
from .banking import Banking, BankingError
from .ocr import normalize_upload, run_ocr
from . import transcribe as speech

log = logging.getLogger("main")


async def warm_ocr(attempts: int = 8, pause: float = 10.0) -> bool:
    """One tiny request at start so the first real photo does not pay the OCR engine's cold start."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (320, 90), "white")
    ImageDraw.Draw(img).text((12, 30), "Warm-up 2026", fill="black")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    for _ in range(attempts):
        try:
            await run_ocr("warmup.png", buf.getvalue())
            return True
        except Exception:  # noqa: BLE001 - the OCR service may still be starting
            await asyncio.sleep(pause)
    log.warning("OCR warm-up did not succeed")
    return False


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        pruned = actions.prune_old()
        if pruned:
            log.info("pruned %d old visitor records", pruned)
    except OSError:
        log.warning("visitor prune failed")
    task = asyncio.create_task(warm_ocr()) if os.environ.get("OCR_WARMUP", "1") != "0" else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="TrustRoom backend", lifespan=lifespan)
app.add_middleware(visitor.Middleware)
app.include_router(samples.router)
PERSONAS = json.loads(
    (Path(__file__).parent / "personas.json").read_text(encoding="utf-8")
)
SCHEMA_PASSWORD = {p["login"]: f"{p['login']}2026" for p in PERSONAS}


@app.exception_handler(BankingError)
async def banking_error(_, exc: BankingError):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status)


def token_of(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing bearer token")
    return authorization.split(" ", 1)[1].strip()


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "demo": os.environ.get("DEMO_LOGIN") == "1"}


@app.get("/api/egress")
def egress_report() -> dict:
    return egress.report()


@app.get("/api/personas")
def personas() -> list[dict]:
    return PERSONAS


class SessionRequest(BaseModel):
    username: str


@app.post("/api/session")
async def session(req: SessionRequest) -> dict:
    if os.environ.get("DEMO_LOGIN") != "1":
        raise HTTPException(403, "Persona login is disabled; use the e-banking session")
    password = SCHEMA_PASSWORD.get(req.username)
    if not password:
        raise HTTPException(404, "Unknown persona")
    resp = await Banking().call(
        "POST", "/auth/login", json={"username": req.username, "password": password}
    )
    login = resp.json()
    token = login["token"]
    bank = Banking(token)
    customer = await bank.get("/customer")
    info = await bank.get("/system/info")
    return {
        "token": token,
        "customer": {
            "customer_id": customer.get("customer_id", login.get("customer_id")),
            "first_name": customer.get("first_name"),
            "last_name": customer.get("last_name"),
        },
        "today": info.get("today"),
    }


def _clear_visitor_state() -> int:
    cleared = actions.wipe_visitor()
    for key in [k for k in proposals.LAST_WIDGET if k.endswith("|" + visitor.current())]:
        proposals.LAST_WIDGET.pop(key, None)
    docstore.clear()
    identity.clear()
    insights.clear_cache()
    tone.clear()
    return cleared


@app.post("/api/demo/reset")
async def demo_reset() -> dict:
    if os.environ.get("DEMO_LOGIN") != "1":
        raise HTTPException(404, "Not found")
    cleared = _clear_visitor_state()
    await Banking().call("POST", "/admin/reset")
    return {"status": "ok", "cleared": cleared}


class DemoStartRequest(BaseModel):
    delay: float | None = None


def demo_scope() -> str:
    """Demo runs are kept per visitor (validated by the visitor middleware), so two viewers never share a timer."""
    return visitor.current()


@app.post("/api/demo/start")
async def demo_start(req: DemoStartRequest | None = None, scope: str = Depends(demo_scope)) -> dict:
    """Presenter control: clear only the caller's TrustRoom state (the shared mock bank is left alone), then start a timed demo run."""
    if os.environ.get("DEMO_LOGIN") != "1":
        raise HTTPException(404, "Not found")
    out = {"status": "ok", "cleared": _clear_visitor_state()}
    state = demo.start(req.delay if req else None, scope=scope)
    return {**out, "run": state["run"], "delay": state["delay"]}


@app.delete("/api/demo")
def demo_stop(scope: str = Depends(demo_scope)) -> dict:
    if os.environ.get("DEMO_LOGIN") != "1":
        raise HTTPException(404, "Not found")
    demo.stop(scope)
    return {"on": False}


@app.get("/api/demo")
async def demo_state(token: str = Depends(token_of), scope: str = Depends(demo_scope)) -> dict:
    if os.environ.get("DEMO_LOGIN") != "1":
        return {"on": False}
    cid = await identity.customer_id(token)
    out = demo.view(cid, scope=scope)
    if out["on"] and not out["closed"]:
        bank = Banking(token)
        out["reminder"] = await demo.reminder(bank, cid, await _today(bank))
    return out


class DemoEvent(BaseModel):
    event: str
    run: str | None = None


@app.post("/api/demo/reminder")
async def demo_reminder_event(req: DemoEvent, token: str = Depends(token_of), scope: str = Depends(demo_scope)) -> dict:
    cid = await identity.customer_id(token)
    try:
        return {"recorded": demo.mark(cid, req.event, req.run, scope=scope)}
    except ValueError as exc:
        raise HTTPException(422, str(exc))


async def _demo_letter(token: str, scope: str) -> tuple[str, dict, dict]:
    cid = await identity.customer_id(token)
    if not demo.view(cid, scope=scope)["on"]:
        raise HTTPException(409, "Demo mode is not on")
    bank = Banking(token)
    rem = await demo.reminder(bank, cid, await _today(bank))
    if not rem or not rem.get("letter_sample"):
        raise HTTPException(404, "No reminder letter for this customer")
    doc = await samples.use_sample(rem["letter_sample"], "pdf", token=token)
    return cid, rem, doc


@app.post("/api/demo/reminder/prepare")
async def demo_reminder_prepare(token: str = Depends(token_of), scope: str = Depends(demo_scope)) -> dict:
    cid, _, doc = await _demo_letter(token, scope)
    pending = await proposals.payment_proposal(Banking(token), token, cid, doc["document"]["id"])
    return {"pending_action": pending, "document": doc}


@app.get("/api/documents")
async def list_documents(token: str = Depends(token_of)) -> dict:
    return await Banking(token).get("/documents")


@app.post("/api/documents")
async def upload_document(
    file: UploadFile = File(...), token: str = Depends(token_of)
) -> dict:
    data = await file.read()
    if len(data) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 20 MB")
    if not data:
        raise HTTPException(422, "Empty file")
    try:
        name, body, ctype = normalize_upload(
            file.filename or "upload", data, file.content_type or ""
        )
    except Exception:
        raise HTTPException(422, "Could not read this image or file")
    bank = Banking(token)
    sha = docinfo.sha256(data)
    dup_id = docstore.known_hash(token, sha)
    if not dup_id:
        try:
            existing = (await bank.get("/documents")).get("items", [])
        except BankingError:
            existing = []
        dup_id = next((d["id"] for d in existing if f"sha256:{sha}" in (d.get("description") or "")), None)
    if dup_id:
        try:
            entry = await docstore.get(token, dup_id)
            if entry.get("sha256") not in (None, sha):
                raise ValueError("document id reused for different content")
            result = await docinfo.analyze(token, entry, bank)
            public = {**result["public"], "duplicate_of": dup_id}
            return {
                **public,
                "document": {"id": dup_id, "filename": entry["filename"]},
                "text": entry["text"],
                "ocr": {"ok": True},
            }
        except (BankingError, httpx.HTTPError, egress.EgressBlocked, ValueError):
            pass
    stored = await bank.call(
        "POST",
        "/documents",
        files={"file": (name, body, ctype)},
        data={"description": f"Uploaded in TrustRoom sha256:{sha}"},
    )
    document = stored.json()
    ocr = {"ok": True}
    text = ""
    try:
        text = await run_ocr(name, body)
    except (httpx.HTTPError, egress.EgressBlocked, ValueError) as exc:
        ocr = {
            "ok": False,
            "note": f"Text recognition is not available right now ({type(exc).__name__}).",
        }
    entry = docstore.remember(
        token, document["id"], document.get("filename", name), text, sha
    )
    result = await docinfo.analyze(token, entry, bank)
    return {
        **result["public"],
        "document": document,
        "text": entry["text"],
        "loose_fields": entry["fields"],
        "ocr": ocr,
    }


@app.post("/api/transcribe")
async def transcribe_audio(file: UploadFile = File(...), token: str = Depends(token_of)) -> dict:
    data = await file.read(speech.MAX_BYTES + 1)
    try:
        return await speech.transcribe(data)
    except speech.TranscribeError as exc:
        raise HTTPException(exc.status, str(exc))


@app.get("/api/documents/{doc_id}/text")
async def document_text(doc_id: str, token: str = Depends(token_of)) -> dict:
    entry = await docstore.get(token, doc_id)
    return {"text": entry["text"], "fields": entry["fields"]}


@app.get("/api/bookings")
async def bookings(ids: str, token: str = Depends(token_of)) -> dict:
    wanted = [i for i in ids.split(",") if i][:200]
    bank = Banking(token)
    items: list[dict] = []
    bk = [i for i in wanted if i.startswith("BK-")]
    ctx = [i for i in wanted if i.startswith("CTX-")]
    if bk:
        rows, _ = await bank.all_pages("/bookings", {"ids": ",".join(bk)})
        items += [
            {
                "booking_id": b["booking_id"],
                "booking_date": b["booking_date"],
                "booking_text": b.get("booking_text"),
                "counterparty_name": b.get("counterparty_name"),
                "amount": b["amount"],
                "account_name": b.get("account_name"),
            }
            for b in rows
        ]
    if ctx:
        cards = (await bank.get("/cards")).get("items", [])
        for c in cards:
            rows, _ = await bank.all_pages(
                f"/cards/{c['card_id']}/transactions", {"ids": ",".join(ctx)}
            )
            items += [
                {
                    "booking_id": t["card_transaction_id"],
                    "booking_date": t["transaction_date"],
                    "booking_text": t.get("merchant_text"),
                    "counterparty_name": t.get("merchant_name"),
                    "amount": -float(t["amount_chf"]),
                    "account_name": c.get("product"),
                }
                for t in rows
            ]
    items.sort(key=lambda r: r["booking_date"])
    return {"items": items, "sum": round(sum(r["amount"] for r in items), 2)}


class Message(BaseModel):
    role: str
    content: str


class AgentRequest(BaseModel):
    messages: list[Message]
    document_id: str | None = None
    context: dict | None = None
    intent: str | None = None
    recipe_id: str | None = None


@app.post("/api/agent")
async def agent_endpoint(req: AgentRequest, token: str = Depends(token_of)) -> dict:
    cid0 = await identity.customer_id(token)
    if req.intent == "goal_date":
        last = next((m.content for m in reversed(req.messages) if m.role == "user"), "")
        bank0 = Banking(token)
        today0 = await _today(bank0)
        routed = planner.route(last, today0)
        if routed and routed[0] == "savings_goal":
            card = await agent.planner_card(bank0, cid0, {}, last, routed, today0.isoformat(), "de" if planner.amounts.is_german(last) else "en")
            if card:
                return card
    try:
        out = await agent.run_agent(
            token, [m.model_dump() for m in req.messages], req.document_id, req.context, req.intent, req.recipe_id)
    except agent.LLMError as exc:
        raise HTTPException(502, str(exc))
    try:
        last = next((m.content for m in reversed(req.messages) if m.role == "user"), "")
        cid_ = await identity.customer_id(token)
        if not req.intent and (fu := out.get("follow_up") or profile.follow_up(cid_, last, out, tone.typical_month(cid_))):
            out["follow_up"] = fu
            for chip in fu.get("chips", []):
                if chip.get("watch", {}).get("type") == "balance_below":
                    bank_ = Banking(token)
                    th = await watches.default_threshold(bank_, await analysis.load_context(bank_), await _today(bank_))
                    chip["watch"]["amount"] = th["amount"]
                    chip["note"] = th["why"]
    except Exception:  # noqa: BLE001 - the question is optional
        pass
    offer = out.pop("offer_card", None)
    if offer and not req.intent and not out.get("follow_up") and not out.get("pending_action"):
        last_q = next((m.content for m in reversed(req.messages) if m.role == "user"), "")
        out["follow_up"] = products.offer_question(offer, "de" if amounts.is_german(last_q) else "en")
        out["offer_card"] = offer
    if not req.intent and demo.on():
        bank_h = Banking(token)
        cid_h = await identity.customer_id(token)
        st = demo.view(cid_h, scope=visitor.current())
        if not st.get("shown") and not st.get("closed"):
            await headsup.attach(out, bank_h, await _today(bank_h))
            if out.pop("heads_up", None):
                out["demo_reminder"] = True
    return out


class RecipeRunRequest(BaseModel):
    params: dict | None = None


async def _today(bank: Banking) -> date:
    try:
        return date.fromisoformat((await bank.get("/system/info"))["today"])
    except Exception:
        return date.today()


@app.get("/api/goals")
async def goals_endpoint(token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    bank = Banking(token)
    run = recipes.Run(bank, await analysis.load_context(bank), await _today(bank))
    memory.begin(cid)
    try:
        goals, open_names = await lifeplan.collect_goals(run)
    finally:
        memory.end()
    led = run.ledger
    items = []
    for g in goals:
        suffix = " (from your memory)" if g["source"] == "memory" else ""
        item = {
            "name": lifeplan.plain(g["name"]),
            "source": g["source"],
            "account": g["account"],
            "deadline": g["deadline"].isoformat() if g.get("deadline") else None,
            "target_fig": led.add_figure(f"Goal {g['name']}{suffix}", g["target"], "CHF", source_api="accounts" if g["source"] == "account" else "memory"),
            "saved_fig": None,
            "status": "tracked_elsewhere",
        }
        if g["source"] == "account":
            item["saved_fig"] = led.add_figure(f"Saved for {g['name']}: {g['account']}", g["balance"], "CHF", source_api="accounts")
            item["status"] = "done" if g["balance"] >= g["target"] else "not_started" if g["balance"] <= 0 else "progress"
        items.append(item)
    for sg in planner.stored_goals(cid):
        acct = next((a for a in run.ctx.accounts if a.get("account_id") == sg.get("account_id")), None)
        same = next((i for i in items if acct and i["account"] == acct.get("name")), None)
        if same:
            items.remove(same)
        goal_item = {
            "name": sg["name"],
            "source": "saved",
            "account": (acct or {}).get("name") or "",
            "deadline": sg.get("by"),
            "target_fig": led.add_figure(f"Goal {sg['name']}", sg["target"], "CHF"),
            "saved_fig": None,
            "status": "tracked_elsewhere",
            "monthly_fig": led.add_figure(f"Needed per month for {sg['name']}", sg["monthly"], "CHF"),
            "target": sg["target"],
            "monthly": sg["monthly"],
            "plan": sg["plan"] if isinstance(sg.get("plan"), str) else None,
            "account_id": sg.get("account_id"),
        }
        if acct:
            bal = float(acct.get("current_balance_chf", acct.get("current_balance", 0)) or 0)
            goal_item["saved_fig"] = led.add_figure(f"Saved for {sg['name']}: {acct.get('name')}", bal, "CHF", source_api="accounts")
            goal_item["status"] = "done" if bal >= sg["target"] else "not_started" if bal <= 0 else "progress"
        items.append(goal_item)
    plan = planner.stored_plan(cid)
    plan_out = None
    if plan:
        plan_out = {
            "title": plan["title"],
            "recipe_id": plan.get("recipe_id"),
            "left_fig": led.add_figure("Left per month in your saved plan" if plan["left"] >= 0 else "Short per month in your saved plan", abs(plan["left"]), "CHF"),
            "short": plan["left"] < 0,
        }
    own = (profile.answers_of(cid).get("custom_goal") or {}) if cid else {}
    names = {i["name"].lower() for i in items} | {lifeplan.plain(n).lower() for n in open_names}
    if own.get("text") and not own.get("amount") and own["text"].lower() not in names:
        open_names.append(own["text"])
    return {
        "items": items,
        "no_amount": [lifeplan.plain(n) for n in dict.fromkeys(open_names)],
        "plan": plan_out,
        "figures": led.figures,
    }


@app.delete("/api/goals/{name}")
async def delete_goal(name: str, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    return {"removed": planner.remove_goal(cid, name)}


@app.post("/api/recipes/{recipe_id}/run")
async def run_recipe(recipe_id: str, req: RecipeRunRequest | None = None, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    try:
        name, stored = recipes.parse_id(recipe_id, cid)
    except recipes.RecipeError as exc:
        raise HTTPException(404, str(exc))
    params = {**stored, **((req.params if req else None) or {})}
    params = {k: v for k, v in params.items() if k in ("months", "days", "period", "from", "to", "account", "delta", "year", "kind", "hours", "category", "to_date", "by", "base", "base_params", "ops", "lines", *planner.PARAM_KEYS)}
    bank = Banking(token)
    led = await recipes.run_recipe(name, params, bank, await _today(bank))
    led.tools.append({"name": "recipe:" + name, "args": params})
    out = agent.finish(led.summary, led, {})
    out["recipe"] = {"name": name, "params": led.recipe["params"]}
    return out


@app.get("/api/widgets/alerts")
async def alerts_widget(customer: str, t: str = "", v: str = "", insights_too: int = Query(0, alias="insights")) -> JSONResponse:
    headers = {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"}
    vid = visitor.clean(v)
    if not vid or not hmac.compare_digest(t, recipes.alerts_sig(customer, vid)):
        return JSONResponse({"detail": "invalid widget token"}, status_code=404, headers=headers)
    visitor.set_current(vid)
    token = await identity.token_for(customer)
    if not token:
        return JSONResponse({"detail": "no live session for this customer"}, status_code=503, headers=headers)
    bank = Banking(token)
    today = await _today(bank)
    results = await watches.check_all(customer, bank, today)
    custom = watches.alerts_custom(results, today)
    custom["prompt"] = watches.ALERTS_PROMPT
    if insights_too:
        await insights.add_to_alerts(custom, bank, today, customer, agent.chat)
    return JSONResponse(custom, headers=headers)


@app.get("/api/widgets/{recipe_id}/explain")
async def widget_explain(recipe_id: str, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    bank = Banking(token)
    today = await _today(bank)
    if recipe_id == "alerts":
        return await explain.alerts_widget(bank, cid, today)
    try:
        return await explain.recipe_widget(bank, cid, recipe_id, today)
    except explain.ExplainError as exc:
        raise HTTPException(404, str(exc))


@app.get("/api/widgets/{recipe_id}")
async def widget_content(recipe_id: str, customer: str, view: str = "") -> JSONResponse:
    headers = {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"}
    try:
        name, params = recipes.parse_id(recipe_id, customer)
    except recipes.RecipeError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404, headers=headers)
    token = await identity.token_for(customer)
    if not token:
        return JSONResponse({"detail": "no live session for this customer"}, status_code=503, headers=headers)
    bank = Banking(token)
    led = await recipes.run_recipe(name, params, bank, await _today(bank))
    uispec.set_view(led.spec, view if view in ("bar", "line", "donut", "stacked", "flow") else None)
    declarative = agent.declarative_widget(led)
    if not declarative:
        return JSONResponse({"detail": "recipe has no widget form"}, status_code=422, headers=headers)
    return JSONResponse(declarative, headers=headers)


@app.options("/api/widgets/{recipe_id}")
async def widget_options(recipe_id: str) -> JSONResponse:
    return JSONResponse({}, headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, OPTIONS", "Access-Control-Allow-Headers": "*"})


@app.get("/api/dashboards")
async def dashboards(token: str = Depends(token_of)) -> dict:
    return await Banking(token).get("/dashboards")


class ProposeRequest(BaseModel):
    kind: str
    recipe_id: str | None = None
    document_id: str | None = None
    dashboard_id: str | None = None
    title: str | None = None
    name: str | None = None
    note: str | None = None
    widget_order: list[str] | None = None
    pattern: str | None = None
    category: str | None = None
    rule: dict | None = None
    text: str | None = None
    memory_id: str | None = None
    goal: dict | None = None
    plan: dict | None = None


class ConfirmRequest(BaseModel):
    token: str


@app.exception_handler(actions.ActionError)
async def action_error(_, exc: actions.ActionError):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status)


@app.post("/api/actions")
async def propose_action(req: ProposeRequest, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    bank = Banking(token)
    k = req.kind
    if k == "pin_widget":
        return await proposals.pin_widget(bank, cid, req.recipe_id, req.title, req.dashboard_id, req.text or "")
    if k == "payment_proposal" and req.document_id:
        return await proposals.payment_proposal(bank, token, cid, req.document_id)
    if k == "advisor_handoff":
        metrics.inc("advisor_handoffs_prepared")
        return await proposals.advisor_handoff(bank, cid, None, req.recipe_id, req.note or "")
    if k == "save_goal":
        return await planner.propose_goal(bank, cid, req.goal or {}, await _today(bank))
    if k == "goal_widget":
        rid = recipes.make_id(cid, "goal_tracker", planner.goal_params(req.goal or {}))
        return await proposals.pin_widget(bank, cid, rid, req.title, req.dashboard_id, req.text or "")
    if k == "save_plan":
        return await planner.propose_plan(bank, cid, req.plan or {}, await _today(bank))
    if k == "plan_recipe":
        return {"recipe_id": recipes.make_id(cid, "budget_plan", planner.plan_params(req.plan or {}))}
    if k == "goal_recipe":
        gp = goalplan.params(req.plan or {})
        if not gp:
            raise HTTPException(422, "The plan has no goal")
        return {"recipe_id": recipes.make_id(cid, "goal_progress", gp)}
    if k == "create_dashboard":
        return await proposals.create_dashboard(bank, cid, req.name or "")
    if k == "update_dashboard":
        return await proposals.update_dashboard(bank, cid, req.dashboard_id, req.name, req.widget_order)
    if k == "delete_document" and req.document_id:
        return await proposals.delete_document(bank, token, cid, req.document_id)
    if k == "save_rule":
        return await proposals.save_rule(cid, req.pattern or "", req.category or "")
    if k == "pin_alerts_widget":
        return await proposals.pin_alerts_widget(bank, cid, req.dashboard_id)
    if k == "save_memory":
        return await proposals.save_memory(cid, req.text or "", "", req.memory_id)
    if k == "set_overview":
        return await proposals.set_overview(cid)
    if k == "create_watch":
        rule = req.rule or watches.parse(req.text or "")
        if not rule:
            raise actions.ActionError(422, "I could not turn this into a rule")
        if rule.get("period") == "week":
            metrics.inc("checkin_alerts_prepared")
        return await proposals.create_watch(cid, rule, req.text or "", (req.note or "")[:300])
    raise actions.ActionError(422, f"unsupported action {k}")


@app.get("/api/actions")
async def list_actions(kind: str | None = None, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    items = actions.listing(cid, kind)
    return {"items": items, "total": len(items)}


@app.post("/api/actions/{action_id}/confirm")
async def confirm_action(action_id: str, req: ConfirmRequest, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    out = await actions.confirm(action_id, req.token, cid, Banking(token))
    insights.clear_cache()
    return out


@app.post("/api/actions/{action_id}/cancel")
async def cancel_action(action_id: str, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    return actions.cancel(action_id, cid)


@app.get("/api/memory")
async def list_memory(token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    return {"items": memory.listing(cid), "max": memory.MAX_ENTRIES}


@app.get("/api/calendar")
async def money_calendar(lang: str = "en", token: str = Depends(token_of)) -> dict:
    from datetime import date as _date

    from . import moneycal

    lang = "de" if lang == "de" else "en"
    bank = Banking(token)
    try:
        today = (await bank.get("/system/info")).get("today") or _date.today().isoformat()
        items = await moneycal.calendar(bank, await analysis.load_context(bank), _date.fromisoformat(today), lang)
    except BankingError:
        items = []
    keep = ("kind", "label", "text", "day", "amount", "counterparty")
    return {"items": [{k: i[k] for k in keep} for i in items], "note": moneycal.NOTE[lang]}


@app.delete("/api/memory/{memory_id}")
async def delete_memory(memory_id: str, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    old = next((e for e in memory.listing(cid) if e["id"] == memory_id), None)
    if not old or not memory.remove(cid, memory_id):
        raise HTTPException(404, "unknown memory")
    actions.scrub_memory(cid, old["text"])
    return {"deleted": 1, "at": memory.now()}


@app.delete("/api/memory")
async def forget_memory(token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    out = memory.forget_all(cid)
    profile.reset(cid)
    insights.clear_cache()
    actions.scrub_memory(cid)
    return out


@app.get("/api/watches/check")
async def check_watches(token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    bank = Banking(token)
    today = await _today(bank)
    results = await watches.check_all(cid, bank, today)
    return {"items": results, "triggered": [r["id"] for r in results if r["status"] == "triggered"], "checked_at": today.isoformat()}


class ProfileRequest(BaseModel):
    answers: dict


@app.get("/api/profile")
async def get_profile(token: str = Depends(token_of)) -> dict:
    return profile.state_view(await identity.customer_id(token))


@app.put("/api/profile")
async def put_profile(req: ProfileRequest, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    out = profile.save(cid, req.answers)
    metrics.inc("onboarding_saved")
    insights.clear_cache()
    return out


@app.post("/api/profile/skip")
async def skip_profile(token: str = Depends(token_of)) -> dict:
    out = profile.skip(await identity.customer_id(token))
    metrics.inc("onboarding_skipped")
    return out


class ColorRequest(BaseModel):
    color: str


class SeenRequest(BaseModel):
    key: str


@app.put("/api/profile/color")
async def put_color(req: ColorRequest, token: str = Depends(token_of)) -> dict:
    try:
        return profile.set_color(await identity.customer_id(token), req.color)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@app.post("/api/profile/seen")
async def post_seen(req: SeenRequest, token: str = Depends(token_of)) -> dict:
    try:
        return profile.mark_seen(await identity.customer_id(token), req.key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class TipsRequest(BaseModel):
    on: bool
    declined: bool | None = None


@app.put("/api/profile/tips")
async def put_tips(req: TipsRequest, token: str = Depends(token_of)) -> dict:
    return profile.set_tips(await identity.customer_id(token), req.on, req.declined)


@app.delete("/api/profile/overview")
async def delete_overview(token: str = Depends(token_of)) -> dict:
    return profile.set_overview(await identity.customer_id(token), False)


@app.delete("/api/profile")
async def reset_profile(token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    out = profile.reset(cid)
    insights.clear_cache()
    return out


class ConversationRequest(BaseModel):
    messages: list


@app.get("/api/chats")
async def get_chats(token: str = Depends(token_of)) -> dict:
    return {"items": profile.list_chats(await identity.customer_id(token))}


@app.get("/api/chats/{chat_id}")
async def get_chat(chat_id: str, token: str = Depends(token_of)) -> dict:
    try:
        return {"id": chat_id, "messages": profile.load_chat(await identity.customer_id(token), chat_id)}
    except ValueError:
        raise HTTPException(404, "Unknown chat")


@app.put("/api/chats/{chat_id}")
async def put_chat(chat_id: str, req: ConversationRequest, token: str = Depends(token_of)) -> dict:
    try:
        return {"kept": profile.save_chat(await identity.customer_id(token), chat_id, req.messages)}
    except ValueError:
        raise HTTPException(404, "Unknown chat")


@app.delete("/api/chats/{chat_id}")
async def delete_chat(chat_id: str, token: str = Depends(token_of)) -> dict:
    try:
        profile.delete_chat(await identity.customer_id(token), chat_id)
    except ValueError:
        raise HTTPException(404, "Unknown chat")
    return {"status": "ok"}


@app.get("/api/conversation")
async def get_conversation(token: str = Depends(token_of)) -> dict:
    return {"messages": profile.load_conversation(await identity.customer_id(token))}


@app.put("/api/conversation")
async def put_conversation(req: ConversationRequest, token: str = Depends(token_of)) -> dict:
    return {"kept": profile.save_conversation(await identity.customer_id(token), req.messages)}


@app.delete("/api/conversation")
async def delete_conversation(token: str = Depends(token_of)) -> dict:
    profile.clear_conversation(await identity.customer_id(token))
    return {"status": "ok"}


@app.get("/api/insights")
async def get_insights(token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    bank = Banking(token)
    today = await _today(bank)
    out = await insights.build(bank, today, cid, agent.chat)
    for item in out["items"]:
        metrics.inc("insights_shown", kind=item["kind"])
        if item["kind"] == "product":
            metrics.inc("product_cards_shown")
    return out


@app.post("/api/insights/{insight_id}/mute")
async def mute_insight(insight_id: str, token: str = Depends(token_of)) -> dict:
    cid = await identity.customer_id(token)
    insights.mute(cid, insight_id)
    metrics.inc("product_cards_not_interested" if insight_id.startswith("product:") else "insights_muted")
    insights.clear_cache()
    return {"muted": True, "id": insight_id}


class MetricEvent(BaseModel):
    event: str
    kind: str = ""


@app.post("/api/metrics/event")
async def metric_event(req: MetricEvent, token: str = Depends(token_of)) -> dict:
    if req.event in ("insights_dismissed", "product_cards_dismissed"):
        metrics.inc(req.event, kind=req.kind)
    return {"ok": True}


@app.get("/api/metrics")
def get_metrics() -> dict:
    if os.environ.get("DEMO_LOGIN") != "1":
        raise HTTPException(404, "Not found")
    return metrics.snapshot()
