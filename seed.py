#!/usr/bin/env python3
"""Rebuild the PhishGraph Relate store from the seed data.

    python seed.py [--read-only-check]

Steps: build the graph from data/emails.json -> score every email on its
own signals -> detect campaigns from shared infrastructure (Cypher) ->
add the campaign bonus to the scores -> persist Campaign nodes and scores.

The store is a directory store (data/phishgraph/) with a JSON snapshot, so
after this runs, data/phishgraph/graph.json holds the whole graph in plain
JSON for judges to inspect without running anything.
"""

from __future__ import annotations

import argparse
import shutil

from phishgraph import store


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--read-only-check", action="store_true",
                        help="verify the store by reopening it read-only")
    args = parser.parse_args()

    brands_cfg = store.load_json("brands.json")
    brands = brands_cfg["brands"]
    emails = store.load_json("emails.json")

    shutil.rmtree(store.STORE_DIR, ignore_errors=True)
    conn = store.connect()
    store.build_graph(conn, emails, brands)
    found, final = store.rescore_all(conn, emails, brands, brands_cfg)
    conn.close()

    print(f"emails: {len(emails)}")
    for c in found:
        print(f"campaign {c['id']}: {c['name']} — {len(c['members'])} emails "
              f"({c['first_seen']} to {c['last_seen']})")
    verdicts: dict[str, int] = {}
    for v in final.values():
        verdicts[v["verdict"]] = verdicts.get(v["verdict"], 0) + 1
    print("verdicts:", verdicts)
    print("store:", store.STORE_DIR)
    print("graph.json present:", (store.STORE_DIR / "graph.json").exists())

    if args.read_only_check:
        reader = store.connect(read_only=True)
        stats = store.get_stats(reader)
        print("read-only check:", stats)
        reader.close()


if __name__ == "__main__":
    main()
