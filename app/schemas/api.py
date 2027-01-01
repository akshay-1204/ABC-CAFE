from decimal import Decimal
from uuid import UUID
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

class LoginRequest(Input):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=128)

class AdminSignupRequest(LoginRequest):
    username: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=8, max_length=128)

class BillLineRequest(Input):
    id: int = Field(gt=0)
    qty: int = Field(gt=0, le=99)

class GuestOrder(Input):
    request_id: UUID | None = None
    phone: str | None = Field(default=None, max_length=30)
    name: str = Field(min_length=1, max_length=150)
    table_token: str = Field(max_length=500)
    lines: list[BillLineRequest] = Field(min_length=1, max_length=100)

class BillCreateRequest(Input):
    request_id: UUID | None = None
    customer: str = Field(min_length=1, max_length=150)
    phone: str | None = Field(default=None, max_length=30)
    table_name: str = Field(min_length=1, max_length=60)
    note: str | None = Field(default=None, max_length=1000)
    payment: Literal["Online", "Offline", "Pending"] = "Pending"
    lines: list[BillLineRequest] = Field(min_length=1, max_length=100)

class MenuChangeRequest(Input):
    type: Literal["category", "item"]
    id: int = 0
    name: str | None = Field(default=None, max_length=150)
    category_id: int | None = None
    price: Decimal | None = Field(default=None, gt=0, le=999999, decimal_places=2)
    position: int = 0
    visible: bool = True
    image: str = Field(default="", max_length=500)
    delete: bool = False

class TableChangeRequest(Input):
    id: int = 0
    name: str | None = Field(default=None, max_length=60)
    position: int = 0
    is_active: bool = True
    delete: bool = False

class StatusRequest(Input):
    status: Literal["New", "Preparing", "Ready", "Served", "Cancelled"]

class PaymentRequest(Input):
    payment: Literal["Online", "Offline"]

class VoidBillRequest(Input):
    reason: str = Field(min_length=1, max_length=250)

class ArchiveRequest(Input):
    month: str
    verified: bool
    backup_token: str | None = None

