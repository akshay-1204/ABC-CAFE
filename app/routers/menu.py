from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.auth import require_admin
from app.core.database import get_db
from app.models import Category, MenuItem, OrderItem
from app.schemas.api import MenuChangeRequest
from app.services.menu_images import validate_image
from app.services.serializers import serialize_menu

router = APIRouter(prefix="/api", tags=["menu"])

@router.get("/menu")
def menu(db: Session = Depends(get_db), _=Depends(require_admin)):
    return serialize_menu(db.scalars(select(Category).order_by(Category.position, Category.id)).all(),
                          db.scalars(select(MenuItem).order_by(MenuItem.position, MenuItem.id)).all())

@router.post("/menu")
def change(p: MenuChangeRequest, db: Session = Depends(get_db), _=Depends(require_admin)):
    model = Category if p.type == "category" else MenuItem
    obj = db.get(model, p.id) if p.id else None
    if p.id and not obj: raise HTTPException(404, "Not found")
    if p.delete:
        if not obj: raise HTTPException(404, "Not found")
        if p.type == "category":
            if db.scalar(select(MenuItem.id).where(MenuItem.category_id == obj.id).limit(1)):
                raise HTTPException(400, "Move items before deleting category")
            db.delete(obj)
        elif db.scalar(select(OrderItem.id).where(OrderItem.menu_item_id == obj.id).limit(1)):
            obj.visible = False
        else:
            db.delete(obj)
    else:
        name = (p.name or "").strip()
        if not name: raise HTTPException(400, "Name required")
        if p.type == "category":
            if len(name) > 100: raise HTTPException(400, "Category name exceeds 100 characters")
            if db.scalar(select(Category.id).where(Category.name == name, Category.id != p.id)):
                raise HTTPException(409, "Category already exists")
            if not obj:
                obj = Category()
                db.add(obj)
            obj.name, obj.position, obj.is_active = name, p.position, p.visible
        else:
            if not p.category_id or not db.get(Category, p.category_id) or p.price is None:
                raise HTTPException(400, "Valid category and price required")
            image = validate_image(p.image, obj.image if obj else "")
            if not obj:
                obj = MenuItem()
                db.add(obj)
            obj.name, obj.category_id, obj.price = name, p.category_id, p.price
            obj.image, obj.position, obj.visible = image, p.position, p.visible
    db.commit()
    return {"ok": True}

