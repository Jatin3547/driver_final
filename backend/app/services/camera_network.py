"""Validation for operator-authorized local/network camera endpoints."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

from app.core.config import settings


def trusted_camera_hosts() -> set[str]:
    return {
        item.strip()
        for item in str(settings.droidcam_trusted_hosts).split(",")
        if item.strip()
    }


def is_authorized_camera_host(host: str) -> bool:
    """Allow local camera networks, plus explicitly trusted Tailscale hosts.

    CGNAT/Tailscale addresses are never trusted as a whole range: an exact
    address must be present in DROIDCAM_TRUSTED_HOSTS.
    """
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.version != 4:
        return False
    if address.is_private or address.is_loopback or address.is_link_local:
        return True
    # RFC 5737 documentation space remains useful for deterministic probes.
    if address in ipaddress.ip_network("192.0.2.0/24"):
        return True
    tailscale_range = ipaddress.ip_network("100.64.0.0/10")
    return address in tailscale_range and str(address) in trusted_camera_hosts()


def validate_camera_endpoint(host: str, port: int) -> str:
    host = host.strip()
    if not is_authorized_camera_host(host):
        raise ValueError("Camera host is not an authorized private or trusted Tailscale address")
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Camera port must be between 1 and 65535")
    return f"http://{host}:{port}/video"


def validate_camera_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Camera URL must be an HTTP(S) video address without credentials")
    if not is_authorized_camera_host(parsed.hostname):
        raise ValueError("Camera URL host is not authorized")
    if parsed.port is not None and not 1 <= parsed.port <= 65535:
        raise ValueError("Camera URL port must be between 1 and 65535")
    return url.strip()
