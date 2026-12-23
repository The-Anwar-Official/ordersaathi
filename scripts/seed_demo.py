"""Seed DEMO data (clearly labelled, not real customers).

Usage: python scripts/seed_demo.py
Creates demo@ordersaathi.local / demo12345 with sample tailor orders.
Never run this in production.
"""
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import Business, Customer, Order, Payment, User  # noqa: E402
from app.security import hash_password  # noqa: E402

Base.metadata.create_all(bind=engine)
db = SessionLocal()
if db.query(User).filter(User.email == "demo@ordersaathi.local").first():
    print("Demo account already exists. Login: demo@ordersaathi.local / demo12345")
    raise SystemExit

business = Business(name="Demo Sharma Tailors", phone="98765 00000",
                    address="Demo address, Jaipur")
db.add(business)
db.flush()
db.add(User(business_id=business.id, email="demo@ordersaathi.local",
            password_hash=hash_password("demo12345")))
samples = [
    ("Demo Customer Priya", "98765 43210", "Blouse stitching",
     "Chest 36, waist 30, sleeve 11", 2, "500", "400", 3, "In Progress"),
    ("Demo Customer Rahul", "98123 45678", "Kurta pajama",
     "Chest 40, length 42", 1, "1200", "1200", 1, "Ready"),
    ("Demo Customer Sunita", "99887 76655", "Saree fall and pico",
     "Fall length 6.5m", 3, "150", "0", -1, "New"),
]
for i, (name, phone, title, specs, qty, unit, advance, days, status) in enumerate(samples, 1):
    customer = Customer(business_id=business.id, name=name, phone=phone,
                        notes="Demo data")
    db.add(customer)
    db.flush()
    order = Order(business_id=business.id, customer_id=customer.id,
                  order_number=f"OS-{i:04d}", title=title, category="Stitching",
                  specifications=specs, quantity=qty, unit_price=Decimal(unit),
                  total_price=Decimal(unit) * qty, status=status,
                  delivery_date=date.today() + timedelta(days=days))
    db.add(order)
    db.flush()
    if Decimal(advance) > 0:
        db.add(Payment(business_id=business.id, order_id=order.id,
                       amount=Decimal(advance), method="Cash", reference="Advance"))
db.commit()
print("Demo data created. Login: demo@ordersaathi.local / demo12345")
