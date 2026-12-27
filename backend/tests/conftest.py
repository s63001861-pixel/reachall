import os
import tempfile

d = tempfile.mkdtemp()
os.environ.update(DATABASE_URL=os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{d}/t.db", UPLOAD_DIR=f"{d}/up", DEMO_MODE="1",
                  SECRET_KEY="k" * 40, ADMIN_PASSWORD="demo", AUTOMATION_KEY="a" * 30, RAZORPAY_WEBHOOK_SECRET="hook")
for k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "HUBSPOT_TOKEN", "SMTP_HOST", "N8N_WEBHOOK_URL"):
    os.environ[k] = ""

import pytest
from fastapi.testclient import TestClient

from app import main, service, worker

H = {"x-requested-with": "reachall"}


@pytest.fixture(scope="session")
def client():
    with TestClient(main.app) as c:
        assert c.post("/api/login", json={"password": "demo"}).status_code == 200
        c.headers.update(H)
        yield c


@pytest.fixture
def fresh(client):
    main._hits.clear()
    assert client.post("/api/demo/reset").status_code == 200
    return client


@pytest.fixture
def buyer(fresh):
    """A real (not simulated) buyer who paid for the bad batch, plus the launched recall."""
    o = fresh.post("/api/shop/orders", json={"name": "Asha Rao", "email": "asha@test.dev"}).json()
    fresh.post("/api/shop/paid", json={"order_id": o["order_id"]})
    rid = fresh.post("/api/recalls", json={"batch": "VC20-0417", "hazard": "Can overheat and catch fire", "severity": "critical"}).json()["id"]
    cid = next(c[0] for c in fresh.get(f"/api/recalls/{rid}/wall").json()["cases"] if not c[4])
    return fresh, rid, cid, service.case_token(cid)
