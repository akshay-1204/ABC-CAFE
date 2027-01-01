from fastapi import APIRouter, Depends
from sqlalchemy import or_
from sqlalchemy.orm import Session
from app.core.auth import require_admin
from app.core.database import get_db
from app.models import Order
from app.services.reporting import order_query
from app.services.serializers import serialize_order

router = APIRouter(prefix="/api/kitchen", tags=["kitchen"])

@router.get("/orders")
def orders(db: Session = Depends(get_db), _=Depends(require_admin)):
    query = order_query().where(Order.archived.is_(False), Order.status != "Cancelled", or_(Order.status.in_(("New", "Preparing", "Ready")), Order.payment == "Pending"))
    return [serialize_order(o) for o in db.scalars(query)]

