"""The live code paths, against stand-in responses."""
import hashlib
import hmac
import json

import httpx
import pytest

from app import config, connectors


@pytest.fixture
def calls(monkeypatch):
    seen, replies = [], []

    def post(url, **kw):
        seen.append((url, kw))
        status, body = replies.pop(0)
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))
    monkeypatch.setattr(connectors.httpx, "post", post)
    monkeypatch.setattr(config, "RAZORPAY_ON", True)
    return seen, replies


JOB = {"payment_id": "pay_real1", "amount_paise": 149900, "case_id": 7}


def test_refund_uses_the_same_idempotency_key_every_time(calls):
    seen, replies = calls
    replies += [(200, {"id": "rfnd_1", "status": "pending"}), (200, {"id": "rfnd_1", "status": "processed"})]
    assert connectors.refund(JOB, False) == ("live", "rfnd_1", "sent")
    assert connectors.refund(JOB, False) == ("live", "rfnd_1", "done")
    assert seen[0][0].endswith("/payments/pay_real1/refund") and seen[0][1]["json"]["amount"] == 149900
    assert len({c[1]["headers"]["X-Refund-Idempotency"] for c in seen}) == 1


def test_simulated_buyers_never_reach_the_network(calls, monkeypatch):
    monkeypatch.setattr(config, "HUBSPOT_TOKEN", "x")
    monkeypatch.setattr(config, "SMTP_HOST", "mail")
    assert connectors.refund(JOB, True)[0] == "mock"
    assert connectors.hubspot_ticket({"subject": "s", "body": "b"}, True)[0] == "mock"
    assert connectors.send_message({"channel": "email", "to": "a@example.com"}, True)[0] == "mock"
    assert calls[0] == []


def test_busy_service_is_retried_but_a_refusal_is_not(calls):
    _, replies = calls
    replies += [(503, {}), (400, {"error": "bad"})]
    with pytest.raises(httpx.HTTPStatusError):
        connectors.refund(JOB, False)
    with pytest.raises(connectors.Permanent):
        connectors.refund(JOB, False)


def test_n8n_event_is_signed(calls, monkeypatch):
    seen, replies = calls
    monkeypatch.setattr(config, "N8N_WEBHOOK_URL", "http://n8n/x")
    monkeypatch.setattr(config, "N8N_SIGNING_SECRET", "sec")
    replies.append((200, {}))
    connectors.n8n_event({"event": "recall.closed", "recall_id": 1})
    b = seen[0][1]["json"]
    assert b["signature"] == hmac.new(b"sec", f"{b['timestamp']}.{b['payload']}".encode(), hashlib.sha256).hexdigest()
    assert json.loads(b["payload"])["recall_id"] == 1
