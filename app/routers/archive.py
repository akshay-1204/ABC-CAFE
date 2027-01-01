import re
from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from app.core.auth import require_admin
from app.core.security import unsign
from app.core.database import get_db
from app.models import Order, ArchivedMonth
from app.schemas.api import ArchiveRequest
from app.services.orders import date_bounds

router = APIRouter(prefix="/api", tags=["archive"])

@router.post("/archive")
def archive(p: ArchiveRequest, request: Request, db: Session = Depends(get_db), _=Depends(require_admin)):
    if not p.verified or not re.fullmatch(r"\d{4}-\d{2}", p.month):
        raise HTTPException(400, "Verified backup and valid month required")
    try:
        start = date.fromisoformat(p.month + "-01")
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    except (ValueError, OverflowError):
        raise HTTPException(400, "Invalid month")
    from datetime import datetime
    from zoneinfo import ZoneInfo
    if not p.backup_token:
        raise HTTPException(400, "Download the full monthly CSV backup first")
    proof = unsign(p.backup_token, "monthly-backup-v1")
    if proof != {"month": p.month, "admin_id": request.session.get("admin_id")}:
        raise HTTPException(400, "Backup does not match this month")
    if start >= datetime.now(ZoneInfo("Asia/Kolkata")).date().replace(day=1):
        raise HTTPException(400, "Only completed months can be archived")
    if db.scalar(select(ArchivedMonth.id).where(ArchivedMonth.month == p.month)):
        raise HTTPException(409, "Month already archived")
    lower, _ = date_bounds(start.isoformat(), None)
    _, upper = date_bounds(None, (end - timedelta(days=1)).isoformat())
    scope = (Order.created_at >= lower, Order.created_at < upper)
    if db.bind.dialect.name == "sqlite":
        db.execute(update(Order).where(*scope).values(status=Order.status, updated_at=Order.updated_at))
    orders = db.scalars(select(Order).where(*scope).order_by(Order.id).with_for_update()).all()
    if any(o.status not in ("Served", "Cancelled") for o in orders):
        raise HTTPException(400, "Complete or cancel all orders before archiving")
    if any(o.status != "Cancelled" and o.payment == "Pending" for o in orders):
        raise HTTPException(400, "Record payment for unpaid orders before archiving")
    for o in orders: o.archived = True
    sales = [o for o in orders if o.status != "Cancelled"]
    db.add(ArchivedMonth(month=p.month, bill_count=len(sales), total=sum(o.total for o in sales)))
    db.commit()
    return {"ok": True}

