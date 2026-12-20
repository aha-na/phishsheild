"""Shared URL-only feature extraction for PhishSheild.

Leading ``www`` is canonicalised away so ``example.com`` and
``www.example.com`` produce identical feature vectors. No network requests
are made. Brand names are intentionally excluded from suspicious tokens:
a brand appearing in its own domain is not, by itself, a phishing signal.
"""
from __future__ import annotations

import ipaddress
import math
import re
from collections import Counter
from urllib.parse import urlsplit, urlunsplit

SUSPICIOUS_TOKENS = (
    "login", "signin", "sign-in", "log-in", "verify", "verification",
    "authenticate", "account", "banking", "secure", "security", "update",
    "confirm", "password", "credential", "wallet", "authorize", "recover",
    "suspend", "support", "billing", "invoice", "free", "bonus", "claim",
    "token", "alert", "identity", "unlock", "webscr", "ebayisapi",
)
DOMAIN_REPUTATION_PATH = __import__("pathlib").Path(__file__).resolve().parent / "trusted_domains.json"

def get_trusted_domain_match(hostname: str) -> dict | None:
    """Return curated domain-reputation metadata for an exact domain or subdomain.

    A match is contextual reputation, not proof that every hosted page/content is safe.
    """
    host = (hostname or "").lower().strip(".").encode("idna").decode("ascii")
    try:
        entries = __import__("json").loads(DOMAIN_REPUTATION_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        entries = []
    for entry in entries:
        domain = str(entry.get("domain", "")).lower().strip(".")
        if host == domain or host.endswith("." + domain):
            return {"domain": domain, "service": entry.get("service", domain), "category": entry.get("category", "platform")}
    return None

def get_brand_impersonation_match(hostname: str) -> dict | None:
    """Detect a curated brand's exact domain embedded before another registrable domain.

    Example: nodejs.org.attacker.example is not trusted; it is flagged because
    the complete nodejs.org label sequence appears inside the hostname.
    Exact domains and their genuine subdomains are handled by the trusted rule.
    This is a heuristic signal, not proof of malicious intent.
    """
    host = (hostname or "").lower().strip(".").encode("idna").decode("ascii")
    if get_trusted_domain_match(host):
        return None
    try:
        entries = __import__("json").loads(DOMAIN_REPUTATION_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        entries = []
    for entry in entries:
        domain = str(entry.get("domain", "")).lower().strip(".")
        # Match the complete trusted domain as hostname labels, followed by
        # another label. Do not match partial strings such as fakegithub.com.
        if domain and ("." + domain + ".") in ("." + host + "."):
            return {"domain": domain, "service": entry.get("service", domain),
                    "hostname": host, "category": entry.get("category", "platform")}
    return None


def is_trusted_platform_domain(hostname: str) -> bool:
    """Compatibility helper: true for an exact curated domain or its subdomains."""
    return get_trusted_domain_match(hostname) is not None


HIGH_RISK_TLDS = {
    "xyz", "top", "tk", "ml", "cf", "gq", "buzz", "rest", "fit", "club",
    "cc", "work", "icu", "cam", "monster", "surf", "click",
}
FEATURE_NAMES = [
    "url_length", "hostname_length", "path_length", "query_length",
    "is_https", "is_ip_address", "subdomain_count", "domain_hyphen_count",
    "digit_count", "special_char_count", "at_symbol_count", "percent_count",
    "hostname_entropy", "url_entropy", "high_risk_tld", "suspicious_token_count",
    "uses_port",
]


def _entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = Counter(value)
    n = len(value)
    return -sum((count / n) * math.log2(count / n) for count in counts.values())


def canonicalize_url(raw_url: str) -> tuple[str, str]:
    value = str(raw_url).strip()
    if not value:
        raise ValueError("URL cannot be empty")
    candidate = value if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value) else "http://" + value
    try:
        parsed = urlsplit(candidate)
        hostname = (parsed.hostname or "").lower().strip(".")
        if not hostname:
            raise ValueError("Please enter a valid URL with a hostname")
        # Canonicalise only the conventional www prefix. Other subdomains remain.
        if hostname.startswith("www."):
            hostname = hostname[4:]
        try:
            ipaddress.ip_address(hostname)
            is_ip = True
        except ValueError:
            is_ip = False
        port = parsed.port
        netloc = hostname + (f":{port}" if port is not None else "")
        canonical = urlunsplit((parsed.scheme.lower(), netloc, parsed.path or "", parsed.query or "", ""))
        return canonical, hostname
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Please enter a valid URL with a hostname and valid port") from exc


def extract_url_features(raw_url: str) -> dict[str, float]:
    canonical, hostname = canonicalize_url(raw_url)
    parsed = urlsplit(canonical)
    path, query = parsed.path or "", parsed.query or ""
    labels = hostname.split(".")
    tld = labels[-1] if len(labels) > 1 else ""
    try:
        uses_port = int(parsed.port is not None)
    except ValueError:
        uses_port = 1
    try:
        ipaddress.ip_address(hostname)
        is_ip = 1
    except ValueError:
        is_ip = 0
    lowered = canonical.lower()
    return {
        "url_length": float(len(canonical)),
        "hostname_length": float(len(hostname)),
        "path_length": float(len(path)),
        "query_length": float(len(query)),
        "is_https": float(parsed.scheme == "https"),
        "is_ip_address": float(is_ip),
        "subdomain_count": float(max(0, len(labels) - 2) if not is_ip else 0),
        "domain_hyphen_count": float(hostname.count("-")),
        "digit_count": float(sum(ch.isdigit() for ch in canonical)),
        "special_char_count": float(sum(ch in "-_.~%=&?@!#$^&*+;,:" for ch in canonical)),
        "at_symbol_count": float(canonical.count("@")),
        "percent_count": float(canonical.count("%")),
        "hostname_entropy": float(_entropy(hostname)),
        "url_entropy": float(_entropy(canonical)),
        "high_risk_tld": float(tld in HIGH_RISK_TLDS),
        "suspicious_token_count": float(sum(token in lowered for token in SUSPICIOUS_TOKENS)),
        "uses_port": float(uses_port),
    }


def feature_row(raw_url: str) -> list[float]:
    features = extract_url_features(raw_url)
    return [features[name] for name in FEATURE_NAMES]
