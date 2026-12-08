"""Relate storage layer for PhishGraph.

Graph model
-----------
    (Email)-[:FROM]->(Sender)-[:USES_DOMAIN]->(Domain)
    (Email)-[:CONTAINS_LINK]->(Url)-[:RESOLVES_TO]->(Domain)
    (Email)-[:HAS_ATTACHMENT]->(Attachment)
    (Email)-[:CLAIMS_BRAND]->(Brand)
    (Domain)-[:IMPERSONATES]->(Brand)          (lookalike / typosquat only)
    (Email)-[:PART_OF_CAMPAIGN]->(Campaign)

The store is a **directory store** opened at ``data/phishgraph/`` with
``RELATE_SNAPSHOT_FORMAT=json``. That choice is deliberate: judges can open
``data/phishgraph/graph.json`` and read the entire graph without running
anything, and a second process can open the same store read-only while the
app writes. An in-memory store would vanish on exit; a single ``.rl`` file
is opaque to inspection.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import relate

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
STORE_DIR = DATA_DIR / "phishgraph"

os.environ.setdefault("RELATE_SNAPSHOT_FORMAT", "json")


def connect(read_only: bool = False):
    return relate.connect(str(STORE_DIR), read_only=read_only)


def load_json(name: str):
    with open(DATA_DIR / name, encoding="utf-8") as f:
        return json.load(f)


def build_graph(conn, emails: list[dict], brands: list[dict]) -> None:
    """(Re)build the whole graph from the seed JSON files."""
    conn.execute("MATCH (n) DETACH DELETE n")
    for brand in brands:
        conn.execute(
            "CREATE (:Brand {name: $name, legit_domain: $domain})",
            {"name": brand["name"], "domain": brand["legit_domain"]},
        )
    for email in emails:
        insert_email(conn, email, brands)


def insert_email(conn, email: dict, brands: list[dict]) -> None:
    """Insert one email and its infrastructure nodes (MERGE-safe)."""
    from .scoring import domain_of_address, domain_of_url, lookalike_reason

    brand_by_name = {b["name"]: b for b in brands}
    conn.execute(
        "CREATE (e:Email {id: $id, subject: $subject, date: $date, "
        "sender_name: $sender_name, sender_addr: $sender_addr, "
        "body: $body, claimed_brand: $brand})",
        {
            "id": email["id"],
            "subject": email["subject"],
            "date": email["date"],
            "sender_name": email["sender_name"],
            "sender_addr": email["sender_addr"],
            "body": email["body"],
            "brand": email.get("claimed_brand"),
        },
    )
    sender_domain = domain_of_address(email["sender_addr"])
    # NOTE: (e) must be MATCH-bound in the same statement before MERGE-ing
    # a relationship off it. A bare MERGE (e:Email {id})-[:R]->(x) would
    # create a *new* Email node when the relationship does not exist yet.
    conn.execute(
        "MATCH (e:Email {id: $id}) "
        "MERGE (s:Sender {addr: $addr}) "
        "ON CREATE SET s.display_name = $name "
        "MERGE (d:Domain {name: $domain}) "
        "MERGE (e)-[:FROM]->(s) "
        "MERGE (s)-[:USES_DOMAIN]->(d)",
        {"addr": email["sender_addr"], "name": email["sender_name"],
         "domain": sender_domain, "id": email["id"]},
    )
    if email.get("reply_to"):
        reply_domain = domain_of_address(email["reply_to"])
        conn.execute(
            "MATCH (e:Email {id: $id}) "
            "MERGE (d:Domain {name: $domain}) "
            "MERGE (e)-[:REPLY_TO_DOMAIN]->(d)",
            {"domain": reply_domain, "id": email["id"]},
        )
    for link in email.get("links", []):
        host = domain_of_url(link["url"])
        conn.execute(
            "MATCH (e:Email {id: $id}) "
            "MERGE (u:Url {url: $url}) "
            "ON CREATE SET u.text = $text "
            "MERGE (d:Domain {name: $domain}) "
            "MERGE (e)-[:CONTAINS_LINK]->(u) "
            "MERGE (u)-[:RESOLVES_TO]->(d)",
            {"url": link["url"], "text": link.get("text", ""),
             "domain": host, "id": email["id"]},
        )
    for att in email.get("attachments", []):
        conn.execute(
            "MATCH (e:Email {id: $id}) "
            "MERGE (a:Attachment {sha256: $sha}) "
            "ON CREATE SET a.filename = $filename "
            "MERGE (e)-[:HAS_ATTACHMENT]->(a)",
            {"sha": att["sha256"], "filename": att["filename"], "id": email["id"]},
        )
    brand = brand_by_name.get(email.get("claimed_brand") or "")
    if brand:
        conn.execute(
            "MATCH (e:Email {id: $id}) "
            "MERGE (b:Brand {name: $brand}) "
            "ON CREATE SET b.legit_domain = $domain "
            "MERGE (e)-[:CLAIMS_BRAND]->(b)",
            {"id": email["id"], "brand": brand["name"], "domain": brand["legit_domain"]},
        )
        for dom in {sender_domain} | {domain_of_url(l["url"]) for l in email.get("links", [])}:
            if dom and lookalike_reason(dom, brand):
                conn.execute(
                    "MATCH (b:Brand {name: $brand}) "
                    "MERGE (d:Domain {name: $dom}) "
                    "MERGE (d)-[:IMPERSONATES]->(b)",
                    {"dom": dom, "brand": brand["name"]},
                )


def write_scores(conn, scores: dict[str, dict]) -> None:
    for email_id, result in scores.items():
        conn.execute(
            "MATCH (e:Email {id: $id}) "
            "SET e.risk_score = $score, e.verdict = $verdict, e.reasons = $reasons",
            {"id": email_id, "score": result["score"],
             "verdict": result["verdict"], "reasons": result["reasons"]},
        )


def write_campaigns(conn, campaigns: list[dict]) -> None:
    for camp in campaigns:
        conn.execute(
            "CREATE (c:Campaign {id: $id, name: $name, first_seen: $first, "
            "last_seen: $last, shared: $shared})",
            {"id": camp["id"], "name": camp["name"], "first": camp["first_seen"],
             "last": camp["last_seen"], "shared": camp["shared"]},
        )
        for member in camp["members"]:
            conn.execute(
                "MATCH (e:Email {id: $id}), (c:Campaign {id: $cid}) "
                "MERGE (e)-[:PART_OF_CAMPAIGN]->(c)",
                {"id": member, "cid": camp["id"]},
            )


def get_emails(conn) -> list[dict]:
    rows = conn.execute(
        "MATCH (e:Email) "
        "OPTIONAL MATCH (e)-[:PART_OF_CAMPAIGN]->(c:Campaign) "
        "RETURN e.id AS id, e.subject AS subject, e.date AS date, "
        "e.sender_name AS sender_name, e.sender_addr AS sender_addr, "
        "e.claimed_brand AS claimed_brand, e.risk_score AS risk_score, "
        "e.verdict AS verdict, collect(c.id) AS campaigns "
        "ORDER BY e.date DESC, e.id"
    )
    out = []
    for r in rows:
        d = dict(r)
        d["campaigns"] = [c for c in (d.get("campaigns") or []) if c]
        out.append(d)
    return out


def get_email_detail(conn, email_id: str) -> dict | None:
    row = conn.execute(
        "MATCH (e:Email {id: $id}) "
        "OPTIONAL MATCH (e)-[:PART_OF_CAMPAIGN]->(c:Campaign) "
        "RETURN e AS email, collect(c.name) AS campaigns",
        {"id": email_id},
    ).single()
    if row is None:
        return None
    email = dict(row["email"])
    email["campaigns"] = [c for c in row["campaigns"] if c]
    links = [dict(r) for r in conn.execute(
        "MATCH (e:Email {id: $id})-[:CONTAINS_LINK]->(u:Url)-[:RESOLVES_TO]->(d:Domain) "
        "RETURN u.url AS url, u.text AS text, d.name AS domain",
        {"id": email_id})]
    attachments = [dict(r) for r in conn.execute(
        "MATCH (e:Email {id: $id})-[:HAS_ATTACHMENT]->(a:Attachment) "
        "RETURN a.filename AS filename, a.sha256 AS sha256",
        {"id": email_id})]
    # Evidence: paths from this email to other members of the SAME campaign
    # only (via shared domains, URLs, attachment hashes). Mail outside the
    # campaign — e.g. a newsletter sharing the public bit.ly domain — is
    # deliberately excluded.
    graph = conn.execute(
        "MATCH p=(e:Email {id: $id})-[*2..4]-(o:Email), "
        "(e)-[:PART_OF_CAMPAIGN]->(c:Campaign)<-[:PART_OF_CAMPAIGN]-(o) "
        "WHERE o.id <> $id RETURN p",
        {"id": email_id},
    ).graph()
    email["links"] = links
    email["attachments"] = attachments
    email["evidence"] = _graph_to_json(graph)
    return email


def _graph_to_json(graph) -> dict:
    nodes = []
    for n in graph.nodes:
        props = dict(n)
        props["labels"] = list(n.labels)
        props["element_id"] = n.element_id
        nodes.append(props)
    rels = [
        {"from": r.start_node_element_id, "to": r.end_node_element_id, "type": r.type}
        for r in graph.relationships
    ]
    return {"nodes": nodes, "relationships": rels}


def get_full_graph(conn) -> dict:
    graph = conn.execute(
        "MATCH (n) OPTIONAL MATCH (n)-[r]->(m) RETURN n, r, m"
    ).graph()
    return _graph_to_json(graph)


def get_campaigns(conn) -> list[dict]:
    rows = conn.execute(
        "MATCH (c:Campaign) "
        "OPTIONAL MATCH (e:Email)-[:PART_OF_CAMPAIGN]->(c) "
        "RETURN c.id AS id, c.name AS name, c.first_seen AS first_seen, "
        "c.last_seen AS last_seen, c.shared AS shared, "
        "collect(e.id) AS members, "
        "collect(e.risk_score) AS scores "
        "ORDER BY c.id"
    )
    out = []
    for r in rows:
        d = dict(r)
        d["members"] = [m for m in d["members"] if m]
        d["scores"] = [s for s in d["scores"] if s is not None]
        d["avg_score"] = round(sum(d["scores"]) / len(d["scores"])) if d["scores"] else 0
        out.append(d)
    return out


def read_all_emails(conn) -> list[dict]:
    """Rebuild the seed-shaped email dicts from the graph (for rescoring)."""
    emails: list[dict] = []
    for row in conn.execute(
        "MATCH (e:Email) RETURN e.id AS id, e.subject AS subject, "
        "e.date AS date, e.sender_name AS sender_name, "
        "e.sender_addr AS sender_addr, e.body AS body, "
        "e.claimed_brand AS claimed_brand ORDER BY e.id"
    ):
        email = dict(row)
        reply_rows = list(conn.execute(
            "MATCH (e:Email {id: $id})-[:REPLY_TO_DOMAIN]->(d:Domain) "
            "RETURN d.name AS domain",
            {"id": email["id"]},
        ))
        if reply_rows:
            email["reply_to"] = "reply@" + reply_rows[0]["domain"]
        email["links"] = [dict(r) for r in conn.execute(
            "MATCH (e:Email {id: $id})-[:CONTAINS_LINK]->(u:Url) "
            "RETURN u.url AS url, u.text AS text",
            {"id": email["id"]})]
        email["attachments"] = [dict(r) for r in conn.execute(
            "MATCH (e:Email {id: $id})-[:HAS_ATTACHMENT]->(a:Attachment) "
            "RETURN a.filename AS filename, a.sha256 AS sha256",
            {"id": email["id"]})]
        emails.append(email)
    return emails


def rescore_all(conn, emails: list[dict], brands: list[dict], cfg: dict) -> tuple[list[dict], dict[str, dict]]:
    """Base scores -> campaign detection -> final scores; persist all.

    Returns (campaigns, final_scores). Old Campaign nodes are removed first.
    """
    from . import campaigns as camp
    from . import scoring

    base = scoring.score_all(emails, brands, cfg, campaigns=[])
    base_scores = {k: v["score"] for k, v in base.items()}
    found = camp.detect_campaigns(conn, emails, brands, base_scores,
                                  shorteners=set(cfg.get("shorteners", [])))
    final = scoring.score_all(emails, brands, cfg, campaigns=found)
    conn.execute("MATCH (c:Campaign) DETACH DELETE c")
    write_scores(conn, final)
    write_campaigns(conn, found)
    return found, final


def get_stats(conn) -> dict:
    emails = conn.execute("MATCH (e:Email) RETURN count(e) AS n").single()["n"]
    phishing = conn.execute(
        "MATCH (e:Email {verdict: 'Phishing'}) RETURN count(e) AS n").single()["n"]
    suspicious = conn.execute(
        "MATCH (e:Email {verdict: 'Suspicious'}) RETURN count(e) AS n").single()["n"]
    camps = conn.execute("MATCH (c:Campaign) RETURN count(c) AS n").single()["n"]
    nodes = conn.execute("MATCH (n) RETURN count(n) AS n").single()["n"]
    rels = conn.execute("MATCH ()-[r]->() RETURN count(r) AS n").single()["n"]
    return {
        "emails": emails,
        "phishing": phishing,
        "suspicious": suspicious,
        "campaigns": camps,
        "nodes": nodes,
        "relationships": rels,
    }
