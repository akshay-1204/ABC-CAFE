from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter, Depends, File, UploadFile, HTTPException
from app.core.auth import require_admin
from app.core.config import settings

router = APIRouter(prefix="/api", tags=["uploads"])

@router.post("/upload")
async def upload(file: UploadFile = File(...), _=Depends(require_admin)):
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024: raise HTTPException(413, "Image exceeds 5 MB")
    if data.startswith(b"\x89PNG\r\n\x1a\n"): ext = ".png"
    elif data.startswith(b"\xff\xd8\xff"): ext = ".jpg"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP": ext = ".webp"
    else: raise HTTPException(400, "Use PNG, JPEG or WebP")
    name = uuid4().hex + ext
    dest = settings.upload_path / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return {"image": "/uploads/" + name}

