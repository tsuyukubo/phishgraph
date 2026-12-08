"""Deterministic, explainable phishing risk scoring for PhishGraph.

No ML model and no API key: every point is a named, auditable rule over the
graph (sender domain vs. claimed brand, lookalike domains, shared
infrastructure, attachments, urgency language). Campaign membership is
computed from the Relate graph (see campaigns.py) and added as a bonus.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

PHISHING_THRESHOLD = 60
SUSPICIOUS_THRESHOLD = 35


def levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def domain_of_address(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower().strip()


def domain_of_url(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def _norm(domain: str) -> str:
    """Strip dots/hyphens so 'parcel-post-delivery' still matches 'parcelpost'."""
    return re.sub(r"[^a-z0-9]", "", domain.lower())


def _core(domain: str) -> str:
    """Registered-ish core: first label(s) without the TLD."""
    parts = domain.lower().split(".")
    return parts[0] if len(parts) <= 2 else ".".join(parts[:-1])


def is_trusted_domain(domain: str, legit_domain: str) -> bool:
    domain = domain.lower()
    legit_domain = legit_domain.lower()
    return domain == legit_domain or domain.endswith("." + legit_domain)


def lookalike_reason(domain: str, brand: dict) -> str | None:
    """Return a reason string if `domain` impersonates the brand, else None."""
    legit = brand["legit_domain"]
    if is_trusted_domain(domain, legit):
        return None
    token = _norm(_core(legit))
    if token and token in _norm(domain):
        return f"lookalike domain '{domain}' imitates {brand['name']} ({legit})"
    if levenshtein(_norm(_core(domain)), token) <= 2:
        return f"typosquat domain '{domain}' is 1-2 edits from {brand['name']} ({legit})"
    return None


def base_signals(email: dict, brands: list[dict], cfg: dict, hash_counts: dict[str, int]) -> list[tuple[int, str]]:
    """Score an email without campaign context. Returns (points, reason) list."""
    signals: list[tuple[int, str]] = []
    text = (email.get("subject", "") + " " + email.get("body", "")).lower()
    sender_domain = domain_of_address(email["sender_addr"])
    brand = next((b for b in brands if b["name"] == email.get("claimed_brand")), None)

    # 1. Claimed brand vs. sender domain.
    # A lookalike domain counts once per email, even if it appears in both
    # the sender address and the links (same impersonation, one signal).
    lookalike_seen: set[str] = set()
    if brand:
        if not is_trusted_domain(sender_domain, brand["legit_domain"]):
            signals.append((25, f"sender domain '{sender_domain}' is not {brand['name']}'s real domain ({brand['legit_domain']})"))
        reason = lookalike_reason(sender_domain, brand)
        if reason:
            signals.append((30, reason))
            lookalike_seen.add(reason)

    # 2. Link domains.
    seen_link_domains: set[str] = set()
    for link in email.get("links", []):
        host = domain_of_url(link["url"])
        if not host or host in seen_link_domains:
            continue
        seen_link_domains.add(host)
        if host in cfg["shorteners"]:
            signals.append((15, f"link uses URL shortener '{host}'"))
        if brand:
            reason = lookalike_reason(host, brand)
            if reason and reason not in lookalike_seen:
                signals.append((30, f"link domain: {reason}"))
                lookalike_seen.add(reason)

    # 3. Attachments.
    exe_exts = tuple(cfg["executable_extensions"])
    known_legit = {b["legit_domain"] for b in brands}
    for att in email.get("attachments", []):
        name = att["filename"]
        lower = name.lower()
        is_exe = lower.endswith(exe_exts)
        double_ext = bool(re.search(r"\.[^.]+\.[a-z0-9]+$", lower)) and is_exe
        if is_exe:
            signals.append((10, f"executable attachment '{name}'"))
        if double_ext:
            signals.append((10, f"double-extension attachment '{name}' hides its real type"))
        if hash_counts.get(att["sha256"], 0) >= 2:
            signals.append((10, f"attachment hash {att['sha256'][:12]}… reused in {hash_counts[att['sha256']]} emails"))
        if is_exe and not any(is_trusted_domain(sender_domain, d) for d in known_legit):
            signals.append((15, "executable attachment from an unknown sender domain"))

    # 4. Urgency language.
    hits = sorted({kw for kw in cfg["urgency_keywords"] if kw in text})
    if hits:
        signals.append((10, f"urgency language: {', '.join(hits)}"))

    # 5. Reply-To mismatch.
    reply_to = email.get("reply_to")
    if reply_to and domain_of_address(reply_to) != sender_domain:
        signals.append((10, f"Reply-To '{reply_to}' differs from sender domain"))

    return signals


def campaign_bonus(email_id: str, campaigns: list[dict]) -> tuple[int, str] | None:
    """Bonus for belonging to a detected campaign (shared infrastructure)."""
    for camp in campaigns:
        if email_id in camp["members"]:
            top = camp.get("top_shared", camp["shared"][0])
            n = camp.get("top_shared_emails", 0)
            pts = 20
            extra = f" (shared by {n} emails)" if n >= 3 else ""
            if camp["max_shared_count"] >= 3:
                pts += 5
            return (pts, f"part of campaign '{camp['name']}': shares {top}{extra}")
    return None


def verdict(score: int) -> str:
    if score >= PHISHING_THRESHOLD:
        return "Phishing"
    if score >= SUSPICIOUS_THRESHOLD:
        return "Suspicious"
    return "Likely legitimate"


def score_all(emails: list[dict], brands: list[dict], cfg: dict, campaigns: list[dict]) -> dict[str, dict]:
    """Return {email_id: {score, verdict, reasons}} for every email."""
    hash_counts: dict[str, int] = {}
    for email in emails:
        for att in email.get("attachments", []):
            hash_counts[att["sha256"]] = hash_counts.get(att["sha256"], 0) + 1
    out: dict[str, dict] = {}
    for email in emails:
        signals = base_signals(email, brands, cfg, hash_counts)
        bonus = campaign_bonus(email["id"], campaigns)
        if bonus:
            signals.append(bonus)
        score = min(100, sum(p for p, _ in signals))
        reasons = [f"+{p} — {r}" for p, r in signals] or ["No risk signals found."]
        out[email["id"]] = {"score": score, "verdict": verdict(score), "reasons": reasons}
    return out
