import hashlib
import hmac
import json
import random

import cv2
import numpy as np
from sqlalchemy import func, select

from app import service, sim, worker
from app.db import Session
from app.ml import channels, radar
from app.ml.fake_photo import make_photo
from app.models import Case, LedgerEntry, Outbox

RNG = np.random.default_rng(1)


def jpg(code, seed=1):
    """A photo the reader is sure about (unclear ones are covered by the review tests)."""
    from app.ml.code_reader import read_code
    for i in range(60):
        img = make_photo(code, np.random.default_rng(seed + 100 * i))
        r = read_code(cv2.imdecode(cv2.imencode(".jpg", img)[1], 1))
        if r.code == code and r.confidence > 0.92:
            break
    return cv2.imencode(".jpg", img[..., ::-1])[1].tobytes()


def send(c, token, data):
    return c.post(f"/api/r/{token}/proof", files={"photo": ("p.jpg", data, "image/jpeg")})


def code_of(cid):
    with Session() as s:
        return s.get(Case, cid).code


def count(kind, cid):
    with Session() as s:
        return s.scalar(select(func.count(Outbox.id)).where(Outbox.kind == kind, Outbox.case_id == cid))


def test_radar_flags_only_the_bad_batch(fresh):
    rows = fresh.get("/api/overview").json()["radar"]
    assert [r["batch"] for r in rows if r["level"] == "alarm"] == ["VC20-0417"]


def test_radar_false_alarms_are_rare():
    rng, alarms = np.random.default_rng(0), 0
    for _ in range(400):
        rows = [{"batch": str(i), "product": i // 4, "sold": 120, "complaints": int(rng.poisson(1.5)), "danger": 1} for i in range(12)]
        alarms += any(r["level"] == "alarm" for r in radar.scan(rows))
    assert alarms / 400 < 0.03


def test_channel_picker_learns_and_never_repeats_a_failure():
    rng = random.Random(0)
    stats = {"email": (2, 40), "sms": (30, 10), "whatsapp": (3, 40)}
    assert sum(channels.pick(stats, [], rng) == "sms" for _ in range(200)) > 190
    assert all(channels.pick(stats, ["sms"], rng) != "sms" for _ in range(100))


def test_launch_finds_every_buyer_and_stops_sales(buyer):
    c, rid, _, _ = buyer
    assert len(c.get(f"/api/recalls/{rid}/wall").json()["cases"]) == 201
    assert c.post("/api/shop/orders", json={"name": "Late One", "email": "l@test.dev"}).status_code == 409
    again = c.post("/api/recalls", json={"batch": "VC20-0417", "hazard": "Again again", "severity": "high"})
    assert again.status_code == 409


def test_payment_that_lands_after_launch_is_still_chased(fresh):
    o = fresh.post("/api/shop/orders", json={"name": "Just Paid", "email": "j@test.dev"}).json()
    rid = fresh.post("/api/recalls", json={"batch": "VC20-0417", "hazard": "Can catch fire", "severity": "critical"}).json()["id"]
    fresh.post("/api/shop/paid", json={"order_id": o["order_id"]})
    assert len(fresh.get(f"/api/recalls/{rid}/wall").json()["cases"]) == 201


def test_good_photo_leads_to_exactly_one_refund(buyer):
    c, rid, cid, tok = buyer
    r = send(c, tok, jpg(code_of(cid), 3)).json()
    assert r["status"] == "safe"
    assert send(c, tok, jpg(code_of(cid), 4)).status_code == 409
    worker.deliver(); worker.deliver()
    assert count("refund", cid) == 1
    assert c.get(f"/api/cases/{cid}").json()["refund"] == "done"


def test_wrong_code_and_reused_photo_go_to_a_person(buyer):
    c, rid, cid, tok = buyer
    wrong = f"{(int(code_of(cid)) + 1111) % 10000:04d}"
    data = jpg(wrong, 5)
    assert send(c, tok, data).json()["status"] == "review"
    assert count("refund", cid) == 0
    p = c.get("/api/reviews").json()[0]
    assert c.post(f"/api/reviews/{p['id']}", json={"accept": False}).status_code == 200
    assert code_of(cid) != wrong
    other = next(x[0] for x in c.get(f"/api/recalls/{rid}/wall").json()["cases"] if x[0] != cid)
    img = cv2.convertScaleAbs(cv2.imdecode(np.frombuffer(data, np.uint8), 1), alpha=1.05, beta=5)
    assert send(c, service.case_token(other), cv2.imencode(".jpg", img)[1].tobytes()).json()["status"] == "review"
    assert "Same photo" in c.get("/api/reviews").json()[-1]["reason"]


def test_different_photos_are_not_called_duplicates():
    from app.ml.code_reader import hash_distance, photo_hash
    hs = [photo_hash(make_photo(f"{i:04d}", RNG)) for i in range(150)]
    close = sum(hash_distance(a, b) <= service.NEAR_DUPLICATE_BITS for i, a in enumerate(hs) for b in hs[:i])
    assert close == 0


def test_bad_uploads_and_links(buyer):
    c, _, cid, tok = buyer
    assert send(c, tok, b"not an image").status_code == 409
    assert c.get(f"/api/r/{cid}-{'0' * 32}").status_code == 404
    assert c.get("/api/r/abc").status_code == 404
    assert c.get(f"/api/r/{cid}-é").status_code == 404


def test_silence_escalates_to_a_human(buyer):
    c, _, cid, _ = buyer
    for _ in range(4):
        with service.tx() as s:
            case = s.get(Case, cid)
            case.next_action_at = 0
            service.advance(s, case)
    with Session() as s:
        assert s.get(Case, cid).status == "escalated"
    assert count("hubspot", cid) == 1


def test_sped_up_clock_sends_a_real_person_one_message_only(buyer):
    _, _, cid, _ = buyer
    for _ in range(12):
        sim.step(6)
    assert count("message", cid) == 1


def test_editing_history_is_detected(buyer):
    c, rid, cid, tok = buyer
    sim.step()
    get = lambda: c.get(f"/api/recalls/{rid}/report").json()["ledger"]["ok"]
    assert get()
    c.post(f"/api/demo/recalls/{rid}/tamper")
    assert not get()
    c.post(f"/api/demo/recalls/{rid}/tamper")
    assert get()
    with service.tx() as s:  # marking a case safe behind the ledger's back is caught as well
        s.get(Case, cid).status = "safe"
    assert not get()
    with service.tx() as s:
        s.get(Case, cid).status = "contacted"
        s.delete(s.scalar(select(LedgerEntry).where(LedgerEntry.recall_id == rid).order_by(LedgerEntry.seq).offset(3).limit(1)))
    assert not get()


def test_razorpay_webhook_is_verified_and_deduplicated(buyer):
    c, _, cid, tok = buyer
    send(c, tok, jpg(code_of(cid), 3))
    with service.tx() as s:
        case = s.get(Case, cid)
        case.refund_status = "sent"
        pay = case.order.rzp_payment_id
        for o in s.scalars(select(Outbox).where(Outbox.case_id == cid)):
            o.status = "done"
    raw = json.dumps({"event": "refund.processed", "payload": {"refund": {"entity": {"id": "rfnd_1", "payment_id": pay}}}}).encode()
    sig = hmac.new(b"hook", raw, hashlib.sha256).hexdigest()
    post = lambda sg: c.post("/api/webhooks/razorpay", content=raw, headers={"x-razorpay-signature": sg, "x-razorpay-event-id": "e1"})
    assert post("bad").status_code == 400
    assert post(sig).json() == {"ok": True}
    assert post(sig).json()["duplicate"]
    assert c.get(f"/api/cases/{cid}").json()["refund"] == "done"


def test_doors_are_locked(buyer):
    c, rid, _, _ = buyer
    from fastapi.testclient import TestClient
    from app.main import app
    anon = TestClient(app)
    for path in ("/api/overview", f"/api/recalls/{rid}/report", "/api/reviews", "/api/proofs/1/photo", "/api/stream"):
        assert anon.get(path).status_code == 401, path
    assert anon.get("/api/automation/due").status_code == 401
    assert c.post("/api/recalls", json={}, headers={"x-requested-with": ""}).status_code == 403


def test_automation_api_moves_a_case_once(buyer):
    c, _, cid, _ = buyer
    k = {"x-automation-key": "a" * 30}
    due = c.get("/api/automation/due", headers=k).json()["cases"]
    assert due
    first = c.post(f"/api/automation/cases/{cid}/advance", headers=k).json()
    assert first["did"] == "sent email"
    assert c.post(f"/api/automation/cases/{cid}/advance", headers=k).json()["did"] == "nothing due"


def test_full_simulation_reaches_almost_everyone(buyer):
    c, rid, _, _ = buyer
    for _ in range(150):
        sim.step()
        for p in c.get("/api/reviews").json():
            honest = p["read"] == p["expected"] or p["reason"].startswith("Could not")
            c.post(f"/api/reviews/{p['id']}", json={"accept": honest and not p["twin_proof"]})
    while worker.deliver():
        pass
    r = c.get(f"/api/recalls/{rid}/report").json()
    print({k: v for k, v in r.items() if k != "rows"})
    assert r["ledger"]["ok"] and r["safe"] >= 180 and r["suspicious"] >= 3
    assert r["refunded_paise"] == r["safe"] * 149900


def test_sample_photo_passes_and_wrong_sample_does_not(buyer):
    c, _, cid, token = buyer
    assert c.post(f"/api/r/{token}/stopped").status_code == 200
    bad = c.get(f"/api/r/{token}/sample?wrong=true")
    assert bad.headers["content-type"] == "image/jpeg"
    r = c.post(f"/api/r/{token}/proof", files={"photo": ("s.jpg", bad.content, "image/jpeg")}).json()
    assert r["status"] != "safe"
