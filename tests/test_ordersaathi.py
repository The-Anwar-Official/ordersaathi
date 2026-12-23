from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import csrf_headers, make_customer, make_order, register


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_register_login_logout(client):
    register(client)
    assert client.get("/api/auth/me").status_code == 200
    client.post("/api/auth/logout", headers=csrf_headers(client))
    assert client.get("/api/auth/me").status_code == 401
    client.get("/")
    r = client.post("/api/auth/login", json={"email": "shop@example.com",
                                             "password": "wrong-password"})
    assert r.status_code == 401
    r = client.post("/api/auth/login", json={"email": "shop@example.com",
                                             "password": "secret123"})
    assert r.status_code == 200


def test_protected_routes_require_login(client):
    assert client.get("/api/orders").status_code == 401
    assert client.get("/api/dashboard").status_code == 401


def test_customer_crud_search_and_duplicate_warning(client):
    register(client)
    c = make_customer(client)
    dup = make_customer(client, name="Priya S", phone="+91 9876543210")
    assert dup["duplicate_warning"] is True
    found = client.get("/api/customers", params={"q": "98765"}).json()
    assert found["total"] == 2
    r = client.put(f"/api/customers/{c['id']}",
                   json={"name": "Priya Verma", "phone": "98765 43210"},
                   headers=csrf_headers(client))
    assert r.json()["name"] == "Priya Verma"
    client.delete(f"/api/customers/{c['id']}", headers=csrf_headers(client))
    assert client.get("/api/customers").json()["total"] == 1


def test_order_create_balance_and_number(client):
    register(client)
    c = make_customer(client)
    o = make_order(client, c["id"])
    assert o["order_number"] == "OS-0001"
    assert o["total_price"] == "1000.00"
    assert o["amount_paid"] == "400.00"
    assert o["balance"] == "600.00"
    o2 = make_order(client, c["id"], advance_payment="0")
    assert o2["order_number"] == "OS-0002"


def test_status_transitions(client):
    register(client)
    o = make_order(client, make_customer(client)["id"])
    bad = client.patch(f"/api/orders/{o['id']}", json={"status": "Delivered"},
                       headers=csrf_headers(client))
    assert bad.status_code == 422
    for status in ["In Progress", "Ready", "Delivered"]:
        r = client.patch(f"/api/orders/{o['id']}", json={"status": status},
                         headers=csrf_headers(client))
        assert r.status_code == 200, r.text
    again = client.patch(f"/api/orders/{o['id']}", json={"status": "New"},
                         headers=csrf_headers(client))
    assert again.status_code == 422


def test_payments_overpayment_refund_and_idempotency(client):
    register(client)
    o = make_order(client, make_customer(client)["id"])
    over = client.post(f"/api/orders/{o['id']}/payments",
                       json={"amount": "700"}, headers=csrf_headers(client))
    assert over.status_code == 422
    headers = {**csrf_headers(client), "Idempotency-Key": "pay-1"}
    r1 = client.post(f"/api/orders/{o['id']}/payments",
                     json={"amount": "600", "method": "UPI"}, headers=headers)
    r2 = client.post(f"/api/orders/{o['id']}/payments",
                     json={"amount": "600", "method": "UPI"}, headers=headers)
    assert r1.status_code == 201 and r1.json()["id"] == r2.json()["id"]
    detail = client.get(f"/api/orders/{o['id']}").json()
    assert detail["balance"] == "0.00" and len(detail["payments"]) == 2
    refund = client.post(f"/api/orders/{o['id']}/payments",
                         json={"amount": "-100"}, headers=csrf_headers(client))
    assert refund.status_code == 201
    too_much = client.post(f"/api/orders/{o['id']}/payments",
                           json={"amount": "-9999"}, headers=csrf_headers(client))
    assert too_much.status_code == 422


def test_cancelled_order_only_refunds(client):
    register(client)
    o = make_order(client, make_customer(client)["id"])
    client.patch(f"/api/orders/{o['id']}", json={"status": "Cancelled"},
                 headers=csrf_headers(client))
    r = client.post(f"/api/orders/{o['id']}/payments", json={"amount": "100"},
                    headers=csrf_headers(client))
    assert r.status_code == 422
    r = client.post(f"/api/orders/{o['id']}/payments", json={"amount": "-400"},
                    headers=csrf_headers(client))
    assert r.status_code == 201


def test_search_filter_pagination_overdue(client):
    register(client)
    c = make_customer(client)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    make_order(client, c["id"], title="Kurta", delivery_date=yesterday)
    make_order(client, c["id"], title="Saree fall")
    make_order(client, c["id"], title="Kurta pajama")
    assert client.get("/api/orders", params={"q": "kurta"}).json()["total"] == 2
    assert client.get("/api/orders", params={"overdue": True}).json()["total"] == 1
    page = client.get("/api/orders", params={"page": 2, "page_size": 2}).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    assert client.get("/api/orders", params={"status": "Ready"}).json()["total"] == 0


def test_cross_business_isolation(client):
    register(client)
    c = make_customer(client)
    o = make_order(client, c["id"])
    with TestClient(app) as other:
        other.get("/")
        register(other, email="other@example.com", business="Other Shop")
        assert other.get("/api/orders").json()["total"] == 0
        assert other.get(f"/api/orders/{o['id']}").status_code == 404
        assert other.get(f"/api/customers/{c['id']}").status_code == 404
        assert other.patch(f"/api/orders/{o['id']}", json={"status": "Cancelled"},
                           headers=csrf_headers(other)).status_code == 404
        assert other.post(f"/api/orders/{o['id']}/payments", json={"amount": "1"},
                          headers=csrf_headers(other)).status_code == 404
        assert other.get(f"/api/orders/{o['id']}/whatsapp").status_code == 404


def test_dashboard_calculations(client):
    register(client)
    c = make_customer(client)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    make_order(client, c["id"], delivery_date=yesterday)
    o2 = make_order(client, c["id"], advance_payment="1000")
    client.patch(f"/api/orders/{o2['id']}", json={"status": "In Progress"},
                 headers=csrf_headers(client))
    client.patch(f"/api/orders/{o2['id']}", json={"status": "Ready"},
                 headers=csrf_headers(client))
    d = client.get("/api/dashboard").json()
    assert d["active_orders"] == 2
    assert d["counts"]["Ready"] == 1 and d["counts"]["New"] == 1
    assert d["overdue_orders"] == 1
    assert d["outstanding_balance"] == "600.00"
    assert d["payments_collected"] == "1400.00"


def test_whatsapp_message(client):
    register(client)
    o = make_order(client, make_customer(client)["id"])
    data = client.get(f"/api/orders/{o['id']}/whatsapp").json()
    assert "OS-0001" in data["message"] and "₹600.00" in data["message"]
    assert data["url"].startswith("https://wa.me/919876543210?text=")


def test_validation_and_csrf(client):
    register(client)
    bad = client.post("/api/customers", json={"name": "X", "phone": "abc"},
                      headers=csrf_headers(client))
    assert bad.status_code == 422
    no_csrf = client.post("/api/customers", json={"name": "X", "phone": "9876543210"})
    assert no_csrf.status_code == 403
