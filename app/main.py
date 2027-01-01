from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.security import secret
from app.core.database import create_tables, SessionLocal, get_db
from app.models import Category, CafeTable, AdminUser
from app.models.base import AdminSetupState
from app.routers import auth, bills, menu, reports, archive, uploads, tables, guest, kitchen

ROOT = Path(__file__).resolve().parent.parent

@asynccontextmanager
async def lifespan(app):
    create_tables()
    with SessionLocal.begin() as db:
        if db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(731942003)"))
        admins = db.scalars(select(AdminUser.id).limit(2)).all()
        if len(admins) > 1:
            raise RuntimeError("Multiple existing admins require manual review; no accounts were changed")
        if admins and not db.get(AdminSetupState, 1):
            db.add(AdminSetupState(id=1, initialized=True))
        defaults = ["Hot Drinks", "Beverages", "Shakes", "Snacks", "Veg-Fries", "Non-veg Fries", "Sandwich", "Chinese", "Maggi & Pasta"]
        if not db.scalar(select(Category.id).limit(1)):
            for pos, name in enumerate(defaults):
                db.add(Category(name=name, position=pos))
        if not db.scalar(select(CafeTable.id).limit(1)):
            for n in range(1, 9):
                db.add(CafeTable(name=f"Table {n}", position=n))
            db.add(CafeTable(name="Parcel", position=99))
    yield

app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=secret, same_site="lax", https_only=settings.production)
for router in (auth, bills, menu, reports, archive, uploads, tables, guest, kitchen):
    app.include_router(router.router)
settings.upload_path.mkdir(parents=True, exist_ok=True)
class UploadFiles(StaticFiles):
    def lookup_path(self, path):
        found = super().lookup_path(path)
        if found[1] is None and self.directory != str(ROOT / "app/static/uploads"):
            return legacy_uploads.lookup_path(path)
        return found

legacy_uploads = StaticFiles(directory=ROOT / "app/static/uploads", check_dir=False)
app.mount("/uploads", UploadFiles(directory=str(settings.upload_path)), name="uploads")
app.mount("/static/uploads", UploadFiles(directory=str(settings.upload_path)), name="legacy-uploads")
app.mount("/static", StaticFiles(directory=ROOT / "app/static"), name="static")

@app.get("/health")
def health():
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}
    except Exception:
        # Do not return connection details, exception messages or credentials.
        return JSONResponse(status_code=503, content={"status": "unavailable", "database": "unavailable"})

@app.get("/")
def landing():
    # Public HTML is independent of the admin JavaScript and session state.
    return FileResponse(ROOT / "frontend/landing.html", headers={"Cache-Control": "no-store"})


@app.get("/order")
def guest_order(table: str | None = None, token: str | None = None,
                table_id: int | None = None, db: Session = Depends(get_db)):
    # Reject invalid/tampered QR links before serving the ordering interface.
    try:
        if not table or not token:
            raise HTTPException(403, "Invalid table link")
        guest.resolve_table(db, token, table, table_id)
    except HTTPException:
        return FileResponse(ROOT / "frontend/invalid_qr.html", status_code=403,
                            headers={"Cache-Control": "no-store"})
    return FileResponse(ROOT / "frontend/index.html", headers={"Cache-Control": "no-store"})


@app.get("/admin")
@app.get("/order/status")
@app.get("/customer")
def frontend():
    return FileResponse(ROOT / "frontend/index.html", headers={"Cache-Control": "no-store"})
