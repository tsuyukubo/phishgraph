"""Smoke test: rebuild the store, verify counts/scores, exercise the API.

Run:  .venv/bin/python -m pytest tests/ -q   (or: .venv/bin/python tests/test_smoke.py)
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from phishgraph import store  # noqa: E402


def test_seed_and_scores():
    subprocess.run([sys.executable, "seed.py"], cwd=ROOT, check=True,
                   capture_output=True)
    conn = store.connect(read_only=True)
    try:
        stats = store.get_stats(conn)
        assert stats["emails"] == 27, stats
        assert stats["campaigns"] == 3, stats
        assert stats["phishing"] == 13, stats
        assert stats["suspicious"] == 2, stats
        emails = {e["id"]: e for e in store.get_emails(conn)}
        assert emails["m101"]["risk_score"] == 100
        assert emails["m101"]["verdict"] == "Phishing"
        assert emails["m501"]["verdict"] == "Suspicious"  # borderline: 35
        assert emails["m502"]["verdict"] == "Suspicious"  # borderline: 55
        assert emails["m401"]["risk_score"] == 0  # legit GitHub notice
        assert emails["m101"]["campaigns"] == ["c1"]
        assert emails["m202"]["campaigns"] == ["c2"]
        assert emails["m301"]["campaigns"] == ["c3"]
        assert emails["m401"]["campaigns"] == []  # shared github.com is not a campaign
        detail = store.get_email_detail(conn, "m101")
        subjects = {n.get("subject") for n in detail["evidence"]["nodes"]
                    if "Email" in n["labels"]}
        assert subjects == {
            "Your parcel could not be delivered",
            "Redelivery scheduled — confirm your address",
            "Customs fee required for your parcel",
            "Final notice: parcel will be returned",
            "Address confirmation needed",
        }, subjects
    finally:
        conn.close()


def test_api():
    from app import app

    client = app.test_client()
    assert client.get("/api/stats").get_json()["emails"] == 27
    assert client.get("/").status_code == 200
    rows = client.post(
        "/api/cypher",
        json={"query": "MATCH (e:Email) RETURN count(e) AS n"},
    ).get_json()["rows"]
    assert rows == [{"n": 27}]
    bad = client.post(
        "/api/cypher",
        json={"query": "MATCH (n) DETACH DELETE n"},
    )
    assert bad.status_code == 400  # writes are rejected
    added = client.post(
        "/api/emails",
        json={
            "subject": "Urgent: verify your NorthBank account",
            "sender_addr": "security@northbank-secure.com",
            "body": "Verify now or your account will be suspended in 24 hours.",
            "links": "https://northbank-secure.com/login",
            "claimed_brand": "NorthBank",
        },
    )
    assert added.status_code == 201, added.get_json()
    data = added.get_json()
    assert data["verdict"] == "Phishing" and data["campaigns"] == ["c2"], data


if __name__ == "__main__":
    try:
        test_seed_and_scores()
        test_api()
    finally:
        # Always restore the canonical 27-email store (the API test adds one).
        subprocess.run([sys.executable, "seed.py"], cwd=ROOT, check=True,
                       capture_output=True)
    print("smoke test OK")
