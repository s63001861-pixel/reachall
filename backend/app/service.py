"""Recall rules: who gets contacted, when, on what channel, and what counts as safe."""
import hashlib
import hmac
import json
import os
import random
import secrets
import threading
from contextlib import contextmanager

import cv2
import numpy as np
from sqlalchemy import func, select

from . import config, ledger
from .clock import now
from .db import Session
from .ml import channels, code_reader
from .models import (Attempt, Batch, Case, ChannelStat, Complaint, Customer, Order, Outbox, Proof, Recall)

HOUR = 3600
#            first wait, messages before a human calls
PACE = {"critical": (4 * HOUR, 3), "high": (12 * HOUR, 4), "moderate": (24 * HOUR, 4)}
MAX_MESSAGES = 10
NEAR_DUPLICATE_BITS = 16  # of 256
MAX_PROOFS = 8
_rng = random.SystemRandom()


class Rule(Exception):
    """A request that breaks a rule. The message is shown to the person."""


# One writer at a time inside this process; the database constraints cover other processes.
_write = threading.RLock()
version = 0


@contextmanager
def tx():
    global version
    with _write:
        s = Session()
        try:
            yield s
            s.commit()
            version += 1
        except BaseException:
            s.rollback()
            raise
        finally:
            s.close()


def case_token(case_id: int) -> str:
    sig = hmac.new(config.SECRET_KEY.encode(), f"case:{case_id}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{case_id}-{sig}"


def case_from_token(s, token: str) -> Case | None:
    cid = token.split("-")[0]
    if not (cid.isascii() and cid.isdigit() and len(cid) < 10) or not hmac.compare_digest(token.encode(), case_token(int(cid)).encode()):
        return None
    return s.get(Case, int(cid))


def queue(s, key: str, kind: str, payload: dict, case_id: int | None = None) -> None:
    if not s.scalar(select(Outbox.id).where(Outbox.key == key)):
        s.add(Outbox(key=key, kind=kind, case_id=case_id, payload=json.dumps(payload)))
        s.flush()


def n8n(s, key: str, event: str, head: str = "", **data) -> None:
    queue(s, f"n8n:{key}", "n8n", {"event": event, "ledger_head": head, **data})


# ---------- launch ----------

def _add_case(s, recall: Recall, order: Order) -> Case:
    c = Case(recall_id=recall.id, order_id=order.id, code=f"{secrets.randbelow(10000):04d}",
             next_action_at=now(s), updated_at=now(s))
    s.add(c)
    s.flush()
    return c


def launch(s, batch_code: str, hazard: str, severity: str) -> Recall:
    batch = s.get(Batch, batch_code)
    if not batch:
        raise Rule("That batch number does not exist.")
    if s.scalar(select(Recall.id).where(Recall.batch_code == batch_code)):
        raise Rule("This batch is already being recalled.")
    orders = s.scalars(select(Order).where(Order.batch_code == batch_code, Order.status == "paid")).all()
    batch.blocked = True  # stops new sales in the same transaction
    r = Recall(batch_code=batch_code, hazard=hazard, severity=severity, created_at=now(s))
    s.add(r)
    s.flush()
    for o in orders:
        _add_case(s, r, o)
    e = ledger.append(s, r.id, "launched", now(s), batch=batch_code, hazard=hazard, severity=severity, buyers=len(orders))
    n8n(s, f"launched:{r.id}", "recall.launched", e.hash, recall_id=r.id, batch=batch_code, severity=severity,
        hazard=hazard, buyers=len(orders))
    return r


def mark_paid(s, order: Order, payment_id: str) -> None:
    if order.status != "created":
        return
    order.status, order.rzp_payment_id = "paid", payment_id
    s.flush()
    # paid just as the recall started: this buyer must be chased too
    r = s.scalar(select(Recall).where(Recall.batch_code == order.batch_code))
    if r:
        c = _add_case(s, r, order)
        r.status, r.closed_at = "active", None
        ledger.append(s, r.id, "added", now(s), c.id, why="payment arrived after launch")


# ---------- chase loop ----------

CHASED = ("unreached", "contacted", "opened", "stopped", "escalated")


def due(s, limit: int = 500, simulated_only: bool = False) -> list[Case]:
    q = (select(Case).join(Recall, Recall.id == Case.recall_id).join(Order, Order.id == Case.order_id)
         .join(Customer, Customer.id == Order.customer_id)
         .where(Recall.status == "active", Case.status.in_(CHASED), Case.next_action_at <= now(s)))
    if simulated_only:  # a sped-up clock may send a real person the first message, never a burst of reminders
        q = q.where((Customer.simulated.is_(True)) | (Case.attempts == 0))
    return list(s.scalars(q.order_by(Case.next_action_at).limit(limit)))


def _score(s, segment: str, channel: str, won: bool) -> None:
    st = s.get(ChannelStat, (segment, channel))
    if not st:
        st = ChannelStat(segment=segment, channel=channel, wins=0, losses=0)
        s.add(st)
    if won:
        st.wins += 1
    else:
        st.losses += 1
    s.flush()


def _message(case: Case, recall: Recall) -> dict:
    p = case.order.batch.product
    link = f"{config.PUBLIC_URL}/r/{case_token(case.id)}"
    return {
        "subject": f"Safety recall: stop using your {p.name}",
        "body": (f"Hi {case.order.customer.name},\n\nPlease stop using your {p.name} (batch {recall.batch_code}) now.\n"
                 f"Why: {recall.hazard}\n\nOpen this page to confirm and get your full refund:\n{link}\n\n"
                 "We will never ask for your card number, UPI PIN or a payment."),
    }


def advance(s, case: Case) -> str:
    """Do the next step for one buyer. Returns what was done."""
    t = now(s)
    recall = s.get(Recall, case.recall_id)
    if case.status not in CHASED or recall.status != "active" or case.next_action_at > t:
        return "nothing due"
    cust = case.order.customer
    past = list(s.scalars(select(Attempt).where(Attempt.case_id == case.id).order_by(Attempt.number)))
    for a in past:
        if a.outcome == "waiting":
            a.outcome = "ignored"
            if a.number <= PACE[recall.severity][1]:
                _score(s, cust.segment, a.channel, False)
    wait, patience = PACE[recall.severity]
    if case.attempts >= MAX_MESSAGES:
        case.next_action_at = t + 3650 * 24 * HOUR  # stays on the human call list
        return "message limit reached"
    did = ""
    if case.attempts >= patience and case.status != "escalated":
        case.status = "escalated"
        e = ledger.append(s, recall.id, "escalated", t, case.id, after=case.attempts)
        queue(s, f"hubspot:{case.id}", "hubspot", {
            "subject": f"Call {cust.name}: recalled {case.order.batch.product.name}",
            "body": f"No proof of safety after {case.attempts} messages. Phone: {cust.phone or 'none'}. Hazard: {recall.hazard}. "
                    f"Batch {recall.batch_code}, case {case.id}."}, case.id)
        if not cust.simulated:
            n8n(s, f"escalated:{case.id}", "case.escalated", e.hash, recall_id=recall.id, case_id=case.id,
                severity=recall.severity, attempts=case.attempts)
        did = "escalated to a person"
    if not did or cust.simulated is False:
        answered = [a.channel for a in past if a.outcome == "answered"]
        if not cust.simulated:
            channel = "email"  # the only channel with a live sender
        elif answered:
            channel = answered[-1]
        else:
            stats = {x.channel: (x.wins, x.losses) for x in
                     s.scalars(select(ChannelStat).where(ChannelStat.segment == cust.segment))}
            channel = channels.pick(stats, [a.channel for a in past], _rng)
        case.attempts += 1
        s.add(Attempt(case_id=case.id, number=case.attempts, channel=channel, sent_at=t))
        ledger.append(s, recall.id, "message", t, case.id, channel=channel, number=case.attempts)
        to = cust.email if channel == "email" else cust.phone
        queue(s, f"message:{case.id}:{case.attempts}", "message",
              {"channel": channel, "to": to, **_message(case, recall)}, case.id)
        if case.status == "unreached":
            case.status = "contacted"
        did = did or f"sent {channel}"
    gap = 24 * HOUR if case.status == "escalated" else wait * 1.5 ** (case.attempts - 1)
    case.next_action_at, case.updated_at = t + gap, t
    s.flush()
    return did


# ---------- buyer ----------

def opened(s, case: Case) -> None:
    t = now(s)
    a = s.scalar(select(Attempt).where(Attempt.case_id == case.id).order_by(Attempt.number.desc()).limit(1))
    if a and a.outcome == "waiting":
        a.outcome = "answered"
        if case.status == "contacted":
            _score(s, case.order.customer.segment, a.channel, True)
    if case.status in ("unreached", "contacted", "escalated"):
        case.status, case.updated_at = "opened", t
        case.next_action_at = max(case.next_action_at, t + 6 * HOUR)
        ledger.append(s, case.recall_id, "opened", t, case.id)


def stopped(s, case: Case) -> None:
    if case.status in ("unreached", "contacted", "opened", "escalated"):
        opened(s, case)
        t = now(s)
        case.status, case.updated_at = "stopped", t
        case.next_action_at = max(case.next_action_at, t + 24 * HOUR)
        ledger.append(s, case.recall_id, "stopped_using", t, case.id)


def submit_proof(s, case: Case, data: bytes) -> Proof:
    if case.status in ("safe", "review"):
        raise Rule("Your photo is already in. Nothing more to do.")
    if s.scalar(select(func.count(Proof.id)).where(Proof.case_id == case.id)) >= MAX_PROOFS:
        raise Rule("Too many photos for this order. Our team will contact you.")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None or min(img.shape[:2]) < 200:
        raise Rule("We could not open that photo. Use a JPG or PNG at least 200 pixels wide.")
    stopped(s, case)
    big = max(img.shape[:2])
    if big > 1600:
        img = cv2.resize(img, None, fx=1600 / big, fy=1600 / big, interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    read, ph = code_reader.read_code(rgb), code_reader.photo_hash(rgb)
    twin = next((cid for cid, other in s.execute(select(Proof.case_id, Proof.phash).where(Proof.case_id != case.id))
                 if code_reader.hash_distance(ph, other) <= NEAR_DUPLICATE_BITS), None)
    if twin:
        verdict, reason = "review", f"Same photo as case {twin}"
    elif read.code != case.code:
        sure = read.code and read.confidence >= config.MISMATCH_CONFIDENCE
        verdict = "review"
        reason = f"Photo shows {read.code}, expected {case.code}" if sure else "Could not read the code clearly"
    elif read.confidence < config.AUTO_ACCEPT_CONFIDENCE:
        verdict, reason = "review", "Could not read the code clearly"
    elif case.order.amount_paise > config.AUTO_REFUND_LIMIT_PAISE:
        verdict, reason = "review", "Code matches, but the refund is above the automatic limit"
    else:
        verdict, reason = "accepted", "Code matches"
    # Re-encoding drops location and other hidden data from the buyer's file.
    os.makedirs(config.UPLOAD_DIR, exist_ok=True)
    name = f"{case.id}-{secrets.token_hex(8)}.jpg"
    encoded = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
    with open(os.path.join(config.UPLOAD_DIR, name), "wb") as f:
        f.write(encoded)
    t = now(s)
    p = Proof(case_id=case.id, file=name, phash=ph, read_code=read.code or "", confidence=read.confidence,
              verdict=verdict, reason=reason, decided_by="auto" if verdict == "accepted" else "", created_at=t)
    s.add(p)
    s.flush()
    ledger.append(s, case.recall_id, "proof", t, case.id, verdict=verdict, reason=reason,
                  photo_sha256=hashlib.sha256(encoded).hexdigest())
    if verdict == "accepted":
        _safe(s, case, "auto")
    else:
        case.status, case.updated_at = "review", t
    return p


def _safe(s, case: Case, by: str) -> None:
    t = now(s)
    case.status, case.updated_at = "safe", t
    ledger.append(s, case.recall_id, "safe", t, case.id, by=by)
    if case.refund_status == "none":
        case.refund_status = "queued"
        queue(s, f"refund:{case.order_id}", "refund", {"case_id": case.id, "payment_id": case.order.rzp_payment_id,
                                                     "amount_paise": case.order.amount_paise}, case.id)
    s.flush()
    recall = s.get(Recall, case.recall_id)
    if not s.scalar(select(func.count(Case.id)).where(Case.recall_id == recall.id, Case.status != "safe")):
        recall.status, recall.closed_at = "closed", t
        e = ledger.append(s, recall.id, "closed", t)
        n8n(s, f"closed:{recall.id}:{e.seq}", "recall.closed", e.hash, recall_id=recall.id)


def decide(s, proof_id: int, accept: bool, by: str) -> Proof:
    p = s.get(Proof, proof_id)
    case = p and s.get(Case, p.case_id)
    if not p or p.verdict != "review" or case.status != "review":
        raise Rule("This photo has already been decided.")
    p.verdict, p.decided_by = ("accepted" if accept else "rejected"), by
    ledger.append(s, case.recall_id, "review", now(s), case.id, accepted=accept, by=by)
    if accept:
        _safe(s, case, by)
    else:  # back into the chase, with a new code so the old photo cannot be sent again
        case.status, case.code, case.next_action_at = "stopped", f"{secrets.randbelow(10000):04d}", now(s)
        case.updated_at = now(s)
    return p


def settle_refund(s, case: Case, ok: bool, ref: str) -> None:
    if case.refund_status == "done":
        return
    case.refund_status = "done" if ok else "failed"
    if ok:
        case.order.status = "refunded"
    ledger.append(s, case.recall_id, "refund", now(s), case.id, ok=ok, reference=ref,
                  amount_paise=case.order.amount_paise)


# ---------- radar ----------

def radar_rows(s) -> list[dict]:
    from .ml import radar
    sold = dict(s.execute(select(Order.batch_code, func.count(Order.id)).where(Order.status != "created")
                          .group_by(Order.batch_code)).all())
    count = dict(s.execute(select(Complaint.batch_code, func.count(Complaint.id)).group_by(Complaint.batch_code)).all())
    danger = dict(s.execute(select(Complaint.batch_code, func.count(Complaint.id)).where(Complaint.severity == 3)
                            .group_by(Complaint.batch_code)).all())
    recalled = dict(s.execute(select(Recall.batch_code, Recall.id)).all())
    rows = [{"batch": b.code, "product": b.product.name, "sold": sold.get(b.code, 0), "complaints": count.get(b.code, 0),
             "danger": danger.get(b.code, 0)} for b in s.scalars(select(Batch))]
    return [{**r, "recall_id": recalled.get(r["batch"])} for r in radar.scan(rows)] if rows else []
