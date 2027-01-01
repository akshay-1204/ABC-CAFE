from datetime import datetime, timezone, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from sqlalchemy import select
from app.services.order_ids import allocate_number, today_india
from app.models.base import CafeTable, Category, MenuItem, Order, OrderItem, OrderStatusHistory

IST = ZoneInfo("Asia/Kolkata")

def local_time(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(IST).isoformat()

def date_bounds(start, end):
    from datetime import date, time
    try:
        a = date.fromisoformat(start) if start else None
        b = date.fromisoformat(end) if end else None
        if a and b and a > b:
            raise ValueError()
        lower = datetime.combine(a, time.min, IST).astimezone(timezone.utc).replace(tzinfo=None) if a else None
        upper = datetime.combine(b + timedelta(days=1), time.min, IST).astimezone(timezone.utc).replace(tzinfo=None) if b else None
        return lower, upper
    except (ValueError, OverflowError):
        raise HTTPException(400, "Use a valid date range")

def available_items(db):
    return select(MenuItem).join(Category).where(MenuItem.visible.is_(True), Category.is_active.is_(True))

def make_order(db, customer, phone, table, note, payment, lines, source, request_id=None):
    import hashlib
    import json
    from uuid import UUID
    from sqlalchemy import func
    from sqlalchemy.exc import IntegrityError

    fingerprint = hashlib.sha256(json.dumps(
        [customer.strip(), phone, table.id, note, payment, source, [(line.id, line.qty) for line in lines]],
        separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")).hexdigest()

    def existing_request():
        if request_id is None:
            return None
        previous = db.scalar(select(Order).where(Order.request_id == request_id))
        if previous and previous.request_fingerprint != fingerprint:
            raise HTTPException(409, "Request ID was already used for a different order")
        return previous

    previous = existing_request()
    if previous:
        return previous
    ids = {line.id for line in lines}
    items = {i.id: i for i in db.scalars(available_items(db).where(MenuItem.id.in_(ids)))}
    if len(items) != len(ids):
        raise HTTPException(400, "One or more items are unavailable")
    order = Order(display_number=allocate_number(db.connection(), today_india()), customer_name=customer.strip(),
                  phone=phone, table_name=table.name, table_id=table.id, note=note, payment=payment,
                  source=source, status="New", total=0, request_id=request_id,
                  request_fingerprint=fingerprint if request_id else None)
    # Legacy SQLite test schemas cannot add a nonconstant column default.
    # Generate through the database function in that environment as well.
    if db.bind.dialect.name == "sqlite":
        order.order_uuid = UUID(str(db.scalar(select(func.gen_random_uuid()))))
    total = Decimal("0")
    for line in lines:
        item = items[line.id]
        subtotal = item.price * line.qty
        total += subtotal
        order.lines.append(OrderItem(menu_item_id=item.id, item_name=item.name, unit_price=item.price,
                                     quantity=line.qty, subtotal=subtotal))
    order.total = total
    order.status_history.append(OrderStatusHistory(new_status="New"))
    db.add(order)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        previous = existing_request()
        if previous:
            return previous
        raise
    db.refresh(order)
    return order
