"""URL validation, canonicalization, and SSRF protection utilities."""

import ipaddress
import socket
from urllib.parse import urlparse, urlunparse


class URLSecurityError(ValueError):
    """Raised when a URL fails syntax validation or SSRF security checks."""


class DNSResolutionError(URLSecurityError):
    """Raised when DNS resolution fails for a target hostname."""


_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.google.internal",
        "instance-data",
    }
)

_BLOCKED_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".localdomain",
)

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")


def is_blocked_ip(ip_str: str) -> bool:
    """Return True if an IP address is private, loopback, link-local, reserved, or non-global."""
    try:
        ip_obj = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True

    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        if is_blocked_ip(str(ip_obj.ipv4_mapped)):
            return True

    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NETWORK:
        return True

    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    )


def validate_and_normalize_url(raw_url: str) -> str:
    """Validate HTTP(S) URL syntax, reject dangerous hosts/IP literals, and canonicalize."""
    cleaned = raw_url.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        raise URLSecurityError("URL must not be empty or contain whitespace.")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise URLSecurityError("Only HTTP and HTTPS URLs are allowed.")

    if parsed.username is not None or parsed.password is not None:
        raise URLSecurityError("URLs containing embedded credentials are not allowed.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise URLSecurityError("URL must include a valid hostname.")

    if hostname in _BLOCKED_HOSTNAMES or any(
        hostname.endswith(suffix) for suffix in _BLOCKED_HOST_SUFFIXES
    ):
        raise URLSecurityError(f"Blocked internal or reserved hostname: '{hostname}'.")

    # Reject explicit IP literals in blocked ranges
    try:
        ipaddress.ip_address(hostname)
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False

    if is_ip_literal:
        if is_blocked_ip(hostname):
            raise URLSecurityError("Access to private, loopback, link-local, or reserved IP addresses is blocked.")
    elif "." not in hostname:
        raise URLSecurityError("URL hostname must be a valid public domain name.")

    # Validate explicit port if provided
    try:
        port = parsed.port
    except ValueError as exc:
        raise URLSecurityError("URL contains an invalid port.") from exc

    if port is not None and not (1 <= port <= 65535):
        raise URLSecurityError("URL port out of valid range.")

    # Strip default port for canonicalization
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None

    host_netloc = f"[{hostname}]" if ":" in hostname else hostname
    netloc = f"{host_netloc}:{port}" if port is not None else host_netloc

    path = parsed.path.rstrip("/")

    # Drop fragment for canonical deduplication
    return urlunparse((scheme, netloc, path, "", parsed.query, ""))


def validate_url_with_dns(raw_url: str) -> str:
    """Normalize URL and verify DNS resolution does not map to any blocked IP range."""
    normalized = validate_and_normalize_url(raw_url)
    parsed = urlparse(normalized)
    hostname = (parsed.hostname or "").strip().lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    # Skip DNS lookup if hostname is already a validated public IP literal
    try:
        ipaddress.ip_address(hostname)
        if is_blocked_ip(hostname):
            raise URLSecurityError("Blocked IP address target.")
        return normalized
    except ValueError:
        pass

    try:
        addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise DNSResolutionError(f"DNS resolution failed for host '{hostname}'.") from exc

    if not addr_info:
        raise DNSResolutionError(f"DNS returned no addresses for host '{hostname}'.")

    for _, _, _, _, sockaddr in addr_info:
        resolved_ip = str(sockaddr[0])
        if is_blocked_ip(resolved_ip):
            raise URLSecurityError(
                f"Resolved IP address for '{hostname}' falls within a blocked internal/reserved range."
            )

    return normalized


def is_same_site_host(candidate_host: str, root_host: str) -> bool:
    """Return True if candidate_host matches root_host or its www/subdomain variant."""
    cand = candidate_host.lower().strip(".")
    root = root_host.lower().strip(".")
    if cand == root:
        return True
    root_bare = root[4:] if root.startswith("www.") else root
    cand_bare = cand[4:] if cand.startswith("www.") else cand
    return cand_bare == root_bare or cand.endswith(f".{root_bare}")
