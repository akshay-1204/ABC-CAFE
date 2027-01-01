from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import sign, unsign, limit
from app.models import CafeTable, Category, Order
from app.schemas.api import GuestOrder
from app.services.order_ids import resolve_order
from app.services.orders import available_items, make_order
from app.services.serializers import serialize_menu

router = APIRouter(prefix="/api/guest", tags=["guest ordering"])

def table_token(table):
    return sign({"id": table.id}, "table-qr-v1")

def resolve_table(db, token, name=None, table_id=None):
    data = unsign(token, "table-qr-v1")
    if not isinstance(data, dict) or type(data.get("id")) is not int or (table_id is not None and table_id != data["id"]):
        raise HTTPException(403, "Invalid table link")
    table = db.get(CafeTable, data["id"])
    if not table or not table.is_active or table.name.casefold() == "parcel" or (name is not None and name != table.name):
        raise HTTPException(403, "Table link is unavailable")
    return table

@router.get("/menu")
def menu(table: str, token: str, table_id: int | None = None, db: Session = Depends(get_db)):
    t = resolve_table(db, token, table, table_id)
    categories = db.scalars(select(Category).where(Category.is_active.is_(True)).order_by(Category.position)).all()
    items = db.scalars(available_items(db).order_by(Category.position)).all()
    return {"table": t.name, **serialize_menu(categories, items)}

@router.post("/orders")
def place(payload: GuestOrder, request: Request, db: Session = Depends(get_db)):
    limit(request, "guest-order", 30)
    table = resolve_table(db, payload.table_token)
    if not payload.name.strip():
        raise HTTPException(400, "Enter your name")
    order = make_order(db, payload.name, payload.phone, table, None, "Pending", payload.lines, "QR_GUEST", payload.request_id)
    token = sign({"id": str(order.order_uuid)}, "guest-order-v1")
    return {"id": str(order.order_uuid), "display_number": order.display_number, "session_token": token, "status": order.status}

@router.get("/orders/{order_id}")
def status(order_id: str, token: str, db: Session = Depends(get_db)):
    data = unsign(token, "guest-order-v1")
    if not isinstance(data, dict) or str(data.get("id")) != order_id:
        raise HTTPException(403, "Invalid order link")
    order = resolve_order(db, order_id)
    if not order or order.source != "QR_GUEST":
        raise HTTPException(404, "Order not found")
    return {"id": str(order.order_uuid), "display_number": order.display_number, "status": order.status, "payment": order.payment}

