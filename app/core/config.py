import os
from pathlib import Path
from ipaddress import ip_address
from urllib.parse import urlsplit
import re
from dataclasses import dataclass
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", override=False)

def database_url():
    value = os.getenv("DATABASE_URL", "")
    if not value:
        raise RuntimeError("DATABASE_URL is required")
    if value.startswith("postgres://"):
        value = "postgresql://" + value[len("postgres://"):]
    if value.startswith("postgresql://"):
        value = "postgresql+psycopg://" + value[len("postgresql://"):]
    if value.startswith("sqlite:///") and os.getenv("TESTING") == "true":
        return value
    if not value.startswith("postgresql+psycopg://"):
        raise RuntimeError("DATABASE_URL must use PostgreSQL with psycopg")
    return value

def is_production():
    return os.getenv("RENDER", "").lower() == "true" or os.getenv("PRODUCTION", "").lower() == "true"


def valid_public_origin(value, production=False):
    """Accept an origin only; never generate a QR from a request Host header."""
    base = value.strip().rstrip("/")
    try:
        parsed = urlsplit(base)
        host = parsed.hostname
        port = parsed.port  # Reject malformed ports.
        if (parsed.scheme not in {"http", "https"} or not host
                or parsed.path or parsed.query or parsed.fragment
                or parsed.username is not None or parsed.password is not None
                or any(ord(c) <= 32 or ord(c) == 127 for c in base)
                or (production and parsed.scheme != "https")):
            return ""
        try:
            address = ip_address(host)
        except ValueError:
            if (len(host) > 253 or host.endswith(".") or "." not in host
                    or host.endswith((".localhost", ".local"))
                    or all(re.fullmatch(r"(?:0x[0-9a-fA-F]+|[0-9]+)", part) for part in host.split("."))
                    or any(not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part) for part in host.split("."))):
                return ""
        else:
            if (address.is_loopback or address.is_unspecified or address.is_link_local
                    or address.is_multicast or address.is_reserved
                    or (production and not address.is_global)):
                return ""
        return base
    except (ValueError, UnicodeError):
        return ""


def public_base_url():
    production = is_production()
    configured = valid_public_origin(os.getenv("PUBLIC_BASE_URL", ""), production)
    if configured:
        return configured
    # Render can supply its own real external HTTPS origin when no valid explicit
    # origin is present. Never fall back to an HTTP LAN origin in production.
    if os.getenv("RENDER", "").lower() == "true":
        return valid_public_origin(os.getenv("RENDER_EXTERNAL_URL", ""), True)
    return ""


@dataclass(frozen=True)
class Settings:
    database_url: str = database_url()
    session_secret: str = os.getenv("SESSION_SECRET", "")
    upload_dir: str = os.getenv("UPLOAD_DIR", "app/static/uploads")
    @property
    def upload_path(self):
        path = Path(self.upload_dir)
        return path if path.is_absolute() else Path(__file__).resolve().parents[2] / path

    public_base_url: str = public_base_url()
    production: bool = is_production()
    app_name: str = "Chill Chapter Cafe"

settings = Settings()

