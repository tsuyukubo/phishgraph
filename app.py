#!/usr/bin/env python3
"""PhishGraph web UI.

Serves the single-page app and a small JSON API over the Relate store:

    GET  /api/stats          counts (emails, verdicts, campaigns, nodes, rels)
    GET  /api/emails         inbox list with risk score + verdict + campaign
    GET  /api/emails/<id>    detail: reasons, links, attachments, evidence paths
    GET  /api/graph          whole graph as nodes + relationships (for the canvas)
    GET  /api/campaigns      detected campaigns with members and shared infra
    POST /api/cypher         run a read-only Cypher query against the store
    POST /api/emails         add an email; it is scored and linked immediately

Run:  python app.py   (then open http://127.0.0.1:8000)
Seed first: python seed.py
"""

from __future__ import annotations

import hashlib
import re
import threading
from datetime import date

from flask import Flask, jsonify, request, send_from_directory

from phishgraph import store

app = Flask(__name__, static_folder="static", static_url_path="/static")
LOCK = threading.Lock()
READ_ONLY_FIRST = ("MATCH", "RETURN", "WITH", "EXPLAIN", "PROFILE", "UNWIND")
# Any write clause anywhere in the query rejects it, even when the query
# starts with MATCH (e.g. "MATCH (n) DETACH DELETE n").
WRITE_CLAUSE = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|CALL)\b", re.IGNORECASE
)


def _conn():
    return store.connect()


@app.get("/")
def index():
    return send_from_directory("static", "index.html")


@app.get("/api/stats")
def stats():
    with LOCK:
        conn = _conn()
        try:
            return jsonify(store.get_stats(conn))
        finally:
            conn.close()


@app.get("/api/emails")
def emails():
    with LOCK:
        conn = _conn()
        try:
            return jsonify(store.get_emails(conn))
        finally:
            conn.close()


@app.get("/api/emails/<email_id>")
def email_detail(email_id: str):
    with LOCK:
        conn = _conn()
        try:
            detail = store.get_email_detail(conn, email_id)
        finally:
            conn.close()
    if detail is None:
        return jsonify({"error": "email not found"}), 404
    return jsonify(detail)


@app.get("/api/graph")
def graph():
    with LOCK:
        conn = _conn()
        try:
            return jsonify(store.get_full_graph(conn))
        finally:
            conn.close()


@app.get("/api/campaigns")
def campaigns():
    with LOCK:
        conn = _conn()
        try:
            return jsonify(store.get_campaigns(conn))
        finally:
            conn.close()


@app.post("/api/cypher")
def cypher():
    query = (request.get_json(silent=True) or {}).get("query", "").strip()
    if not query:
        return jsonify({"error": "empty query"}), 400
    first = query.lstrip("(").split(None, 1)[0].upper() if query else ""
    if first not in READ_ONLY_FIRST or ";" in query or WRITE_CLAUSE.search(query):
        return jsonify({"error": "only single-statement read-only queries (MATCH/RETURN/WITH/...) are allowed here"}), 400
    with LOCK:
        conn = _conn()
        try:
            cursor = conn.execute(query)
            rows = [dict(r) for r in cursor]
            columns = [d[0] for d in (cursor.description or [])]
        except Exception as exc:  # noqa: BLE001 - surface engine errors to the UI
            return jsonify({"error": f"{type(exc).__name__}: {exc}"}), 400
        finally:
            conn.close()
    return jsonify({"columns": columns, "rows": rows})


@app.post("/api/emails")
def add_email():
    data = request.get_json(silent=True) or {}
    subject = (data.get("subject") or "").strip()
    sender = (data.get("sender_addr") or "").strip()
    body = (data.get("body") or "").strip()
    if not subject or not sender or "@" not in sender:
        return jsonify({"error": "subject and a valid sender address are required"}), 400
    links = []
    for raw in re.split(r"[\s,]+", data.get("links", "")):
        if raw.startswith("http://") or raw.startswith("https://"):
            links.append({"url": raw, "text": raw})
    attachments = []
    for name in re.split(r"[\s,]+", data.get("attachments", "")):
        if name:
            digest = hashlib.sha256(name.encode()).hexdigest()
            attachments.append({"filename": name, "sha256": digest})
    with LOCK:
        conn = _conn()
        try:
            existing = store.read_all_emails(conn)
            n = sum(1 for e in existing if e["id"].startswith("u"))
            email = {
                "id": f"u{n + 1:03d}",
                "subject": subject,
                "date": date.today().isoformat(),
                "sender_name": (data.get("sender_name") or sender.split("@")[0]).strip(),
                "sender_addr": sender,
                "body": body,
                "claimed_brand": data.get("claimed_brand") or None,
                "links": links,
                "attachments": attachments,
            }
            if data.get("reply_to"):
                email["reply_to"] = data["reply_to"].strip()
            brands_cfg = store.load_json("brands.json")
            store.insert_email(conn, email, brands_cfg["brands"])
            all_emails = store.read_all_emails(conn)
            campaigns, final = store.rescore_all(conn, all_emails, brands_cfg["brands"], brands_cfg)
            result = final[email["id"]]
            result["id"] = email["id"]
            result["campaigns"] = [c["id"] for c in campaigns if email["id"] in c["members"]]
            return jsonify(result), 201
        finally:
            conn.close()


if __name__ == "__main__":
    import os

    port = int(os.environ.get("PORT", "8000"))
    print("PhishGraph: http://127.0.0.1:%d  (seed first with: python seed.py)" % port)
    app.run(host="127.0.0.1", port=port, threaded=True)
