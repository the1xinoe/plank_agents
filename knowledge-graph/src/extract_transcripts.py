#!/usr/bin/env python3
"""Extract knowledge from ambient transcripts with high confidence bar.

Only extracts facts that are clearly stated and unambiguous.
Skips anything that looks like mistranscription or lacks context.

Usage:
  python3 extract_transcripts.py                  # today's transcript
  python3 extract_transcripts.py 2026-02-27       # specific date
  python3 extract_transcripts.py --all             # all transcripts
"""

import os
import sys
import json
import glob
import sqlite3
import httpx
import time
from datetime import datetime, timezone

DB_PATH = os.path.expanduser("~/.openclaw/memory-graph.db")
SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")
TRANSCRIPT_DIR = os.path.expanduser("~/.openclaw/workspace/memory/ambient/transcripts")
EXTRACT_MODEL = "anthropic/claude-haiku-3.5-20241022"

TRANSCRIPT_EXTRACTION_PROMPT = """You are an entity and relationship extractor processing AMBIENT AUDIO TRANSCRIPTS.

These transcripts are from a room microphone with speech-to-text. They are NOISY:
- Words are frequently misheard or garbled
- Multiple speakers may overlap
- Names, technical terms, and numbers may be wrong
- Context is often incomplete — you're hearing fragments of conversations

**YOUR RULES — BE EXTREMELY CONSERVATIVE:**

1. ONLY extract facts you are HIGHLY confident about (>90% sure the transcript is accurate)
2. SKIP anything that looks like a mistranscription, typo, or garbled audio
3. SKIP vague references — "that thing", "the project", "he said" without clear context
4. SKIP numbers, prices, dates unless they appear multiple times consistently
5. DO extract: clear project names, company names, people mentioned by name multiple times, explicit technical discussions, stated opinions/decisions
6. DO extract: relationships that are explicitly stated ("X works at Y", "we're using Z")
7. When uncertain, DO NOT extract. Empty output is better than wrong output.

Focus on: projects, companies, people, tools, decisions, opinions, plans
Node types: person, organization, project, tool, concept, decision, opinion, plan

Output ONLY valid JSON:
```json
{
  "nodes": [
    {"name": "Example Corp", "type": "organization", "summary": "Company discussed in context of trading"}
  ],
  "edges": [
    {"source": "Jude", "target": "Example Corp", "relation": "discussed", "context": "Mentioned evaluating their product"}
  ]
}
```

If nothing is extractable with high confidence, return: {"nodes": [], "edges": []}
"""


def get_gateway_token():
    config_path = os.path.expanduser("~/.openclaw/openclaw.json")
    try:
        with open(config_path) as f:
            config = json.load(f)
            return config["gateway"]["auth"]["token"]
    except Exception:
        print("ERROR: No gateway token found.", file=sys.stderr)
        sys.exit(1)


def extract_from_transcript(text, token):
    """Call LLM to extract entities from transcript text."""
    try:
        resp = httpx.post(
            "http://127.0.0.1:18789/v1/chat/completions",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={
                "model": EXTRACT_MODEL,
                "max_tokens": 2000,
                "messages": [
                    {"role": "system", "content": TRANSCRIPT_EXTRACTION_PROMPT},
                    {"role": "user", "content": f"Transcript:\n\n{text}"}
                ]
            },
            timeout=60
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]

        # Parse JSON from response
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]

        data = json.loads(content.strip())
        return data.get("nodes", []), data.get("edges", [])
    except Exception as e:
        print(f"  Extraction error: {e}", file=sys.stderr)
        return [], []


def process_extraction(db, nodes, edges, timestamp):
    """Write extracted nodes and edges to the database."""
    from datetime import datetime as dt
    ts = timestamp or dt.now(timezone.utc).isoformat()
    n_count = e_count = 0

    for node in nodes:
        name = node.get("name", "").strip()
        if not name:
            continue
        existing = db.execute("SELECT id FROM nodes WHERE LOWER(name) = LOWER(?)", (name,)).fetchone()
        if existing:
            db.execute("UPDATE nodes SET last_seen = ? WHERE id = ?", (ts, existing[0]))
        else:
            db.execute(
                "INSERT INTO nodes (name, type, summary, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)",
                (name, node.get("type", "concept"), node.get("summary", ""), ts, ts)
            )
            n_count += 1

    for edge in edges:
        src = edge.get("source", "").strip()
        tgt = edge.get("target", "").strip()
        rel = edge.get("relation", "related_to")
        if not src or not tgt:
            continue
        src_row = db.execute("SELECT id FROM nodes WHERE LOWER(name) = LOWER(?)", (src,)).fetchone()
        tgt_row = db.execute("SELECT id FROM nodes WHERE LOWER(name) = LOWER(?)", (tgt,)).fetchone()
        if not src_row or not tgt_row:
            continue
        existing = db.execute(
            "SELECT id, weight FROM edges WHERE source_id = ? AND target_id = ? AND relation = ?",
            (src_row[0], tgt_row[0], rel)
        ).fetchone()
        if existing:
            db.execute("UPDATE edges SET last_seen = ?, weight = ? WHERE id = ?",
                       (ts, existing[1] + 0.5, existing[0]))
        else:
            db.execute(
                "INSERT INTO edges (source_id, target_id, relation, context, weight, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (src_row[0], tgt_row[0], rel, edge.get("context", ""), 1.0, ts, ts)
            )
            e_count += 1

    db.commit()
    return n_count, e_count


def main():
    token = get_gateway_token()
    db = sqlite3.connect(DB_PATH)

    if "--all" in sys.argv:
        files = sorted(glob.glob(os.path.join(TRANSCRIPT_DIR, "*.md")))
    elif len(sys.argv) > 1 and sys.argv[1] != "--all":
        files = [os.path.join(TRANSCRIPT_DIR, f"{sys.argv[1]}.md")]
    else:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        files = [os.path.join(TRANSCRIPT_DIR, f"{today}.md")]

    total_n = total_e = 0
    for filepath in files:
        if not os.path.exists(filepath):
            print(f"No transcript: {filepath}")
            continue

        with open(filepath) as f:
            text = f.read()

        if len(text.strip()) < 50:
            print(f"Transcript too short, skipping: {filepath}")
            continue

        print(f"Processing: {filepath} ({len(text)} chars)")
        nodes, edges = extract_from_transcript(text, token)
        print(f"  Extracted: {len(nodes)} nodes, {len(edges)} edges")

        if nodes or edges:
            n, e = process_extraction(db, nodes, edges, datetime.now(timezone.utc).isoformat())
            print(f"  Stored: {n} new nodes, {e} new edges")
            total_n += n
            total_e += e

    print(f"\nTotal: {total_n} nodes, {total_e} edges")
    db.close()

    # Auto-cleanup
    import subprocess
    cleanup_script = os.path.join(os.path.dirname(__file__), "cleanup.py")
    if os.path.exists(cleanup_script):
        subprocess.run([sys.executable, cleanup_script, "--apply"], cwd=os.path.dirname(__file__))


if __name__ == "__main__":
    main()
