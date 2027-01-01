from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from app.core.auth import require_admin, current_admin
from app.core.database import get_db
from app.models import CafeTable, Order, OrderStatusHistory, OrderVoid
from app.schemas.api import BillCreateRequest, StatusRequest, PaymentRequest, VoidBillRequest
from app.services.order_ids import lock_order
from app.services.orders import make_order, date_bounds
from app.services.serializers import serialize_order

router = APIRouter(prefix="/api", tags=["billing"])

@router.get("/bills")
def bills(start: str | None = None, end: str | None = None, status: str | None = None, source: str | None = None, payment: str | None = None, db: Session = Depends(get_db), _=Depends(require_admin)):
    lower, upper = date_bounds(start, end)
    query = select(Order).options(selectinload(Order.lines), selectinload(Order.void_record)).order_by(Order.created_at.desc())
    if lower: query = query.where(Order.created_at >= lower)
    if upper: query = query.where(Order.created_at < upper)
    for value, column, allowed in [
        (status, Order.status, {"New","Preparing","Ready","Served","Cancelled"}),
        (source, Order.source, {"COUNTER","QR_GUEST"}),
        (payment, Order.payment, {"Online","Offline","Pending","Cancelled"}),
    ]:
        if value is not None:
            if value not in allowed: raise HTTPException(400, "Invalid bill filter")
            query = query.where(column == value)
    if payment in {"Pending", "Online", "Offline"}:
        query = query.where(Order.status != "Cancelled")
    return [serialize_order(o) for o in db.scalars(query)]

@router.post("/bills")
def create_bill(payload: BillCreateRequest, db: Session = Depends(get_db), _=Depends(require_admin)):
    table = db.scalar(select(CafeTable).where(CafeTable.name == payload.table_name, CafeTable.is_active.is_(True)))
    if not table or not payload.customer.strip():
        raise HTTPException(400, "Choose an active table and enter a customer name")
    return serialize_order(make_order(db, payload.customer, payload.phone, table, payload.note,
                                      payload.payment, payload.lines, "COUNTER", payload.request_id))

@router.post("/status/{order_id}")
def status(order_id: str, payload: StatusRequest, db: Session = Depends(get_db), _=Depends(require_admin)):
    if payload.status == "Cancelled":
        raise HTTPException(400, "Use Void Bill with a reason to cancel an order")
    order = lock_order(db, order_id)
    if not order or order.archived:
        raise HTTPException(404, "Active order not found")
    if order.status == "Cancelled":
        raise HTTPException(409, "Voided orders cannot be changed")
    if order.status != payload.status:
        order.status_history.append(OrderStatusHistory(old_status=order.status, new_status=payload.status))
        order.status = payload.status
        db.commit()
    return {"ok": True}

@router.post("/payment/{order_id}")
def payment(order_id: str, payload: PaymentRequest, db: Session = Depends(get_db), _=Depends(require_admin)):
    order = lock_order(db, order_id)
    if not order or order.archived:
        raise HTTPException(404, "Active order not found")
    if order.status == "Cancelled":
        raise HTTPException(409, "Voided orders cannot be changed")
    order.payment = payload.payment
    db.commit()
    return {"ok": True}


@router.post("/bills/{order_id}/void")
def void_bill(order_id: str, payload: VoidBillRequest, request: Request,
              db: Session = Depends(get_db), _=Depends(require_admin)):
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(400, "A void reason is required")
    admin = current_admin(request, db)
    order = lock_order(db, order_id)
    if not order:
        raise HTTPException(404, "Bill not found")
    if order.status == "Cancelled":
        # First successful void wins. Replays do not change the audit or history.
        return serialize_order(order)
    if order.archived:
        raise HTTPException(409, "Archived bills are read-only")
    order.void_record = OrderVoid(reason=reason, admin_id=admin.id, admin_username=admin.username,
                                 original_payment=order.payment, original_status=order.status,
                                 original_amount=order.total)
    order.status_history.append(OrderStatusHistory(old_status=order.status, new_status="Cancelled"))
    order.status = "Cancelled"
    if order.payment == "Pending":
        order.payment = "Cancelled"
    db.commit()
    return serialize_order(order)

