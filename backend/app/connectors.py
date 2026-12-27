"""Outside services. Each one runs in mock mode until its keys are set, and simulated
buyers ALWAYS use mock mode, so a demo can never message or refund a stranger."""
import hashlib
import hmac
import json
import smtplib
import time
from email.message import EmailMessage

import httpx

from . import config

RZP = "https://api.razorpay.com/v1"
HUBSPOT = "https://api.hubapi.com"


class Permanent(Exception):
    """Retrying will not help."""


def _check(r: httpx.Response) -> dict:
    if r.status_code in (408, 409, 425, 429) or r.status_code >= 500:
        r.raise_for_status()
    if r.status_code >= 400:
        raise Permanent(f"{r.status_code}: {r.text[:200]}")
    return r.json() if r.content else {}


def send_message(p: dict, simulated: bool) -> tuple[str, str]:
    if simulated or p["channel"] != "email" or not config.SMTP_HOST:
        return "mock", f"{p['channel']} to {p['to']}"
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = config.MAIL_FROM, p["to"], p["subject"]
    m.set_content(p["body"])
    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20) as srv:
            srv.starttls()
            srv.login(config.SMTP_USER, config.SMTP_PASSWORD)
            srv.send_message(m)
    except (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused) as e:
        raise Permanent(type(e).__name__) from e
    return "live", f"email to {p['to']}"


def refund(p: dict, simulated: bool) -> tuple[str, str, str]:
    """Returns mode, reference, state (done | sent). The idempotency header makes retries safe."""
    if simulated or not config.RAZORPAY_ON or p["payment_id"].startswith("pay_mock"):
        return "mock", f"rfnd_mock_{p['case_id']}", "done"
    data = _check(httpx.post(f"{RZP}/payments/{p['payment_id']}/refund", timeout=20,
                             auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET),
                             headers={"X-Refund-Idempotency": f"reachall-refund-{p['payment_id']}"},
                             json={"amount": p["amount_paise"], "notes": {"recall_case": str(p["case_id"])}}))
    if data.get("status") == "failed":
        raise Permanent("Razorpay reported the refund as failed")
    return "live", data["id"], "done" if data.get("status") == "processed" else "sent"


def create_order(amount_paise: int, receipt: str) -> str:
    return _check(httpx.post(f"{RZP}/orders", timeout=20, auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET),
                             json={"amount": amount_paise, "currency": "INR", "receipt": receipt}))["id"]


def hubspot_ticket(p: dict, simulated: bool) -> tuple[str, str]:
    if simulated or not config.HUBSPOT_TOKEN:
        return "mock", f"ticket: {p['subject']}"
    h = {"Authorization": f"Bearer {config.HUBSPOT_TOKEN}"}
    data = _check(httpx.post(f"{HUBSPOT}/crm/v3/objects/tickets", timeout=20, headers=h, json={"properties": {
        "subject": p["subject"], "content": p["body"], "hs_pipeline": "0", "hs_pipeline_stage": "1",
        "hs_ticket_priority": "HIGH"}}))
    return "live", f"ticket {data['id']}"


def n8n_event(p: dict) -> tuple[str, str]:
    if not config.N8N_WEBHOOK_URL:
        return "mock", p["event"]
    # The signed text travels as a string, so JSON re-formatting on the way cannot break the signature.
    text, ts = json.dumps(p, sort_keys=True), str(int(time.time()))
    sig = hmac.new(config.N8N_SIGNING_SECRET.encode(), f"{ts}.{text}".encode(), hashlib.sha256).hexdigest()
    r = httpx.post(config.N8N_WEBHOOK_URL, timeout=20, json={"timestamp": ts, "payload": text, "signature": sig})
    if r.status_code >= 500 or r.status_code == 429:
        r.raise_for_status()
    if r.status_code >= 400:
        raise Permanent(f"n8n answered {r.status_code}")
    return "live", p["event"]
