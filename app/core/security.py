import secrets
import time
from collections import defaultdict
from threading import Lock
from itsdangerous import URLSafeSerializer, BadSignature
from fastapi import HTTPException, Request
from app.core.config import settings

secret = settings.session_secret
if not secret or secret == "change-this-secret":
    if settings.production:
        raise RuntimeError("Set a strong SESSION_SECRET for production")
    secret = "local-development-only-change-before-deployment"

def sign(value, salt):
    return URLSafeSerializer(secret, salt=salt).dumps(value)

def unsign(token, salt):
    try:
        return URLSafeSerializer(secret, salt=salt).loads(token)
    except BadSignature:
        raise HTTPException(403, "Invalid or expired guest link")

_attempts = defaultdict(list)
_lock = Lock()
def limit(request: Request, scope: str, maximum: int):
    # Per-process safeguard. Deploy a shared rate limiter for multiple instances.
    key = (scope, request.client.host if request.client else "unknown")
    now = time.monotonic()
    with _lock:
        recent = [t for t in _attempts[key] if now - t < 60]
        if len(recent) >= maximum:
            raise HTTPException(429, "Please try again later")
        recent.append(now)
        _attempts[key] = recent
        if len(_attempts) > 10000:
            for k in list(_attempts):
                if not _attempts[k] or now - _attempts[k][-1] >= 60:
                    del _attempts[k]

