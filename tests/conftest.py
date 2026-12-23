import os
import sys
from pathlib import Path

os.environ["DATABASE_URL"] = "sqlite:///./test_ordersaathi.db"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as c:
        c.get("/")  # sets csrf cookie
        yield c


def csrf_headers(client):
    return {"X-CSRF-Token": client.cookies.get("csrf_token", "")}


def register(client, email="shop@example.com", business="Sharma Tailors"):
    r = client.post("/api/auth/register", json={
        "business_name": business, "email": email, "password": "secret123"})
    assert r.status_code == 201, r.text
    return r


def make_customer(client, name="Priya Sharma", phone="98765 43210"):
    r = client.post("/api/customers", json={"name": name, "phone": phone},
                    headers=csrf_headers(client))
    assert r.status_code == 201, r.text
    return r.json()


def make_order(client, customer_id, **overrides):
    payload = {"customer_id": customer_id, "title": "Blouse stitching",
               "specifications": "Chest 36, waist 30", "quantity": 2,
               "unit_price": "500.00", "advance_payment": "400.00"}
    payload.update(overrides)
    r = client.post("/api/orders", json=payload, headers=csrf_headers(client))
    assert r.status_code == 201, r.text
    return r.json()
