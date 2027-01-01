from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.auth import require_admin
from app.core.database import get_db
from app.core.config import settings
from app.models import CafeTable, Order
from app.routers.guest import table_token
from app.schemas.api import TableChangeRequest

router = APIRouter(prefix="/api", tags=["tables"])

def qr_url(table):
    base = settings.public_base_url
    if not base:
        raise HTTPException(503, "Table QR ordering is not configured. Ask the cafe administrator to configure its reachable web address.")
    return base + "/order?" + urlencode({"table_id": table.id, "table": table.name, "token": table_token(table)})

@router.get("/tables")
def tables(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [{"id": t.id, "name": t.name, "position": t.position, "is_active": t.is_active}
            for t in db.scalars(select(CafeTable).order_by(CafeTable.position, CafeTable.id))]

@router.get("/tables/{table_id}/qr")
def qr(table_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    t = db.get(CafeTable, table_id)
    if not t or not t.is_active or t.name.casefold() == "parcel":
        raise HTTPException(404, "Active dining table not found")
    return {"url": qr_url(t)}

@router.post("/tables")
def change(payload: TableChangeRequest, db: Session = Depends(get_db), _=Depends(require_admin)):
    t = db.get(CafeTable, payload.id) if payload.id else None
    if payload.id and not t:
        raise HTTPException(404, "Table not found")
    if payload.delete:
        if not t: raise HTTPException(404, "Table not found")
        if db.scalar(select(Order.id).where((Order.table_id == t.id) | (Order.table_name == t.name)).limit(1)):
            raise HTTPException(400, "Table has bill history. Hide it instead.")
        db.delete(t)
    else:
        name = (payload.name or "").strip()
        if not name: raise HTTPException(400, "Table name required")
        if db.scalar(select(CafeTable.id).where(CafeTable.name == name, CafeTable.id != payload.id)):
            raise HTTPException(409, "Table name already exists")
        if not t:
            t = CafeTable()
            db.add(t)
        # Preserve links to historical orders when renaming legacy tables.
        if t.id and t.name != name:
            from sqlalchemy import update
            db.execute(update(Order).where(Order.table_id.is_(None), Order.table_name == t.name).values(table_id=t.id))
        t.name, t.position, t.is_active = name, payload.position, payload.is_active
    db.commit()
    return {"ok": True}
