from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.models import Order
from app.services.orders import date_bounds, local_time
from app.services.serializers import serialize_order

def order_query(start=None, end=None):
    lower, upper = date_bounds(start, end)
    query = select(Order).options(selectinload(Order.lines), selectinload(Order.void_record)).order_by(Order.created_at.desc(), Order.id.desc())
    if lower: query = query.where(Order.created_at >= lower)
    if upper: query = query.where(Order.created_at < upper)
    return query

def today_string():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()

def summarize(bills):
    # Cancelled bills have separate metrics and never contribute to sales.
    items, tables, days = {}, defaultdict(float), defaultdict(float)
    sales = [b for b in bills if b["status"] != "Cancelled"]
    cancelled = [b for b in bills if b["status"] == "Cancelled"]
    for b in sales:
        tables[b["table_name"]] += b["total"]
        days[b["created"][:10]] += b["total"]
        for line in b["lines"]:
            item = items.setdefault(line["name"], {"name": line["name"], "quantity": 0, "total": 0})
            item["quantity"] += line["qty"]
            item["total"] += line["subtotal"]
    def payment(name):
        return round(sum(b["total"] for b in sales if b["payment"] == name), 2)
    return {"bill_count": len(sales), "total_sales": round(sum(b["total"] for b in sales), 2),
            "cancelled_count": len(cancelled), "cancelled_amount": round(sum(b["total"] for b in cancelled), 2),
            "online_total": payment("Online"), "offline_total": payment("Offline"),
            "pending_total": payment("Pending"),
            "qr_count": sum(b["source"] == "QR_GUEST" for b in sales),
            "counter_count": sum(b["source"] == "COUNTER" for b in sales),
            "active_kitchen_count": sum(not b["archived"] and b["status"] in ("New","Preparing","Ready") for b in bills),
            "item_sales": sorted(items.values(), key=lambda i: (-i["quantity"], i["name"])),
            "table_sales": [{"table": k, "total": round(v, 2)} for k,v in sorted(tables.items())],
            "daily_sales": [{"date": k, "total": round(v, 2)} for k,v in sorted(days.items())],
            "bills": sales}

