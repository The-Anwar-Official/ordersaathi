"""Website-skill checks: clean errors, confirm password, India-time dates,
and the frontend pieces (toast, three languages, compact money, mobile
cards, double-click guard, number select, show/hide password)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.main import today_ist
from tests.conftest import csrf_headers, make_customer, make_order, register


def test_register_confirm_password_mismatch_is_clean_error(client):
    client.get("/")
    r = client.post("/api/auth/register", json={
        "business_name": "Mismatch Shop", "email": "mismatch@example.com",
        "password": "secret123", "confirm_password": "secret999"})
    assert r.status_code == 422
    msg = r.json()["error"]["message"]
    assert "do not match" in msg
    assert "422" not in msg and "Value error" not in msg


def test_register_with_matching_confirm_password(client):
    client.get("/")
    r = client.post("/api/auth/register", json={
        "business_name": "Match Shop", "email": "match@example.com",
        "password": "secret123", "confirm_password": "secret123"})
    assert r.status_code == 201, r.text


def test_validation_messages_are_plain_sentences(client):
    client.get("/")
    short = client.post("/api/auth/register", json={
        "business_name": "Short Shop", "email": "short@example.com",
        "password": "abc", "confirm_password": "abc"})
    assert short.status_code == 422
    msg = short.json()["error"]["message"]
    assert "Password" in msg and "8" in msg
    assert "String should" not in msg and "Value error" not in msg

    bad_email = client.post("/api/auth/register", json={
        "business_name": "Bad Email", "email": "not-an-email",
        "password": "secret123", "confirm_password": "secret123"})
    assert "valid email" in bad_email.json()["error"]["message"]

    register(client)
    bad_phone = client.post("/api/customers",
                            json={"name": "X", "phone": "abc"},
                            headers=csrf_headers(client))
    assert bad_phone.status_code == 422
    assert "valid phone" in bad_phone.json()["error"]["message"]

    c = make_customer(client)
    zero_qty = client.post("/api/orders", json={
        "customer_id": c["id"], "title": "Kurta", "quantity": 0},
        headers=csrf_headers(client))
    assert zero_qty.status_code == 422
    msg = zero_qty.json()["error"]["message"]
    assert "Quantity" in msg and "greater_than" not in msg

    missing_title = client.post("/api/orders", json={"customer_id": c["id"]},
                                headers=csrf_headers(client))
    assert missing_title.status_code == 422
    assert "fill in" in missing_title.json()["error"]["message"]


def test_today_is_india_time(client):
    assert today_ist() == datetime.now(ZoneInfo("Asia/Kolkata")).date()
    register(client)
    c = make_customer(client)
    today = today_ist()
    due_today = make_order(client, c["id"],
                           delivery_date=today.isoformat())
    due_yesterday = make_order(
        client, c["id"], title="Late order",
        delivery_date=(today - timedelta(days=1)).isoformat())
    assert due_today["overdue"] is False
    assert due_yesterday["overdue"] is True
    d = client.get("/api/dashboard").json()
    assert d["today"] == today.isoformat()
    assert d["overdue_orders"] == 1
    # A payment recorded without a date is dated today, India time.
    pay = client.post(f"/api/orders/{due_today['id']}/payments",
                      json={"amount": "100"}, headers=csrf_headers(client))
    assert pay.status_code == 201, pay.text
    assert pay.json()["paid_on"] == today.isoformat()


def test_frontend_has_website_skill_pieces(client):
    html = client.get("/").text
    # Popup/toast on every add/edit/delete, three languages
    assert 'id="toasts"' in html and "function toast(" in html
    assert "✓ Ho gaya" in html and "✕ Nahi hua" in html
    assert "✓ हो गया" in html and "✕ नहीं हुआ" in html
    assert "✓ Done" in html and "✕ Not done" in html
    # Language switch + Login/Register top right
    assert 'data-lang="hi"' in html and 'data-lang="roman"' in html
    assert "हिन्दी" in html and "Roman" in html
    assert 'id="topLogin"' in html and 'id="topRegister"' in html
    # Password show/hide + confirm password
    assert "pwToggle" in html and 'id="authPass2"' in html
    assert "confirm_password" in html
    # Compact dashboard money, exact money elsewhere
    assert "function compactINR(" in html and '"Cr"' in html and '"L"' in html
    assert "compactINR(d.outstanding_balance)" in html
    assert "inr(o.balance)" in html  # tables keep the exact amount
    # Double-click guard + form reset after save
    assert "async function busy(" in html and "btn.disabled=true" in html
    assert html.count("e.target.reset()") >= 3
    # Number input selects its value on click/focus
    assert 'input[type="number"]' in html and ".select()" in html
    # Responsive cards on small phones
    assert "table.cards" in html and "data-label" in html
    assert "@media(max-width:560px)" in html
    # No raw error code can reach the screen
    assert "Error 422" not in html
    assert "localizeError" in html
