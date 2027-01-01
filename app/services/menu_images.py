import ipaddress
import re
from urllib.parse import urlsplit

from fastapi import HTTPException

LEGACY_IMAGES = {"coffee", "chai", "shake", "fries", "sandwich", "lime", "noodles", "pasta", "bread"}


def validate_image(value, existing=""):
    value = value.strip()
    if not value:
        return ""
    # Existing preset labels are retained for compatibility, but no longer rendered as photos.
    if value == existing and value in LEGACY_IMAGES:
        return value
    if re.fullmatch(r"/(?:static/)?uploads/[A-Za-z0-9_-]+\.(?:png|jpe?g|webp)", value, re.IGNORECASE):
        return value
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if host:
            host = host.rstrip(".")
        port = parts.port
        if (parts.scheme not in {"https", "http"} or not host or parts.username is not None
                or parts.password is not None or any(ord(c) < 33 or ord(c) == 127 for c in value)
                or host.lower() == "localhost" or host.lower().endswith((".localhost", ".local"))):
            raise ValueError()
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if ("." not in host or not re.fullmatch(r"[A-Za-z0-9.-]+", host)
                    or all(re.fullmatch(r"(?:0x[0-9a-fA-F]+|[0-9]+)", part) for part in host.split("."))):
                raise ValueError()
        else:
            if not address.is_global:
                raise ValueError()
    except (ValueError, UnicodeError):
        raise HTTPException(400, "Use a public HTTP(S) image URL or an uploaded image")
    return value
