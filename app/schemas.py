import re
from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

PHONE_RE = re.compile(r"^\+?[\d\s\-()]{7,20}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_phone(v: str) -> str:
    v = v.strip()
    if not PHONE_RE.match(v):
        raise ValueError("Enter a valid phone number")
    digits = re.sub(r"\D", "", v)
    if len(digits) < 7 or len(digits) > 15:
        raise ValueError("Enter a valid phone number")
    return v


class RegisterIn(BaseModel):
    business_name: str = Field(min_length=1, max_length=160)
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)
    # Optional so older API clients keep working; the web form always sends
    # it and a mismatch is rejected here on the server, not only in the UI.
    confirm_password: Optional[str] = Field(default=None, max_length=128)
    phone: str = Field(default="", max_length=20)

    @model_validator(mode="after")
    def passwords_match(self):
        if (self.confirm_password is not None
                and self.confirm_password != self.password):
            raise ValueError(
                "Passwords do not match. Please type the same password again")
        return self

    @field_validator("email")
    @classmethod
    def email_ok(cls, v):
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("Enter a valid email address")
        return v

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, v):
        return clean_phone(v) if v.strip() else ""


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)

    @field_validator("email")
    @classmethod
    def email_norm(cls, v):
        return v.strip().lower()


class BusinessIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    phone: str = Field(default="", max_length=20)
    address: str = Field(default="", max_length=300)
    currency: str = Field(default="INR", max_length=3)
    timezone: str = Field(default="Asia/Kolkata", max_length=60)


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    phone: str = Field(max_length=20)
    email: str = Field(default="", max_length=254)
    notes: str = Field(default="", max_length=2000)

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, v):
        return clean_phone(v)

    @field_validator("email")
    @classmethod
    def email_ok(cls, v):
        v = v.strip().lower()
        if v and not EMAIL_RE.match(v):
            raise ValueError("Enter a valid email address")
        return v


STATUSES = ["New", "In Progress", "Ready", "Delivered", "Cancelled"]
TRANSITIONS = {
    "New": {"In Progress", "Cancelled"},
    "In Progress": {"Ready", "Cancelled"},
    "Ready": {"Delivered", "In Progress", "Cancelled"},
    "Delivered": set(),
    "Cancelled": set(),
}


class OrderIn(BaseModel):
    customer_id: int
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    category: str = Field(default="", max_length=80)
    specifications: str = Field(default="", max_length=4000)
    quantity: int = Field(default=1, ge=1, le=100000)
    unit_price: Decimal = Field(default=Decimal("0"), ge=0)
    total_price: Optional[Decimal] = Field(default=None, ge=0)
    delivery_date: Optional[date] = None
    notes: str = Field(default="", max_length=4000)
    advance_payment: Decimal = Field(default=Decimal("0"), ge=0)
    advance_method: str = Field(default="Cash", max_length=30)


class OrderPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    category: Optional[str] = Field(default=None, max_length=80)
    specifications: Optional[str] = Field(default=None, max_length=4000)
    quantity: Optional[int] = Field(default=None, ge=1, le=100000)
    unit_price: Optional[Decimal] = Field(default=None, ge=0)
    total_price: Optional[Decimal] = Field(default=None, ge=0)
    delivery_date: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[str] = None

    @field_validator("status")
    @classmethod
    def status_ok(cls, v):
        if v is not None and v not in STATUSES:
            raise ValueError(f"Status must be one of: {', '.join(STATUSES)}")
        return v


class PaymentIn(BaseModel):
    amount: Decimal  # negative records a refund
    method: str = Field(default="Cash", max_length=30)
    reference: str = Field(default="", max_length=120)
    paid_on: Optional[date] = None
