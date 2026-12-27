"""Delivers the outbox. The network call happens outside the database transaction."""
import json
import logging
import threading
import time

from sqlalchemy import select, update

from . import connectors, service
from .db import Session
from .models import Case, Outbox

log = logging.getLogger("reachall.worker")
MAX_TRIES = 6
busy = threading.RLock()  # held by background work, so a demo reset never pulls tables out from under it


def recover() -> None:
    """Anything caught mid-send by a crash is tried again. Refunds carry an idempotency key."""
    with service.tx() as s:
        s.execute(update(Outbox).where(Outbox.status == "sending").values(status="pending"))


def deliver(limit: int = 400) -> int:
    with busy:
        return _deliver(limit)


def _deliver(limit: int) -> int:
    with service._write:
        s = Session()
        q = select(Outbox).where(Outbox.status == "pending", Outbox.next_try <= time.time()).order_by(Outbox.id).limit(limit)
        rows = list(s.scalars(q.with_for_update(skip_locked=True)))
        jobs = []
        for r in rows:
            r.status = "sending"
            case = s.get(Case, r.case_id) if r.case_id else None
            jobs.append((r.id, r.kind, json.loads(r.payload), bool(case and case.order.customer.simulated)))
        s.commit()
        s.close()
    results = []
    for oid, kind, p, sim in jobs:
        state = "done"
        try:
            if kind == "refund":
                mode, ref, state = connectors.refund(p, sim)
            elif kind == "message":
                mode, ref = connectors.send_message(p, sim)
            elif kind == "hubspot":
                mode, ref = connectors.hubspot_ticket(p, sim)
            else:
                mode, ref = connectors.n8n_event(p)
            results.append((oid, "ok", mode, ref, state))
        except connectors.Permanent as e:
            results.append((oid, "stop", "live", str(e)[:300], ""))
        except Exception as e:  # network trouble: try later
            log.warning("outbox %s (%s) will retry: %s", oid, kind, type(e).__name__)
            results.append((oid, "retry", "live", type(e).__name__, ""))
    if results:
        with service.tx() as s:
            for oid, how, mode, ref, state in results:
                r = s.get(Outbox, oid)
                r.tries += 1
                r.mode, r.result = mode, ref
                gave_up = how == "stop" or (how == "retry" and r.tries >= MAX_TRIES)
                r.status = "done" if how == "ok" else "failed" if gave_up else "pending"
                if how == "retry" and not gave_up:
                    r.next_try = time.time() + min(600, 5 * 2 ** r.tries)
                if r.kind == "refund":
                    case = s.get(Case, r.case_id)
                    if how == "ok" and state == "done":
                        service.settle_refund(s, case, True, ref)
                    elif how == "ok" and case.refund_status == "queued":
                        case.refund_status = "sent"  # Razorpay's webhook settles it
                    elif gave_up:
                        service.settle_refund(s, case, False, ref)
    return len(results)


def chase(simulated_only: bool = False) -> int:
    with service.tx() as s:
        cases = service.due(s, simulated_only=simulated_only)
        for c in cases:
            service.advance(s, c)
        return len(cases)
