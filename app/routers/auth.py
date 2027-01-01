from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.passwords import hash_password, verify_password
from app.core.security import limit
from app.core.auth import current_admin
from app.models import AdminUser
from app.models.base import AdminSetupState
from app.schemas.api import AdminSignupRequest, LoginRequest

router = APIRouter(prefix="/api", tags=["authentication"])

@router.get("/setup/status")
def setup_status(db: Session = Depends(get_db)):
    return {"setup_required": db.get(AdminSetupState, 1) is None and db.scalar(select(AdminUser.id).limit(1)) is None}

@router.get("/session")
def session(request: Request, db: Session = Depends(get_db)):
    admin = current_admin(request, db)
    return {"authenticated": bool(admin and admin.is_active),
            "admin": admin.username if admin and admin.is_active else None}

@router.post("/setup")
def setup(payload: AdminSignupRequest, request: Request, db: Session = Depends(get_db)):
    limit(request, "setup", 10)
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(731942002)"))
    if db.get(AdminSetupState, 1) or db.scalar(select(AdminUser.id).limit(1)) is not None:
        raise HTTPException(409, "Admin already exists")
    username = payload.username.strip()
    if len(username) < 3:
        raise HTTPException(422, "Username must have at least three characters")
    admin = AdminUser(username=username, password_hash=hash_password(payload.password))
    db.add(admin)
    db.add(AdminSetupState(id=1, initialized=True))
    db.commit()
    request.session.clear()
    request.session["admin_id"] = admin.id
    return {"ok": True}

@router.post("/login")
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    limit(request, "login", 15)
    admin = db.scalar(select(AdminUser).where(AdminUser.username == payload.username.strip()))
    if not admin or not admin.is_active or not verify_password(payload.password, admin.password_hash):
        raise HTTPException(401, "Invalid admin credentials")
    request.session.clear()
    request.session["admin_id"] = admin.id
    return {"ok": True}

@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}

