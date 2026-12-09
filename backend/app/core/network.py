"""
Trusted reverse-proxy client IP extraction utilities.

Never trusts X-Forwarded-For, X-Real-IP, or Forwarded headers unless the direct
TCP peer IP matches an explicitly configured CIDR in TRUSTED_PROXY_CIDRS.
"""

import ipaddress
import logging
from typing import List, Optional, Sequence, Union

from fastapi import Request

from backend.app.core.config import settings

logger = logging.getLogger(__name__)

_IPNetwork = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


def parse_trusted_proxy_networks(cidrs: Sequence[str]) -> List[_IPNetwork]:
    """Parses CIDR entries safely, ignoring blank/invalid strings with a warning."""
    networks: List[_IPNetwork] = []
    for raw in cidrs or ():
        entry = str(raw).strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_PROXY_CIDRS entry: %r", entry)
    return networks


def _is_ip_in_networks(ip_str: str, networks: Sequence[_IPNetwork]) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return any(addr in net for net in networks)


def get_client_ip(
    request: Request,
    trusted_proxy_cidrs: Optional[Sequence[str]] = None,
) -> str:
    """
    Extracts the authentic client IP address safely:
    1. Always reads the direct socket peer (`request.client.host`).
    2. If TRUSTED_PROXY_CIDRS is empty or the direct peer is NOT in a trusted CIDR,
       all forwarded headers are ignored and the socket peer IP is returned.
    3. If the direct peer IS trusted, parses `X-Forwarded-For` from right to left,
       stripping consecutive trusted proxy hops until reaching the first untrusted
       client address.
    """
    peer_ip = (
        request.client.host.strip()
        if request.client and request.client.host
        else "127.0.0.1"
    )

    cidrs = (
        settings.TRUSTED_PROXY_CIDRS
        if trusted_proxy_cidrs is None
        else trusted_proxy_cidrs
    )
    trusted_nets = parse_trusted_proxy_networks(cidrs)
    if not trusted_nets or not _is_ip_in_networks(peer_ip, trusted_nets):
        return peer_ip

    if hasattr(request.headers, "getlist"):
        xff_values = request.headers.getlist("x-forwarded-for")
    else:
        single_xff = request.headers.get("x-forwarded-for")
        xff_values = [single_xff] if single_xff else []

    if not xff_values:
        return peer_ip

    # Walk right-to-left across all X-Forwarded-For header values in arrival order:
    # the proxy closest to us appends the peer IP; spoofed left-most entries are
    # never trusted past an untrusted hop.
    hops = [
        part.strip()
        for header_val in xff_values
        if header_val
        for part in str(header_val).split(",")
        if part.strip()
    ]
    for hop in reversed(hops):
        try:
            normalized = str(ipaddress.ip_address(hop))
        except ValueError:
            # Malformed hop stops traversal safely -> fall back to peer_ip
            return peer_ip
        if not _is_ip_in_networks(normalized, trusted_nets):
            return normalized

    # All entries in X-Forwarded-For were themselves trusted proxy hops
    return peer_ip
