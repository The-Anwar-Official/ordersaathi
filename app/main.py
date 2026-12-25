"""OrderSaathi API. Tenant isolation: every business-owned query is scoped
by the authenticated user's business_id on the server side."""
import os
import re
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from .db import Base, engine, get_db
from .models import Business, Customer, Order, Payment, Session, User
from .schemas import (TRANSITIONS, BusinessIn, CustomerIn, LoginIn, OrderIn,
                      OrderPatch, PaymentIn, RegisterIn)
from .security import hash_password, new_token, token_hash, verify_password

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").lower() in (
    "1", "true", "yes")
SESSION_DAYS = 30
IST = ZoneInfo("Asia/Kolkata")


def today_ist() -> date:
    """Today in India time. The server clock is UTC, so the server's own date would
    lag a day behind India between midnight and 5:30 AM IST — overdue and
    'today' must follow the shop's day, not the server's."""
    return datetime.now(IST).date()

app = FastAPI(title="OrderSaathi", version="1.0.0",
              description="Order management for Indian small businesses.")

origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins,
                       allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code,
                        content={"error": {"code": exc.status_code, "message": str(exc.detail)}})


FIELD_LABELS = {
    "business_name": "Shop name", "email": "Email", "password": "Password",
    "confirm_password": "Confirm password", "phone": "Phone", "name": "Name",
    "title": "Order", "quantity": "Quantity", "unit_price": "Price per piece",
    "total_price": "Order total", "advance_payment": "Advance received",
    "delivery_date": "Delivery date", "amount": "Payment amount",
    "customer_id": "Customer", "status": "Status", "method": "Method",
    "notes": "Notes", "address": "Address", "category": "Category",
    "specifications": "Measurements / specifications",
}


def clean_validation_message(err: dict) -> str:
    """Turn a raw pydantic error into one plain sentence for the shop owner.
    The screen must never show a raw error code or field jargon."""
    loc = [str(p) for p in err.get("loc", []) if p != "body"]
    field = loc[-1] if loc else ""
    label = FIELD_LABELS.get(field, field.replace("_", " ").capitalize())
    msg = str(err.get("msg", "")).removeprefix("Value error, ").strip()
    etype = err.get("type", "")
    ctx = err.get("ctx") or {}
    if "Passwords do not match" in msg:
        return msg
    if msg.startswith("Enter a valid") or msg.startswith("Status must be"):
        return msg
    if etype == "missing":
        return f"Please fill in: {label}" if label else "Please fill in all fields"
    if etype == "string_too_short":
        return f"{label} must be at least {ctx.get('min_length', '')} characters".replace("  ", " ")
    if etype == "string_too_long":
        return f"{label} is too long"
    if etype in ("greater_than_equal", "greater_than"):
        return f"{label} must be at least {ctx.get('ge', ctx.get('gt', 0))}"
    if etype in ("less_than_equal", "less_than"):
        return f"{label} is too large"
    if "decimal" in etype or "float" in etype:
        return f"{label} must be a number, like 500"
    if "int" in etype:
        return f"{label} must be a whole number"
    if "date" in etype:
        return f"{label} must be a date, like 2026-12-31"
    if msg and "should" not in msg and "valid dictionary" not in msg:
        return f"{label}: {msg}" if label else msg
    return f"Please check: {label}" if label else "Please check the form and try again"


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    return JSONResponse(status_code=422,
                        content={"error": {"code": 422,
                                           "message": clean_validation_message(first)}})


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    return JSONResponse(status_code=500,
                        content={"error": {"code": 500, "message": "Something went wrong. Please try again."}})


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        length = request.headers.get("content-length")
        if length and int(length) > 256_000:
            return JSONResponse(status_code=413, content={"error": {"code": 413, "message": "Request too large"}})
        # CSRF double-submit for cookie-authenticated mutations (auth entry exempt)
        if request.url.path.startswith("/api/") and request.url.path not in (
                "/api/auth/register", "/api/auth/login"):
            cookie = request.cookies.get("csrf_token", "")
            header = request.headers.get("x-csrf-token", "")
            if not cookie or cookie != header:
                return JSONResponse(status_code=403, content={"error": {"code": 403, "message": "CSRF check failed. Reload the page."}})
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; img-src 'self' data:")
    return response


# ---------- helpers ----------
def money(v) -> str:
    return str(Decimal(v).quantize(Decimal("0.01")))


def paid_total(db, order_id) -> Decimal:
    total = db.query(func.coalesce(func.sum(Payment.amount), 0)).filter(
        Payment.order_id == order_id).scalar()
    return Decimal(str(total))


def order_out(db, o: Order) -> dict:
    paid = paid_total(db, o.id)
    return {
        "id": o.id, "order_number": o.order_number, "customer_id": o.customer_id,
        "customer_name": o.customer.name if o.customer else "",
        "customer_phone": o.customer.phone if o.customer else "",
        "title": o.title, "description": o.description, "category": o.category,
        "specifications": o.specifications, "quantity": o.quantity,
        "unit_price": money(o.unit_price), "total_price": money(o.total_price),
        "amount_paid": money(paid), "balance": money(Decimal(o.total_price) - paid),
        "status": o.status,
        "delivery_date": o.delivery_date.isoformat() if o.delivery_date else None,
        "overdue": bool(o.delivery_date and o.delivery_date < today_ist()
                        and o.status not in ("Delivered", "Cancelled")),
        "notes": o.notes, "archived": o.archived,
        "created_at": o.created_at.isoformat(), "updated_at": o.updated_at.isoformat(),
    }


def customer_out(c: Customer) -> dict:
    return {"id": c.id, "name": c.name, "phone": c.phone, "email": c.email,
            "notes": c.notes, "archived": c.archived,
            "created_at": c.created_at.isoformat()}


def business_out(b: Business) -> dict:
    return {"id": b.id, "name": b.name, "phone": b.phone, "address": b.address,
            "currency": b.currency, "timezone": b.timezone}


def current_user(request: Request, db: DBSession = Depends(get_db)) -> User:
    token = request.cookies.get("session_token", "")
    if not token:
        raise HTTPException(401, "Please log in")
    session = db.query(Session).filter(Session.token_hash == token_hash(token)).first()
    if not session or session.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise HTTPException(401, "Session expired. Please log in again")
    return session.user


def set_session_cookies(response: Response, db, user: User):
    token = new_token()
    db.add(Session(user_id=user.id, token_hash=token_hash(token),
                   expires_at=datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)))
    db.commit()
    response.set_cookie("session_token", token, httponly=True, samesite="lax",
                        secure=COOKIE_SECURE, max_age=SESSION_DAYS * 86400, path="/")
    response.set_cookie("csrf_token", new_token(), httponly=False, samesite="lax",
                        secure=COOKIE_SECURE, max_age=SESSION_DAYS * 86400, path="/")


def get_customer(db, business_id, customer_id) -> Customer:
    c = db.query(Customer).filter(Customer.id == customer_id,
                                  Customer.business_id == business_id).first()
    if not c:
        raise HTTPException(404, "Customer not found")
    return c


def get_order(db, business_id, order_id) -> Order:
    o = db.query(Order).filter(Order.id == order_id,
                               Order.business_id == business_id).first()
    if not o:
        raise HTTPException(404, "Order not found")
    return o


# ---------- pages / health ----------
@app.get("/", include_in_schema=False)
def index(response: Response, request: Request):
    if not request.cookies.get("csrf_token"):
        response.set_cookie("csrf_token", new_token(), httponly=False,
                            samesite="lax", secure=COOKIE_SECURE, path="/")
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "ordersaathi"}


# ---------- auth ----------
_login_attempts = defaultdict(deque)


def rate_limit_login(key: str):
    now = time.time()
    attempts = _login_attempts[key]
    while attempts and attempts[0] < now - 300:
        attempts.popleft()
    if len(attempts) >= 10:
        raise HTTPException(429, "Too many login attempts. Try again in a few minutes")
    attempts.append(now)


@app.post("/api/auth/register", status_code=201)
def register(data: RegisterIn, response: Response, db: DBSession = Depends(get_db)):
    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(409, "An account with this email already exists. Please log in")
    business = Business(name=data.business_name.strip(), phone=data.phone)
    db.add(business)
    db.flush()
    user = User(business_id=business.id, email=data.email,
                password_hash=hash_password(data.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    set_session_cookies(response, db, user)
    return {"user": {"id": user.id, "email": user.email}, "business": business_out(business)}


@app.post("/api/auth/login")
def login(data: LoginIn, request: Request, response: Response, db: DBSession = Depends(get_db)):
    rate_limit_login(f"{request.client.host if request.client else ''}:{data.email}")
    user = db.query(User).filter(User.email == data.email).first()
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect")
    set_session_cookies(response, db, user)
    return {"user": {"id": user.id, "email": user.email},
            "business": business_out(user.business)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, db: DBSession = Depends(get_db),
           user: User = Depends(current_user)):
    token = request.cookies.get("session_token", "")
    db.query(Session).filter(Session.token_hash == token_hash(token)).delete()
    db.commit()
    response.delete_cookie("session_token", path="/")
    response.delete_cookie("csrf_token", path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return {"user": {"id": user.id, "email": user.email},
            "business": business_out(user.business)}


@app.put("/api/business")
def update_business(data: BusinessIn, db: DBSession = Depends(get_db),
                    user: User = Depends(current_user)):
    b = user.business
    b.name, b.phone, b.address = data.name.strip(), data.phone, data.address
    b.currency, b.timezone = data.currency.upper(), data.timezone
    db.commit()
    return business_out(b)


# ---------- customers ----------
@app.get("/api/customers")
def list_customers(q: str = "", include_archived: bool = False,
                   page: int = 1, page_size: int = 20,
                   db: DBSession = Depends(get_db), user: User = Depends(current_user)):
    page, page_size = max(page, 1), min(max(page_size, 1), 100)
    query = db.query(Customer).filter(Customer.business_id == user.business_id)
    if not include_archived:
        query = query.filter(Customer.archived.is_(False))
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Customer.name.ilike(like), Customer.phone.ilike(like)))
    total = query.count()
    rows = query.order_by(Customer.name).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [customer_out(c) for c in rows], "total": total,
            "page": page, "page_size": page_size}


@app.post("/api/customers", status_code=201)
def create_customer(data: CustomerIn, db: DBSession = Depends(get_db),
                    user: User = Depends(current_user)):
    digits = re.sub(r"\D", "", data.phone)[-10:]
    existing = db.query(Customer).filter(
        Customer.business_id == user.business_id, Customer.archived.is_(False)).all()
    duplicate = any(re.sub(r"\D", "", c.phone)[-10:] == digits for c in existing)
    customer = Customer(business_id=user.business_id, name=data.name.strip(),
                        phone=data.phone, email=data.email, notes=data.notes)
    db.add(customer)
    db.commit()
    db.refresh(customer)
    out = customer_out(customer)
    out["duplicate_warning"] = duplicate
    return out


@app.get("/api/customers/{customer_id}")
def customer_detail(customer_id: int, db: DBSession = Depends(get_db),
                    user: User = Depends(current_user)):
    c = get_customer(db, user.business_id, customer_id)
    orders = db.query(Order).filter(
        Order.business_id == user.business_id, Order.customer_id == c.id,
        Order.archived.is_(False)).order_by(Order.created_at.desc()).all()
    out = customer_out(c)
    out["orders"] = [order_out(db, o) for o in orders]
    return out


@app.put("/api/customers/{customer_id}")
def update_customer(customer_id: int, data: CustomerIn, db: DBSession = Depends(get_db),
                    user: User = Depends(current_user)):
    c = get_customer(db, user.business_id, customer_id)
    c.name, c.phone, c.email, c.notes = data.name.strip(), data.phone, data.email, data.notes
    db.commit()
    return customer_out(c)


@app.delete("/api/customers/{customer_id}")
def archive_customer(customer_id: int, db: DBSession = Depends(get_db),
                     user: User = Depends(current_user)):
    c = get_customer(db, user.business_id, customer_id)
    c.archived = True
    db.commit()
    return {"ok": True, "archived": True}


# ---------- orders ----------
@app.get("/api/orders")
def list_orders(q: str = "", status: str = "", customer_id: int = 0,
                overdue: bool = False, delivery_before: str = "",
                sort: str = "created_at", direction: str = "desc",
                page: int = 1, page_size: int = 20,
                db: DBSession = Depends(get_db), user: User = Depends(current_user)):
    page, page_size = max(page, 1), min(max(page_size, 1), 100)
    query = db.query(Order).join(Customer).filter(
        Order.business_id == user.business_id, Order.archived.is_(False))
    if status:
        query = query.filter(Order.status == status)
    if customer_id:
        query = query.filter(Order.customer_id == customer_id)
    if overdue:
        query = query.filter(Order.delivery_date < today_ist(),
                             Order.status.notin_(["Delivered", "Cancelled"]))
    if delivery_before:
        try:
            query = query.filter(Order.delivery_date <= date.fromisoformat(delivery_before))
        except ValueError:
            raise HTTPException(422, "delivery_before must be a date like 2026-12-31")
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Order.title.ilike(like), Order.order_number.ilike(like),
                                 Customer.name.ilike(like), Customer.phone.ilike(like)))
    columns = {"created_at": Order.created_at, "delivery_date": Order.delivery_date,
               "total_price": Order.total_price, "updated_at": Order.updated_at}
    column = columns.get(sort, Order.created_at)
    query = query.order_by(column.asc() if direction == "asc" else column.desc())
    total = query.count()
    rows = query.offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [order_out(db, o) for o in rows], "total": total,
            "page": page, "page_size": page_size}


@app.post("/api/orders", status_code=201)
def create_order(data: OrderIn, db: DBSession = Depends(get_db),
                 user: User = Depends(current_user)):
    customer = get_customer(db, user.business_id, data.customer_id)
    total = data.total_price if data.total_price is not None else data.unit_price * data.quantity
    if data.advance_payment > total:
        raise HTTPException(422, "Advance payment cannot be more than the order total")
    for attempt in range(5):
        count = db.query(func.count(Order.id)).filter(
            Order.business_id == user.business_id).scalar()
        order = Order(
            business_id=user.business_id, customer_id=customer.id,
            order_number=f"OS-{count + 1 + attempt:04d}",
            title=data.title.strip(), description=data.description,
            category=data.category, specifications=data.specifications,
            quantity=data.quantity, unit_price=data.unit_price, total_price=total,
            delivery_date=data.delivery_date, notes=data.notes, status="New")
        db.add(order)
        try:
            db.flush()
            break
        except IntegrityError:
            db.rollback()
    else:
        raise HTTPException(500, "Could not create order. Please try again")
    if data.advance_payment > 0:
        db.add(Payment(business_id=user.business_id, order_id=order.id,
                       amount=data.advance_payment, method=data.advance_method,
                       reference="Advance"))
    db.commit()
    db.refresh(order)
    return order_out(db, order)


@app.get("/api/orders/{order_id}")
def order_detail(order_id: int, db: DBSession = Depends(get_db),
                 user: User = Depends(current_user)):
    o = get_order(db, user.business_id, order_id)
    out = order_out(db, o)
    out["payments"] = [payment_out(p) for p in sorted(o.payments, key=lambda p: p.id)]
    return out


@app.patch("/api/orders/{order_id}")
def update_order(order_id: int, data: OrderPatch, db: DBSession = Depends(get_db),
                 user: User = Depends(current_user)):
    o = get_order(db, user.business_id, order_id)
    changes = data.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"] != o.status:
        if changes["status"] not in TRANSITIONS.get(o.status, set()):
            raise HTTPException(
                422, f"Order cannot move from {o.status} to {changes['status']}")
    for field, value in changes.items():
        setattr(o, field, value)
    if "total_price" not in changes and ("unit_price" in changes or "quantity" in changes):
        o.total_price = Decimal(o.unit_price) * o.quantity
    if Decimal(o.total_price) < paid_total(db, o.id):
        db.rollback()
        raise HTTPException(422, "Order total cannot be less than payments already received")
    db.commit()
    db.refresh(o)
    return order_out(db, o)


@app.delete("/api/orders/{order_id}")
def archive_order(order_id: int, db: DBSession = Depends(get_db),
                  user: User = Depends(current_user)):
    o = get_order(db, user.business_id, order_id)
    o.archived = True
    db.commit()
    return {"ok": True, "archived": True}


# ---------- payments ----------
def payment_out(p: Payment) -> dict:
    return {"id": p.id, "order_id": p.order_id, "amount": money(p.amount),
            "method": p.method, "reference": p.reference,
            "paid_on": p.paid_on.isoformat(), "created_at": p.created_at.isoformat()}


@app.get("/api/orders/{order_id}/payments")
def list_payments(order_id: int, db: DBSession = Depends(get_db),
                  user: User = Depends(current_user)):
    o = get_order(db, user.business_id, order_id)
    return {"items": [payment_out(p) for p in sorted(o.payments, key=lambda p: p.id)],
            "amount_paid": money(paid_total(db, o.id)),
            "balance": money(Decimal(o.total_price) - paid_total(db, o.id))}


@app.post("/api/orders/{order_id}/payments", status_code=201)
def add_payment(order_id: int, data: PaymentIn, db: DBSession = Depends(get_db),
                user: User = Depends(current_user),
                idempotency_key: str = Header(default="", alias="Idempotency-Key")):
    o = get_order(db, user.business_id, order_id)
    if idempotency_key:
        existing = db.query(Payment).filter(
            Payment.business_id == user.business_id,
            Payment.idempotency_key == idempotency_key).first()
        if existing:
            return payment_out(existing)
    if data.amount == 0:
        raise HTTPException(422, "Payment amount cannot be zero")
    paid = paid_total(db, o.id)
    if o.status == "Cancelled" and data.amount > 0:
        raise HTTPException(422, "This order is cancelled. Only a refund can be recorded")
    if data.amount > 0 and paid + data.amount > Decimal(o.total_price):
        raise HTTPException(422, f"Payment is more than the balance due ({money(Decimal(o.total_price) - paid)})")
    if data.amount < 0 and paid + data.amount < 0:
        raise HTTPException(422, "Refund cannot be more than payments received")
    payment = Payment(business_id=user.business_id, order_id=o.id, amount=data.amount,
                      method=data.method, reference=data.reference,
                      paid_on=data.paid_on or today_ist(),
                      idempotency_key=idempotency_key or None)
    db.add(payment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.query(Payment).filter(
            Payment.business_id == user.business_id,
            Payment.idempotency_key == idempotency_key).first()
        if existing:
            return payment_out(existing)
        raise HTTPException(409, "Payment could not be saved. Please try again")
    db.refresh(payment)
    return payment_out(payment)


# ---------- dashboard / whatsapp ----------
@app.get("/api/dashboard")
def dashboard(db: DBSession = Depends(get_db), user: User = Depends(current_user)):
    base = db.query(Order).filter(Order.business_id == user.business_id,
                                  Order.archived.is_(False))
    counts = {s: base.filter(Order.status == s).count()
              for s in ["New", "In Progress", "Ready", "Delivered", "Cancelled"]}
    overdue = base.filter(Order.delivery_date < today_ist(),
                          Order.status.notin_(["Delivered", "Cancelled"])).count()
    active = base.filter(Order.status.notin_(["Delivered", "Cancelled"])).all()
    outstanding = sum((Decimal(o.total_price) - paid_total(db, o.id) for o in active),
                      Decimal("0"))
    collected = db.query(func.coalesce(func.sum(Payment.amount), 0)).filter(
        Payment.business_id == user.business_id).scalar()
    recent = base.order_by(Order.updated_at.desc()).limit(5).all()
    upcoming = base.filter(
        Order.delivery_date >= today_ist(),
        Order.status.notin_(["Delivered", "Cancelled"])
    ).order_by(Order.delivery_date.asc()).limit(5).all()
    return {
        "today": today_ist().isoformat(),
        "counts": counts, "active_orders": len(active), "overdue_orders": overdue,
        "outstanding_balance": money(outstanding),
        "payments_collected": money(Decimal(str(collected))),
        "recent_orders": [order_out(db, o) for o in recent],
        "upcoming_deliveries": [order_out(db, o) for o in upcoming],
    }


@app.get("/api/orders/{order_id}/whatsapp")
def whatsapp_summary(order_id: int, db: DBSession = Depends(get_db),
                    user: User = Depends(current_user)):
    o = get_order(db, user.business_id, order_id)
    out = order_out(db, o)
    lines = [
        f"Namaste {out['customer_name']},",
        f"Your order {o.order_number} ({o.title}) at {user.business.name} is: {o.status}.",
    ]
    if o.delivery_date:
        lines.append(f"Expected delivery: {o.delivery_date.strftime('%d %b %Y')}.")
    lines.append(f"Order total: ₹{out['total_price']}. Paid: ₹{out['amount_paid']}. "
                 f"Balance: ₹{out['balance']}.")
    lines.append("Thank you!")
    message = "\n".join(lines)
    digits = re.sub(r"\D", "", out["customer_phone"])
    if len(digits) == 10:
        digits = "91" + digits
    url = f"https://wa.me/{digits}?text={quote(message)}" if digits else ""
    return {"message": message, "url": url}


if os.environ.get("ORDERSAATHI_CREATE_TABLES", "true").lower() == "true":
    Base.metadata.create_all(bind=engine)
