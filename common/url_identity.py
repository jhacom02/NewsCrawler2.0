from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

TRACKING_KEYS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "utm_id",
        "fbclid",
        "gclid",
        "igshid",
        "mc_cid",
        "mc_eid",
        "ncid",
        "ref",
        "ref_src",
        "outputtype",
        "ocid",
    }
)


def legacy_normalize_link(link: str) -> str:
    parsed = urlparse(link)
    domain = parsed.netloc
    if domain.startswith("www."):
        domain = domain[4:]
    return f"{domain}{parsed.path.rstrip('/')}"


def canonical_url(link: str) -> str:
    parsed = urlparse(link.strip())
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    pairs = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        if key.lower() in TRACKING_KEYS:
            continue
        pairs.append((key, value))
    pairs.sort()
    query = urlencode(pairs)
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower() or "https", host, path, "", query, ""))


def article_key(link: str) -> str:
    return canonical_url(link)
