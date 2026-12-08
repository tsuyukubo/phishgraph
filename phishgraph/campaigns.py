"""Campaign detection on the Relate graph.

Two emails belong to the same campaign when they share infrastructure:
the same link domain, the exact same URL, the same attachment hash, or the
same sender domain. The pairs come from Cypher; connected components are
computed with union-find in Python.

A component is a *campaign* (not just shared legitimate infrastructure)
when at least one member already looks risky on its own (base score >= 35)
or when the shared node itself is suspicious (a lookalike domain, a
shared attachment hash, or a URL shortener).
"""

from __future__ import annotations

PAIRS_QUERY = """
MATCH (e:Email)-[:CONTAINS_LINK]->(u:Url)-[:RESOLVES_TO]->(d:Domain)<-[:RESOLVES_TO]-(u2:Url)<-[:CONTAINS_LINK]-(o:Email)
WHERE e.id < o.id
RETURN e.id AS a, o.id AS b, 'domain ' + d.name AS shared
UNION
MATCH (e:Email)-[:CONTAINS_LINK]->(u:Url)<-[:CONTAINS_LINK]-(o:Email)
WHERE e.id < o.id
RETURN e.id AS a, o.id AS b, 'url ' + u.url AS shared
UNION
MATCH (e:Email)-[:HAS_ATTACHMENT]->(at:Attachment)<-[:HAS_ATTACHMENT]-(o:Email)
WHERE e.id < o.id
RETURN e.id AS a, o.id AS b, 'attachment hash ' + at.sha256 AS shared
UNION
MATCH (e:Email)-[:FROM]->(s:Sender)-[:USES_DOMAIN]->(d:Domain)<-[:USES_DOMAIN]-(s2:Sender)<-[:FROM]-(o:Email)
WHERE e.id < o.id
RETURN e.id AS a, o.id AS b, 'sender domain ' + d.name AS shared
"""


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _shared_kind_value(shared: str) -> tuple[str, str]:
    """Split a 'kind value' shared-infra label into (kind, value)."""
    for prefix in ("sender domain ", "attachment hash ", "domain ", "url "):
        if shared.startswith(prefix):
            return prefix.strip(), shared[len(prefix):]
    return "", shared


def _short_shared(shared: str) -> str:
    kind, value = _shared_kind_value(shared)
    if kind == "attachment hash" and len(value) > 12:
        return f"attachment hash {value[:12]}…"
    return shared


def _shared_is_suspicious(shared: str, emails_by_id: dict, brands: list[dict]) -> bool:
    from .scoring import is_trusted_domain, lookalike_reason

    kind, value = _shared_kind_value(shared)
    if kind == "attachment hash":
        return True
    if kind == "url":
        host = value.split("/")[2] if "://" in value else ""
        return host in {"bit.ly", "t.co", "tinyurl.com", "short.link", "rb.gy", "is.gd", "cutt.ly"}
    domain = value
    if any(is_trusted_domain(domain, b["legit_domain"]) for b in brands):
        return False  # the brand's own (sub)domain: legitimate shared infra
    return any(lookalike_reason(domain, b) for b in brands)


def detect_campaigns(conn, emails: list[dict], brands: list[dict],
                     base_scores: dict[str, int], shorteners: set[str] | None = None) -> list[dict]:
    """Return [{id, name, members, shared, max_shared_count, first_seen, last_seen}]."""
    shorteners = shorteners or set()
    emails_by_id = {e["id"]: e for e in emails}
    rows = list(conn.execute(PAIRS_QUERY))
    uf = UnionFind()
    comp_shared: dict[str, list[str]] = {}
    comp_pairs: dict[str, list[tuple[str, str, str]]] = {}
    for row in rows:
        shared = row["shared"]
        if shared.startswith("domain ") and shared.split(" ", 1)[1] in shorteners:
            continue  # a public shortener domain links unrelated mail; exact URLs still count
        uf.union(row["a"], row["b"])
        root = uf.find(row["a"])
        comp_shared.setdefault(root, []).append(shared)
        comp_pairs.setdefault(root, []).append((row["a"], row["b"], shared))

    # Group members per component.
    components: dict[str, list[str]] = {}
    for email in emails:
        root = uf.find(email["id"])
        if root in comp_shared:  # only components with at least one shared link
            components.setdefault(root, []).append(email["id"])

    campaigns: list[dict] = []
    for root, members in sorted(components.items()):
        shared = sorted({_short_shared(s) for s in comp_shared[root]})
        suspicious = any(_shared_is_suspicious(s, emails_by_id, brands) for s in shared)
        risky_member = any(base_scores.get(m, 0) >= 35 for m in members)
        if not (suspicious or risky_member):
            continue  # shared legitimate infrastructure (e.g. github.com notices)
        shared_counts: dict[str, int] = {}
        shared_emails: dict[str, set[str]] = {}
        for s in comp_shared[root]:
            short = _short_shared(s)
            shared_counts[short] = shared_counts.get(short, 0) + 1
        for a, b, s in comp_pairs[root]:
            shared_emails.setdefault(_short_shared(s), set()).update([a, b])
        top_shared = max(shared_counts, key=lambda s: shared_counts[s])
        _, top_value = _shared_kind_value(top_shared)
        member_emails = [emails_by_id[m] for m in members]
        claimed = [e["claimed_brand"] for e in member_emails if e.get("claimed_brand")]
        brand = max(set(claimed), key=claimed.count) if claimed else None
        if brand:
            name = f"{brand} impersonation via {top_value}"
        else:
            name = f"Malicious attachments — {top_shared}"
        dates = sorted(e["date"] for e in member_emails)
        campaigns.append(
            {
                "id": "",  # numbered below, after filtering
                "name": name,
                "members": sorted(members),
                "shared": shared,
                "top_shared": top_shared,
                "top_shared_emails": len(shared_emails.get(top_shared, set())),
                "max_shared_count": max(shared_counts.values()),
                "first_seen": dates[0],
                "last_seen": dates[-1],
            }
        )
    for i, camp in enumerate(campaigns, 1):
        camp["id"] = f"c{i}"
    return campaigns
