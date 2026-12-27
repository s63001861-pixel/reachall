import asyncio
import csv
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Literal

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from . import config, connectors, ledger, seed, service, sim, worker
from .clock import now
from .db import Base, Session, engine
from .ml.fake_photo import make_photo
from .ml.radar import severity as text_severity
from .models import (STATUSES, Attempt, Batch, Case, ChannelStat, Complaint, Customer, LedgerEntry, Order, Outbox, Proof,
                     Recall, Setting, WebhookSeen)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("reachall")
MAX_UPLOAD = 8 * 1024 * 1024
ALARM_SENT: set[str] = set()


def _background() -> None:
    while True:
        try:
            if not sim.running.is_set():
                with worker.busy:
                    if config.CHASE_ENGINE == "builtin" and not config.DEMO_MODE:  # demo buyers move with the simulation
                        worker.chase()
                    worker.deliver()
        except Exception:
            log.exception("background step failed")
        time.sleep(1)


@asynccontextmanager
async def lifespan(_):
    Base.metadata.create_all(engine)
    if config.DEMO_MODE:
        with service.tx() as s:
            seed.run(s)
        sim.start_thread()
    worker.recover()
    threading.Thread(target=_background, daemon=True, name="outbox").start()
    yield


app = FastAPI(title="ReachAll API", version="1.0.0", lifespan=lifespan,
              description="Product recalls that keep going until every buyer is safe.")


@app.exception_handler(service.Rule)
async def _rule(_, e: service.Rule):
    return JSONResponse({"detail": str(e)}, 409)


@app.middleware("http")
async def _headers(request: Request, call_next):
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["X-Frame-Options"] = "DENY"
    if not request.url.path.startswith(("/docs", "/openapi")):
        r.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' https://checkout.razorpay.com; frame-src https://api.razorpay.com https://checkout.razorpay.com; "
            "connect-src 'self' https://lumberjack.razorpay.com https://api.razorpay.com; frame-ancestors 'none'")
    return r


# ---------- protection ----------

_hits: dict[str, deque] = defaultdict(deque)


def limit(name: str, count: int, seconds: int):
    def check(request: Request):
        q = _hits[f"{name}:{request.client.host if request.client else ''}"]
        t = time.time()
        while q and q[0] < t - seconds:
            q.popleft()
        if len(q) >= count:
            raise HTTPException(429, "Too many tries. Wait a minute and try again.")
        q.append(t)
    return check


def _sign(v: str) -> str:
    return hmac.new(config.SECRET_KEY.encode(), f"session:{v}".encode(), hashlib.sha256).hexdigest()


def staff(request: Request) -> str:
    until, _, sig = request.cookies.get("ra_session", "").partition(".")
    if not (until.isascii() and until.isdigit() and hmac.compare_digest(sig.encode(), _sign(until).encode()) and int(until) > time.time()):
        raise HTTPException(401, "Sign in first.")
    if request.method != "GET" and request.headers.get("x-requested-with") != "reachall":
        raise HTTPException(403, "Request refused.")
    return "staff"


def automation(request: Request) -> None:
    if not hmac.compare_digest(request.headers.get("x-automation-key", "").encode(), config.AUTOMATION_KEY.encode()):
        raise HTTPException(401, "Wrong automation key.")


def demo_only() -> None:
    if not config.DEMO_MODE:
        raise HTTPException(404)


class Login(BaseModel):
    password: str = Field(max_length=200)


@app.post("/api/login", dependencies=[Depends(limit("login", 8, 300))])
def login(body: Login, response: Response):
    if not hmac.compare_digest(body.password.encode(), config.ADMIN_PASSWORD.encode()):
        raise HTTPException(401, "Wrong password.")
    until = str(int(time.time()) + 12 * 3600)
    response.set_cookie("ra_session", f"{until}.{_sign(until)}", max_age=12 * 3600, httponly=True, samesite="strict",
                        secure=config.PUBLIC_URL.startswith("https"))
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("ra_session")
    return {"ok": True}


# ---------- console ----------

@app.get("/api/health")
def health():
    with Session() as s:
        s.execute(text("select 1"))
    return {"ok": True}


@app.get("/api/public")
def public():
    return {"demo": config.DEMO_MODE, "public_demo": config.PUBLIC_DEMO, "demo_password": "demo" if config.DEMO_MODE and config.ADMIN_PASSWORD == "demo" else None}


@app.get("/api/overview", dependencies=[Depends(staff)])
def overview():
    with Session() as s:
        rows = service.radar_rows(s)
        recalls = [{"id": r.id, "batch": r.batch_code, "product": r.batch.product.name, "hazard": r.hazard,
                    "severity": r.severity, "status": r.status} for r in s.scalars(select(Recall).order_by(Recall.id.desc()))]
        pending = s.scalar(select(func.count(Proof.id)).where(Proof.verdict == "review"))
        failed = s.scalar(select(func.count(Outbox.id)).where(Outbox.status == "failed"))
    fresh = [r for r in rows if r["level"] == "alarm" and not r["recall_id"] and r["batch"] not in ALARM_SENT]
    if fresh:
        with service.tx() as s:
            for r in fresh:
                service.n8n(s, f"alarm:{r['batch']}", "batch.alarm", batch=r["batch"], complaints=r["complaints"],
                            expected=r["expected"])
        ALARM_SENT.update(r["batch"] for r in fresh)
    return {"radar": rows, "recalls": recalls, "reviews": pending, "failed_jobs": failed}


@app.get("/api/batches/{code}/complaints", dependencies=[Depends(staff)])
def complaints(code: str):
    with Session() as s:
        return [{"text": c.text, "severity": c.severity, "at": c.created_at} for c in
                s.scalars(select(Complaint).where(Complaint.batch_code == code)
                          .order_by(Complaint.severity.desc(), Complaint.created_at.desc()).limit(50))]


class NewRecall(BaseModel):
    batch: str = Field(max_length=24)
    hazard: str = Field(min_length=5, max_length=200)
    severity: Literal["critical", "high", "moderate"]


@app.post("/api/recalls", status_code=201, dependencies=[Depends(staff)])
def new_recall(body: NewRecall):
    with service.tx() as s:
        rid = service.launch(s, body.batch, body.hazard.strip(), body.severity).id
    return {"id": rid}


def _recall(s, rid: int) -> Recall:
    r = s.get(Recall, rid)
    if not r:
        raise HTTPException(404, "Recall not found.")
    return r


@app.get("/api/recalls/{rid}/wall", dependencies=[Depends(staff)])
def wall(rid: int):
    with Session() as s:
        r = _recall(s, rid)
        cases = s.execute(select(Case.id, Case.status, Case.attempts, Case.refund_status, Customer.simulated, Order.amount_paise)
                          .join(Order, Order.id == Case.order_id).join(Customer, Customer.id == Order.customer_id)
                          .where(Case.recall_id == rid).order_by(Case.id)).all()
        feed = s.execute(select(LedgerEntry.seq, LedgerEntry.kind, LedgerEntry.detail, LedgerEntry.at, LedgerEntry.case_id, Customer.name)
                         .outerjoin(Case, Case.id == LedgerEntry.case_id).outerjoin(Order, Order.id == Case.order_id)
                         .outerjoin(Customer, Customer.id == Order.customer_id)
                         .where(LedgerEntry.recall_id == rid).order_by(LedgerEntry.seq.desc()).limit(14)).all()
        stats = [{"segment": x.segment, "channel": x.channel, "wins": x.wins, "losses": x.losses} for x in s.scalars(select(ChannelStat))]
        return {"id": r.id, "batch": r.batch_code, "product": r.batch.product.name, "hazard": r.hazard, "severity": r.severity,
                "status": r.status, "started": r.created_at, "now": r.closed_at or now(s), "running": sim.running.is_set(),
                "cases": [[c.id, STATUSES.index(c.status), c.attempts, c.refund_status, c.simulated] for c in cases],
                "refunded_paise": sum(c.amount_paise for c in cases if c.refund_status == "done"),
                "reviews": sum(c.status == "review" for c in cases),
                "feed": [{"seq": f.seq, "kind": f.kind, "detail": json.loads(f.detail), "at": f.at, "case": f.case_id, "who": f.name}
                         for f in feed], "channels": stats}


@app.get("/api/cases/{cid}", dependencies=[Depends(staff)])
def case_detail(cid: int):
    with Session() as s:
        c = s.get(Case, cid)
        if not c:
            raise HTTPException(404, "Case not found.")
        cu = c.order.customer
        return {"id": c.id, "status": c.status, "code": c.code, "refund": c.refund_status, "amount_paise": c.order.amount_paise,
                "name": cu.name, "email": cu.email, "phone": cu.phone, "city": cu.city, "segment": cu.segment, "simulated": cu.simulated,
                "attempts": c.attempts, "link": f"/r/{service.case_token(c.id)}",
                "proofs": [{"id": p.id, "verdict": p.verdict, "reason": p.reason, "read": p.read_code, "confidence": p.confidence}
                           for p in s.scalars(select(Proof).where(Proof.case_id == cid).order_by(Proof.id))],
                "history": [{"kind": e.kind, "detail": json.loads(e.detail), "at": e.at} for e in
                            s.scalars(select(LedgerEntry).where(LedgerEntry.case_id == cid).order_by(LedgerEntry.seq))]}


@app.post("/api/cases/{cid}/remind", dependencies=[Depends(staff), Depends(limit("remind", 20, 60))])
def remind(cid: int):
    with service.tx() as s:
        c = s.get(Case, cid)
        if not c:
            raise HTTPException(404, "Case not found.")
        c.next_action_at = min(c.next_action_at, now(s))
        return {"did": service.advance(s, c)}


@app.get("/api/reviews", dependencies=[Depends(staff)])
def reviews():
    with Session() as s:
        out = []
        for p in s.scalars(select(Proof).where(Proof.verdict == "review").order_by(Proof.id).limit(60)):
            c = s.get(Case, p.case_id)
            twin = re.search(r"case (\d+)$", p.reason)
            other = s.scalar(select(Proof.id).where(Proof.case_id == int(twin[1])).order_by(Proof.id).limit(1)) if twin else None
            out.append({"id": p.id, "case": c.id, "name": c.order.customer.name, "expected": c.code, "read": p.read_code,
                        "confidence": p.confidence, "reason": p.reason, "amount_paise": c.order.amount_paise, "twin_proof": other})
        return out


@app.get("/api/proofs/{pid}/photo", dependencies=[Depends(staff)])
def photo(pid: int):
    with Session() as s:
        p = s.get(Proof, pid)
    path = os.path.join(config.UPLOAD_DIR, p.file) if p else ""
    if not p or not os.path.exists(path):
        raise HTTPException(404, "Photo not found.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


class Decision(BaseModel):
    accept: bool


@app.post("/api/reviews/{pid}", dependencies=[Depends(staff)])
def decide(pid: int, body: Decision):
    with service.tx() as s:
        service.decide(s, pid, body.accept, "staff")
    return {"ok": True}


def _report(s, rid: int) -> dict:
    r = _recall(s, rid)
    cases = list(s.scalars(select(Case).where(Case.recall_id == rid).order_by(Case.id)))
    times = {}
    for e in s.scalars(select(LedgerEntry).where(LedgerEntry.recall_id == rid, LedgerEntry.kind == "safe")):
        times[e.case_id] = (e.at - r.created_at) / 3600
    done = sorted(times.values())
    reached = set(s.scalars(select(LedgerEntry.case_id).where(LedgerEntry.recall_id == rid, LedgerEntry.kind == "opened")))
    flagged = s.scalar(select(func.count(func.distinct(Proof.case_id))).join(Case, Case.id == Proof.case_id)
                       .where(Case.recall_id == rid, Proof.reason.like("Same photo%") | Proof.reason.like("Photo shows%")))
    rows = []
    for c in cases:
        ch = list(s.scalars(select(Attempt.channel).where(Attempt.case_id == c.id).order_by(Attempt.number)))
        rows.append({"case": c.id, "name": c.order.customer.name, "status": c.status, "messages": ch,
                     "hours_to_safe": round(times[c.id], 1) if c.id in times else None, "refund": c.refund_status})
    return {"id": rid, "batch": r.batch_code, "product": r.batch.product.name, "hazard": r.hazard, "severity": r.severity,
            "status": r.status, "started": r.created_at, "as_of": r.closed_at or now(s), "buyers": len(cases), "reached": len(reached),
            "safe": len(done), "median_hours": round(done[len(done) // 2], 1) if done else None,
            "refunded_paise": sum(c.order.amount_paise for c in cases if c.refund_status == "done"), "suspicious": flagged,
            "ledger": ledger.verify(s, rid), "rows": rows, "simulated": any(c.order.customer.simulated for c in cases)}


@app.get("/api/recalls/{rid}/report", dependencies=[Depends(staff)])
def report(rid: int):
    with Session() as s:
        return _report(s, rid)


@app.get("/api/recalls/{rid}/report.csv", dependencies=[Depends(staff)])
def report_csv(rid: int):
    with Session() as s:
        rep = _report(s, rid)
    safe = lambda v: "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v  # no formulas in Excel
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow(["case", "name", "status", "messages", "hours_to_safe", "refund"])
    for r in rep["rows"]:
        w.writerow([r["case"], safe(r["name"]), r["status"], " ".join(r["messages"]), r["hours_to_safe"], r["refund"]])
    w.writerow([])
    w.writerow(["ledger_head", rep["ledger"]["head"]])
    return Response(f.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="recall-{rid}.csv"'})


@app.get("/api/connections", dependencies=[Depends(staff)])
def connections():
    with Session() as s:
        jobs = s.execute(select(Outbox.kind, Outbox.mode, Outbox.status, func.count(Outbox.id))
                         .group_by(Outbox.kind, Outbox.mode, Outbox.status)).all()
        failed = [{"id": o.id, "kind": o.kind, "why": o.result} for o in
                  s.scalars(select(Outbox).where(Outbox.status == "failed").limit(20))]
    metrics = os.path.join(os.path.dirname(__file__), "ml", "digits_metrics.json")
    return {"razorpay": config.RAZORPAY_ON, "razorpay_webhook": bool(config.RAZORPAY_WEBHOOK_SECRET), "hubspot": bool(config.HUBSPOT_TOKEN),
            "email": bool(config.SMTP_HOST), "n8n": bool(config.N8N_WEBHOOK_URL), "engine": config.CHASE_ENGINE,
            "jobs": [{"kind": k, "mode": m, "status": st, "count": n} for k, m, st, n in jobs], "failed": failed,
            "model": json.load(open(metrics)) if os.path.exists(metrics) else None}


@app.post("/api/jobs/{jid}/retry", dependencies=[Depends(staff)])
def retry(jid: int):
    with service.tx() as s:
        o = s.get(Outbox, jid)
        if not o or o.status != "failed":
            raise HTTPException(409, "That job is not waiting for a retry.")
        o.status, o.tries, o.next_try = "pending", 0, 0
        if o.kind == "refund":
            s.get(Case, o.case_id).refund_status = "queued"
    return {"ok": True}


@app.get("/api/stream", dependencies=[Depends(staff)])
async def stream(request: Request):
    async def gen():
        seen, idle = -1, 0
        while not await request.is_disconnected():
            if service.version != seen:
                seen, idle = service.version, 0
                yield f"data: {seen}\n\n"
            elif (idle := idle + 1) > 60:
                idle = 0
                yield ": still here\n\n"
            await asyncio.sleep(0.25)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- buyer page ----------

buyer_limit = Depends(limit("buyer", 60, 60))


def _buyer(s, token: str) -> Case:
    c = service.case_from_token(s, token)
    if not c:
        raise HTTPException(404, "This link is not valid. Open it again from your message.")
    return c


def _buyer_view(s, c: Case) -> dict:
    p, r = c.order.batch.product, s.get(Recall, c.recall_id)
    last = s.scalar(select(Proof).where(Proof.case_id == c.id).order_by(Proof.id.desc()).limit(1))
    return {"name": c.order.customer.name.split()[0], "product": p.name, "batch": r.batch_code, "hazard": r.hazard,
            "disable_step": p.disable_step, "status": c.status, "code": c.code, "refund": c.refund_status,
            "amount_paise": c.order.amount_paise, "rejected": bool(last and last.verdict == "rejected")}


@app.get("/api/r/{token}", dependencies=[buyer_limit])
def buyer_get(token: str):
    with Session() as s:
        return _buyer_view(s, _buyer(s, token))


@app.post("/api/r/{token}/opened", dependencies=[buyer_limit])
def buyer_opened(token: str):  # a POST from the page, so email link scanners do not count as a reader
    with service.tx() as s:
        c = _buyer(s, token)
        service.opened(s, c)
        return _buyer_view(s, c)


@app.post("/api/r/{token}/stopped", dependencies=[buyer_limit])
def buyer_stopped(token: str):
    with service.tx() as s:
        c = _buyer(s, token)
        service.stopped(s, c)
        return _buyer_view(s, c)


@app.post("/api/r/{token}/proof", dependencies=[Depends(limit("proof", 10, 60))])
def buyer_proof(token: str, photo: UploadFile = File(...)):
    data = photo.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "That photo is over 8 MB. Send a smaller one.")
    with service.tx() as s:
        c = _buyer(s, token)
        service.submit_proof(s, c, data)
        return _buyer_view(s, c)


@app.get("/api/r/{token}/sample", dependencies=[Depends(demo_only), Depends(limit("sample", 30, 60))])
def buyer_sample(token: str, wrong: bool = False):
    """A ready-made proof photo, so a visitor can try the reader without pen and paper."""
    with Session() as s:
        code = _buyer(s, token).code
    if wrong:
        code = f"{(int(code) + 1111) % 10000:04d}"
    rgb = make_photo(code, np.random.default_rng())
    jpg = cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])[1]
    return Response(jpg.tobytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ---------- shop (Razorpay test checkout) ----------

@app.get("/api/shop")
def shop():
    with Session() as s:
        b = s.get(Batch, seed.BAD_BATCH)
        if not b:
            raise HTTPException(404, "The shop is part of the demo.")
        return {"batch": b.code, "product": b.product.name, "price_paise": b.product.price_paise, "blocked": b.blocked,
                "live": config.RAZORPAY_ON, "key_id": config.RAZORPAY_KEY_ID}


class Buy(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(max_length=120, pattern=r"^[^@\s,;<>]+@[^@\s,;<>]+\.[A-Za-z]{2,}$")


@app.post("/api/shop/orders", dependencies=[Depends(demo_only), Depends(limit("shop", 10, 60))])
def buy(body: Buy):
    with service.tx() as s:
        b = s.get(Batch, seed.BAD_BATCH)
        if b.blocked:
            raise HTTPException(409, "This batch has been recalled, so it is off sale.")
        cu = Customer(name=body.name.strip(), email=body.email, segment="web", simulated=False)
        s.add(cu)
        s.flush()
        o = Order(customer_id=cu.id, batch_code=b.code, amount_paise=b.product.price_paise)
        s.add(o)
        s.flush()
        oid, amount = o.id, o.amount_paise
    try:
        ref = connectors.create_order(amount, f"reachall-{oid}") if config.RAZORPAY_ON else f"order_mock_{secrets.token_hex(8)}"
    except Exception as e:
        log.warning("Razorpay order failed: %s", e)
        raise HTTPException(502, "Razorpay did not accept the order. Check the test keys.") from e
    with service.tx() as s:
        s.get(Order, oid).rzp_order_id = ref
    return {"order_id": ref, "amount_paise": amount}


class Paid(BaseModel):
    order_id: str = Field(max_length=40)
    payment_id: str = Field("", max_length=40)
    signature: str = Field("", max_length=128)


@app.post("/api/shop/paid", dependencies=[Depends(demo_only), Depends(limit("paid", 20, 60))])
def paid(body: Paid):
    if config.RAZORPAY_ON:
        want = hmac.new(config.RAZORPAY_KEY_SECRET.encode(), f"{body.order_id}|{body.payment_id}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(want.encode(), body.signature.encode()):
            raise HTTPException(400, "The payment could not be verified.")
    with service.tx() as s:
        o = s.scalar(select(Order).where(Order.rzp_order_id == body.order_id))
        if not o:
            raise HTTPException(404, "Order not found.")
        service.mark_paid(s, o, body.payment_id if config.RAZORPAY_ON else f"pay_mock_{secrets.token_hex(6)}")
    return {"ok": True}


@app.post("/api/webhooks/razorpay")
async def razorpay_webhook(request: Request):
    raw = await request.body()
    if not config.RAZORPAY_WEBHOOK_SECRET:
        raise HTTPException(503, "Webhook secret is not set.")
    want = hmac.new(config.RAZORPAY_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want.encode(), request.headers.get("x-razorpay-signature", "").encode()):
        raise HTTPException(400, "Bad signature.")
    event = json.loads(raw)
    event_id = request.headers.get("x-razorpay-event-id") or hashlib.sha256(raw).hexdigest()
    return await asyncio.to_thread(_razorpay_event, event_id[:80], event)


def _razorpay_event(event_id: str, event: dict) -> dict:
    with service.tx() as s:
        if s.get(WebhookSeen, event_id):
            return {"ok": True, "duplicate": True}
        s.add(WebhookSeen(event_id=event_id))
        kind, body = event.get("event", ""), event.get("payload", {})
        if kind == "payment.captured":
            p = body["payment"]["entity"]
            o = s.scalar(select(Order).where(Order.rzp_order_id == (p.get("order_id") or "-")))
            if o and p["amount"] == o.amount_paise:
                service.mark_paid(s, o, p["id"])
        elif kind in ("refund.processed", "refund.failed"):
            r = body["refund"]["entity"]
            c = s.scalar(select(Case).join(Order, Order.id == Case.order_id).where(Order.rzp_payment_id == r["payment_id"]))
            if c and c.refund_status != "none":
                service.settle_refund(s, c, kind == "refund.processed", r["id"])
    return {"ok": True}


# ---------- automation (n8n) ----------

@app.get("/api/automation/due", dependencies=[Depends(automation)])
def automation_due(limit: int = 50):
    with Session() as s:
        return {"cases": [{"case_id": c.id, "status": c.status, "attempts": c.attempts} for c in
                          service.due(s, max(1, min(limit, 200)), simulated_only=config.DEMO_MODE)]}


@app.post("/api/automation/cases/{cid}/advance", dependencies=[Depends(automation)])
def automation_advance(cid: int):
    with service.tx() as s:
        c = s.get(Case, cid)
        if not c:
            raise HTTPException(404, "Case not found.")
        return {"case_id": cid, "did": service.advance(s, c), "status": c.status}


@app.get("/api/automation/recalls/{rid}/summary", dependencies=[Depends(automation)])
def automation_summary(rid: int):
    with Session() as s:
        rep = _report(s, rid)
    return {k: rep[k] for k in ("id", "batch", "product", "status", "buyers", "reached", "safe", "median_hours", "suspicious", "ledger")}


# ---------- demo controls ----------

class Sim(BaseModel):
    run: bool


@app.post("/api/demo/run", dependencies=[Depends(demo_only), Depends(staff)])
def demo_run(body: Sim):
    (sim.running.set if body.run else sim.running.clear)()
    service.version += 1
    return {"running": body.run}


@app.post("/api/demo/recalls/{rid}/tamper", dependencies=[Depends(demo_only), Depends(staff)])
def demo_tamper(rid: int):
    """Edits a finished record straight in the table, the way a dishonest insider would. Call again to undo."""
    with service.tx() as s:
        _recall(s, rid)
        saved = s.get(Setting, f"tamper:{rid}")
        if saved:
            eid, original = saved.value.split("|", 1)
            s.get(LedgerEntry, int(eid)).detail = original
            s.delete(saved)
            return {"tampered": False}
        e = s.scalar(select(LedgerEntry).where(LedgerEntry.recall_id == rid, LedgerEntry.kind == "message")
                     .order_by(LedgerEntry.seq).offset(5).limit(1))
        if not e:
            raise HTTPException(409, "Start the recall first, so there is a record to change.")
        s.add(Setting(key=f"tamper:{rid}", value=f"{e.id}|{e.detail}"))
        e.detail = '{"channel":"email","number":9}'
        return {"tampered": True}


@app.post("/api/demo/reset", dependencies=[Depends(demo_only), Depends(staff)])
def demo_reset():
    sim.running.clear()
    with worker.busy, service._write:
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        ALARM_SENT.clear()
        for f in os.listdir(config.UPLOAD_DIR) if os.path.isdir(config.UPLOAD_DIR) else []:
            if f.endswith(".jpg"):
                os.remove(os.path.join(config.UPLOAD_DIR, f))
        with service.tx() as s:
            seed.run(s)
    return {"ok": True}


# ---------- built web app ----------

_dist = os.environ.get("WEB_DIST") or os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist")
if os.path.isdir(_dist):
    app.mount("/assets", StaticFiles(directory=os.path.join(_dist, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        return FileResponse(os.path.join(_dist, "index.html"), headers={"Cache-Control": "no-cache"})
