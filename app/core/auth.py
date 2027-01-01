from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.models.base import AdminUser

def current_admin(request: Request, db: Session):
    admin_id = request.session.get("admin_id")
    return db.get(AdminUser, admin_id) if isinstance(admin_id, int) else None

def require_admin(request: Request, db: Session = Depends(get_db)):
    admin = current_admin(request, db)
    if not admin or not admin.is_active:
        raise HTTPException(401, "Admin login required")
    return True

