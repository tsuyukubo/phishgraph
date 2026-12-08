# PhishGraph — See the campaign behind the email

One-line pitch: **a phishing triage tool that finds the campaign behind a single
email by following the graph of shared infrastructure in Neo4j Relate.**

Built for the [Relate by Neo4j Hackathon](https://relate.devpost.com/) — theme
*Context, Connected*. A 1 min 35 s demo video is linked from the Devpost
project page (the video file itself is not stored in this repository).

## Use case

A security analyst gets one suspicious email. Is it a lone phish, or one shot
of a coordinated campaign? The answer lives in the *relationships*: the same
lookalike domain, the same short link, the same malicious attachment showing
up in other inboxes. PhishGraph loads mail into a Relate graph, scores each
message from explainable graph signals, and groups messages that share
infrastructure into campaigns — so one click shows *why* a message is
dangerous and *who else* got the same attack.

Who benefits: SOC analysts and IT admins triaging reported phishing, and
anyone learning how graph data exposes coordinated abuse.

## How Relate is used, and why

Relate is the whole data layer — there is no other database.

**Graph model**

```
(Email)-[:FROM]->(Sender)-[:USES_DOMAIN]->(Domain)
(Email)-[:CONTAINS_LINK]->(Url)-[:RESOLVES_TO]->(Domain)
(Email)-[:HAS_ATTACHMENT]->(Attachment)
(Email)-[:CLAIMS_BRAND]->(Brand)
(Domain)-[:IMPERSONATES]->(Brand)        # lookalike / typosquat domains only
(Email)-[:PART_OF_CAMPAIGN]->(Campaign)
```

**What Relate does for the main use case**

- **Campaign detection is a graph query.** One Cypher `UNION` query
  (`phishgraph/campaigns.py`, `PAIRS_QUERY`) finds every pair of emails that
  share a link domain, the exact same URL, an attachment hash, or a sender
  domain; connected components over those pairs are the campaigns. A
  component only becomes a campaign when a member already looks risky or
  the shared node itself is suspicious — so legitimate mail that happens to
  share `github.com` stays out.
- **Evidence is a graph path.** The detail view runs a variable-length Cypher
  path query between campaign co-members and draws it, so the analyst sees
  the exact shared infrastructure instead of taking a score on trust.
- **Exploration is Cypher.** The built-in console runs read-only Cypher
  against the live store (try the example query on the Cypher tab).

**Storage mode: directory store with a JSON snapshot — and why**

Relate can run in-memory, as a single `.rl` file, or as a directory. This
project uses a **directory store** at `data/phishgraph/`, opened with
`RELATE_SNAPSHOT_FORMAT=json`:

- *Not in-memory:* the graph must survive the app stopping, so judges can
  inspect it afterwards.
- *Not a single `.rl` file:* the directory store writes `graph.json`, a plain
  JSON snapshot of every node and relationship. Judges can read the whole
  graph without running anything: open `data/phishgraph/graph.json`.
- A second process can open the same store read-only while the app writes
  (`python seed.py --read-only-check` verifies this).

## Setup

Requires Python 3.9+ (developed on 3.12). No API keys, no server, no account —
everything runs locally and offline.

```sh
git clone <this repo>
cd relate-phishgraph
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python seed.py     # builds data/phishgraph/ from data/emails.json
.venv/bin/python app.py      # open http://127.0.0.1:8000
```

Or in one step: `./run.sh`.

**Verify it worked:** `seed.py` prints 27 emails, 3 campaigns, and the verdict
split (13 Phishing / 2 Suspicious / 12 Likely legitimate). `python seed.py
--read-only-check` reopens the store read-only and prints the same counts.

## Try it

- **Inbox** — 27 seeded emails (synthetic, `data/emails.json`). Click a row
  for the verdict, the point-by-point reasons, and the evidence graph.
- **Campaigns** — the three detected campaigns:
  1. *ParcelPost impersonation* (5 emails, shared `parcelpost-track.net`),
  2. *NorthBank impersonation* (4 emails, lookalike `northbank-secure.com` /
     typosquat `northbnak.com`),
  3. *Malicious attachments* (4 emails, one shared `.exe` hash).
  Two seeded borderline cases show the middle band: a marketing mail with a
  shortener + urgency language (35, Suspicious) and a vendor mail from a
  lookalike domain (55, Suspicious).
- **Graph** — the whole graph (94 nodes, 139 relationships), draggable.
- **Cypher console** — run read-only Cypher, e.g. the pre-filled query that
  lists phishing mail by score.
- **+ Add email** — paste a suspicious mail; it is inserted into the graph,
  scored, and linked to a campaign on the spot if it shares infrastructure
  (try the NorthBank example from the README's demo script: sender
  `security@northbank-secure.com`, link `https://northbank-secure.com/login`,
  brand NorthBank → 90, Phishing, campaign c2).

## Scoring (deterministic, explainable — no ML, no API calls)

| Signal | Points | Note |
| --- | --- | --- |
| Sender domain is not the claimed brand's real domain | +25 | spoofing |
| Lookalike / typosquat domain (substring or ≤2 edits) | +30 | once per email |
| Link uses a URL shortener | +15 | |
| Executable attachment | +10 | |
| Double-extension attachment (`*.pdf.exe`) | +10 | |
| Attachment hash reused in ≥2 emails | +10 | |
| Executable attachment from an unknown sender domain | +15 | |
| Urgency language (`urgent`, `24 hours`, `suspended`, …) | +10 | |
| Reply-To domain differs from sender domain | +10 | |
| Part of a detected campaign (shared infrastructure) | +20 (+5 if shared by ≥3) | from the graph |

Verdicts: **≥60 Phishing**, **35–59 Suspicious**, **<35 Likely legitimate**.
Scores cap at 100. Rules live in `phishgraph/scoring.py`; brand and keyword
lists in `data/brands.json`.

## Project structure

```
app.py                  Flask server + JSON API (stats, inbox, detail, graph, campaigns, cypher, add)
seed.py                 rebuild the Relate store from the seed data
phishgraph/
  store.py              Relate layer: schema, inserts, reads, rescoring
  scoring.py            deterministic risk rules
  campaigns.py          Cypher pair query + union-find campaign detection
data/
  emails.json           27 synthetic seed emails (no real mail, no personal data)
  brands.json           known brands, legit domains, shorteners, urgency keywords
  phishgraph/           the persistent Relate store (graph.json is committed)
static/                 single-page UI (no build step, no CDN dependencies)
demo/
  shots.py / make_video.sh   how the demo video was made (Playwright + ffmpeg)
tests/
  test_smoke.py         rebuild + API smoke test
```

## AI disclosure

This project was built with **Muse (an AI coding agent)** — it wrote the code,
the seed dataset, the UI, and this README from my design and review. No
generative-AI model is used at runtime: scoring is the deterministic rule set
above, and the app makes zero network calls. The seed emails are synthetic
and invented for the demo; no real email content is included.

## License

MIT — see [LICENSE](LICENSE).
