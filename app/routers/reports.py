import csv
import io
from calendar import monthrange
from datetime import date
from typing import Literal
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.auth import require_admin
from app.core.security import sign
from app.core.database import get_db
from app.models import Category, MenuItem, CafeTable, ArchivedMonth, Order
from app.services.serializers import serialize_order, serialize_menu
from app.services.orders import local_time
from app.services.reporting import order_query, summarize, today_string

router = APIRouter(prefix="/api", tags=["reports"])

@router.get("/state")
def state(db: Session = Depends(get_db), _=Depends(require_admin)):
    bills = [serialize_order(o) for o in db.scalars(order_query())]
    categories = db.scalars(select(Category).order_by(Category.position, Category.id)).all()
    items = db.scalars(select(MenuItem).order_by(MenuItem.position, MenuItem.id)).all()
    tables = [{"id": t.id, "name": t.name, "position": t.position, "is_active": t.is_active}
              for t in db.scalars(select(CafeTable).order_by(CafeTable.position, CafeTable.id))]
    today = today_string()
    active = [b for b in bills if not b["archived"]]
    metrics = summarize([b for b in active if b["created"][:10] == today])
    metrics["active_kitchen_count"] = sum(b["status"] in ("New","Preparing","Ready") for b in active)
    metrics.pop("bills")
    archives = db.scalars(select(ArchivedMonth).order_by(ArchivedMonth.month.desc()))
    return {"bills": bills, **serialize_menu(categories, items), "today": today,
            "tables": tables, "active_tables": [t for t in tables if t["is_active"]],
            "today_summary": metrics,
            "archives": [{"month": a.month, "bill_count": a.bill_count, "total": float(a.total),
                          "archived_at": local_time(a.archived_at)} for a in archives]}

@router.get("/reports/summary")
def summary(start: str | None = None, end: str | None = None, db: Session = Depends(get_db), _=Depends(require_admin)):
    return summarize([serialize_order(o) for o in db.scalars(order_query(start, end))])

def safe_cell(value):
    s = str(value if value is not None else "")
    return "'" + s if s.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else s

@router.get("/export")
def export(request: Request, start: str | None = None, end: str | None = None,
           format: Literal["csv"] = "csv", db: Session = Depends(get_db), _=Depends(require_admin)):
    query = order_query(start, end).where(Order.status != "Cancelled")
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Bill ID","Order UUID","India date/time","Customer","Phone","Table","Source","Items","Payment","Kitchen status","Total"])
    for o in db.scalars(query):
        writer.writerow([o.display_number, str(o.order_uuid), local_time(o.created_at), safe_cell(o.customer_name), safe_cell(o.phone),
                         safe_cell(o.table_name), o.source,
                         safe_cell(", ".join(f"{i.quantity}x {i.item_name}" for i in o.lines)),
                         o.payment, o.status, o.total])
    # Record that a full calendar-month export was generated in this admin session.
    headers = {"Content-Disposition": 'attachment; filename="chill-chapter-bills.csv"'}
    if start and end:
        a, b = date.fromisoformat(start), date.fromisoformat(end)
        if a.day == 1 and a.year == b.year and a.month == b.month and b.day == monthrange(b.year, b.month)[1]:
            headers["X-Backup-Token"] = sign({"month": a.strftime("%Y-%m"), "admin_id": request.session["admin_id"]}, "monthly-backup-v1")
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers=headers)

