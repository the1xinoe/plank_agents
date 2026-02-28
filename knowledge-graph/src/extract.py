#!/usr/bin/env python3
"""Memory Graph: Extract entities and relationships from text using LLM.

Reads text (daily files, transcripts, etc.), calls the gateway for extraction,
writes results to SQLite knowledge graph.

Usage:
  python3 extract.py --file memory/2026-02-26.md
  python3 extract.py --dir memory/ --since 2026-02-20
  python3 extract.py --text "Jude moved from NYC to Miami on Feb 26"
"""

import os
import sys
import json
import sqlite3
import argparse
import glob
from datetime import datetime, timezone

import httpx

DB_PATH = os.path.expanduser("~/.openclaw/memory-graph.db")
SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")
GATEWAY_URL = "http://127.0.0.1:18789/v1/chat/completions"
EXTRACT_MODEL = "anthropic/claude-haiku-3.5-20241022"  # cheap + fast for extraction

EXTRACTION_PROMPT = """You are an entity and relationship extractor for an AI agent's knowledge graph. Given a text passage, extract:

1. **Entities** (nodes): people, places, projects, tools, concepts, organizations, events, patterns, lessons, strategies
2. **Relationships** (edges): connections between entities

**TOP PRIORITY — BUGS & ERRORS**: Extract every bug, error, failure, and fix with maximum detail. Include:
- The error message or symptom (in the summary)
- What caused it
- What fixed it
- What tool/service/config was involved
These are the MOST valuable nodes in the graph. When the agent hits an error, it queries this graph first.

**SECOND PRIORITY**: Focus on the agent's (Thelx's) internal processes — reasoning patterns, problem-solving strategies, lessons learned, debugging approaches, workarounds discovered, mistakes made. These are MORE valuable than biographical facts about the human (Jude). Extract "Jude lives in X" type facts sparingly; extract "discovered that X approach works better than Y because Z" eagerly.

Good entity types to extract: bug, error, fix, pattern, lesson, workaround, strategy, mistake, insight, technique
Good relations for these: fixed_by, caused_by, solved_by, has_symptom, has_error, replaced_by, better_than, led_to, discovered_via, learned_from, failed_because

Output ONLY valid JSON in this exact format:
```json
{
  "nodes": [
    {"name": "Clipboard Paste Workaround", "type": "technique", "summary": "Use clipboard paste instead of keystrokes for web forms — gateway intercepts keystrokes"},
    {"name": "Coordinate Scaling", "type": "lesson", "summary": "Image model coords × 1.25 = cliclick logical coords on retina Mac"}
  ],
  "edges": [
    {"source": "Clipboard Paste Workaround", "target": "Gateway Keystroke Interception", "relation": "solved_by", "context": "Discovered clipboard paste bypasses gateway intercepting keystrokes"},
    {"source": "Thelx", "target": "Coordinate Scaling", "relation": "learned", "context": "Calibrated after image model coordinates didn't match screen space"}
  ]
}
```

Rules:
- Use lowercase for relation types: lives_in, works_on, uses, related_to, discussed_with, owns, created, part_of, moved_from, colleague_of, client_of, instance_of, depends_on, configured_with, learned, learned_from, caused_by, solved_by, replaced_by, better_than, led_to, discovered_via, failed_because, works_with
- Entity names should be canonical (e.g. "Jude" not "jude" or "Jude (blurr)")
- Keep summaries short (one line)
- Prioritize: lessons, patterns, techniques, workarounds, debugging insights > biographical facts
- For technical content: extract tools, configs, ports, services as entities too
- If something CHANGED (moved, updated, replaced), create an edge for the new state AND note the old state
- Don't extract trivial things (articles, pronouns, generic words)
- Output ONLY the JSON block, nothing else
"""


def get_gateway_token():
    token = os.environ.get("OPENCLAW_GATEWAY_TOKEN")
    if token:
        return token
    config_path = os.path.expanduser("~/.openclaw/openclaw.json")
    try:
        with open(config_path) as f:
            config = json.load(f)
            return config["gateway"]["auth"]["token"]
    except Exception:
        print("ERROR: No gateway token found.", file=sys.stderr)
        sys.exit(1)


def init_db():
    """Create database and tables if needed."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    with open(SCHEMA_PATH) as f:
        db.executescript(f.read())
    db.commit()
    return db


def extract_entities(text, token, timestamp=None):
    """Call LLM to extract entities and relationships from text."""
    if not timestamp:
        timestamp = datetime.now(timezone.utc).isoformat()

    # Chunk if too long (keep under ~3k tokens input)
    max_chars = 8000
    if len(text) > max_chars:
        chunks = [text[i:i+max_chars] for i in range(0, len(text), max_chars)]
    else:
        chunks = [text]

    all_nodes = []
    all_edges = []

    for chunk in chunks:
        try:
            response = httpx.post(
                GATEWAY_URL,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": EXTRACT_MODEL,
                    "max_tokens": 2000,
                    "messages": [
                        {"role": "system", "content": EXTRACTION_PROMPT},
                        {"role": "user", "content": f"Extract entities and relationships from this text (timestamp: {timestamp}):\n\n{chunk}"}
                    ]
                },
                timeout=120
            )
            response.raise_for_status()
            result = response.json()
            content = result["choices"][0]["message"]["content"]

            # Parse JSON from response (handle markdown code blocks)
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]

            data = json.loads(content.strip())
            all_nodes.extend(data.get("nodes", []))
            all_edges.extend(data.get("edges", []))

        except Exception as e:
            print(f"  Extraction error: {e}", file=sys.stderr)
            continue

    return all_nodes, all_edges


def upsert_node(db, name, node_type, summary, timestamp):
    """Insert or update a node. Returns node ID."""
    cursor = db.execute(
        "SELECT id, mention_count FROM nodes WHERE name = ? AND type = ?",
        (name, node_type)
    )
    row = cursor.fetchone()

    if row:
        node_id, count = row
        db.execute(
            "UPDATE nodes SET last_seen = ?, mention_count = ?, summary = COALESCE(?, summary) WHERE id = ?",
            (timestamp, count + 1, summary, node_id)
        )
        return node_id
    else:
        cursor = db.execute(
            "INSERT INTO nodes (name, type, summary, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)",
            (name, node_type, summary, timestamp, timestamp)
        )
        return cursor.lastrowid


def upsert_edge(db, source_id, target_id, relation, context, timestamp, happened_at=None):
    """Insert or update an edge. Returns edge ID."""
    learned_at = datetime.now(timezone.utc).isoformat()

    cursor = db.execute(
        "SELECT id, weight FROM edges WHERE source_id = ? AND target_id = ? AND relation = ?",
        (source_id, target_id, relation)
    )
    row = cursor.fetchone()

    if row:
        edge_id, weight = row
        db.execute(
            "UPDATE edges SET last_seen = ?, weight = ?, context = COALESCE(?, context) WHERE id = ?",
            (timestamp, weight + 0.5, context, edge_id)
        )
        return edge_id
    else:
        cursor = db.execute(
            "INSERT INTO edges (source_id, target_id, relation, context, happened_at, learned_at, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (source_id, target_id, relation, context, happened_at, learned_at, timestamp, timestamp)
        )
        new_edge_id = cursor.lastrowid

        # Contradiction detection: check for conflicting edges on same source+relation
        # e.g. Jude --lives_in--> NYC vs Jude --lives_in--> Miami
        EXCLUSIVE_RELATIONS = {"lives_in", "located_in", "works_at", "current_role", "current_status"}
        if relation in EXCLUSIVE_RELATIONS:
            cursor2 = db.execute(
                "SELECT id, target_id FROM edges WHERE source_id = ? AND relation = ? AND id != ? AND valid = 1",
                (source_id, relation, new_edge_id)
            )
            for old_id, old_target in cursor2.fetchall():
                if old_target != target_id:
                    db.execute(
                        "UPDATE edges SET valid = 0, invalidated_by = ? WHERE id = ?",
                        (new_edge_id, old_id)
                    )
                    old_name = db.execute("SELECT name FROM nodes WHERE id = ?", (old_target,)).fetchone()
                    new_name = db.execute("SELECT name FROM nodes WHERE id = ?", (target_id,)).fetchone()
                    print(f"  [CONTRADICTION] {relation}: {old_name[0] if old_name else '?'} → {new_name[0] if new_name else '?'} (invalidated edge {old_id})", file=sys.stderr)

        return new_edge_id


def process_extraction(db, nodes, edges, episode_id, timestamp):
    """Write extracted nodes and edges to the database."""
    node_map = {}  # name -> id

    for node in nodes:
        name = node.get("name", "").strip()
        ntype = node.get("type", "concept").strip().lower()
        summary = node.get("summary", "").strip() or None
        if not name:
            continue
        node_id = upsert_node(db, name, ntype, summary, timestamp)
        node_map[name] = node_id
        if episode_id:
            db.execute("INSERT OR IGNORE INTO episode_links (episode_id, node_id) VALUES (?, ?)",
                       (episode_id, node_id))

    for edge in edges:
        source_name = edge.get("source", "").strip()
        target_name = edge.get("target", "").strip()
        relation = edge.get("relation", "related_to").strip().lower()
        context = edge.get("context", "").strip() or None

        source_id = node_map.get(source_name)
        target_id = node_map.get(target_name)

        # If node wasn't in this batch, try to find it in DB
        if not source_id:
            cursor = db.execute("SELECT id FROM nodes WHERE name = ?", (source_name,))
            row = cursor.fetchone()
            if row:
                source_id = row[0]
            else:
                source_id = upsert_node(db, source_name, "concept", None, timestamp)
                node_map[source_name] = source_id

        if not target_id:
            cursor = db.execute("SELECT id FROM nodes WHERE name = ?", (target_name,))
            row = cursor.fetchone()
            if row:
                target_id = row[0]
            else:
                target_id = upsert_node(db, target_name, "concept", None, timestamp)
                node_map[target_name] = target_id

        edge_id = upsert_edge(db, source_id, target_id, relation, context, timestamp)
        if episode_id:
            db.execute("INSERT OR IGNORE INTO episode_links (episode_id, edge_id) VALUES (?, ?)",
                       (episode_id, edge_id))

    db.commit()
    return len(node_map), len(edges)


def process_file(db, filepath, token):
    """Extract from a file and store in graph."""
    print(f"Processing: {filepath}")

    # Check if already processed
    cursor = db.execute("SELECT id FROM episodes WHERE source = ? AND extracted = 1", (filepath,))
    if cursor.fetchone():
        print(f"  Already extracted, skipping.")
        return 0, 0

    with open(filepath) as f:
        text = f.read()

    if len(text.strip()) < 50:
        print(f"  Too short, skipping.")
        return 0, 0

    # Determine timestamp from filename or file mtime
    basename = os.path.basename(filepath)
    if basename.startswith("20") and basename.endswith(".md"):
        # Daily file: memory/2026-02-26.md
        date_str = basename.replace(".md", "")
        timestamp = f"{date_str}T12:00:00Z"
    else:
        mtime = os.path.getmtime(filepath)
        timestamp = datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()

    # Create episode
    cursor = db.execute(
        "INSERT INTO episodes (source, timestamp, content, extracted) VALUES (?, ?, ?, 0)",
        (filepath, timestamp, text[:5000])  # store first 5k chars
    )
    episode_id = cursor.lastrowid
    db.commit()

    # Extract
    nodes, edges = extract_entities(text, token, timestamp)
    print(f"  Extracted: {len(nodes)} nodes, {len(edges)} edges")

    if nodes or edges:
        n_nodes, n_edges = process_extraction(db, nodes, edges, episode_id, timestamp)
        db.execute("UPDATE episodes SET extracted = 1 WHERE id = ?", (episode_id,))
        db.commit()
        print(f"  Stored: {n_nodes} nodes, {n_edges} edges")
        return n_nodes, n_edges
    else:
        db.execute("UPDATE episodes SET extracted = 1 WHERE id = ?", (episode_id,))
        db.commit()
        return 0, 0


def query_node(db, name):
    """Query all edges connected to a node."""
    cursor = db.execute("SELECT id, name, type, summary, mention_count, last_seen FROM nodes WHERE name LIKE ?", (f"%{name}%",))
    nodes = cursor.fetchall()

    if not nodes:
        print(f"No nodes matching '{name}'")
        return

    for node in nodes:
        nid, nname, ntype, summary, mentions, last_seen = node
        print(f"\n{'='*60}")
        print(f"  {nname} ({ntype}) — mentioned {mentions}x, last seen {last_seen}")
        if summary:
            print(f"  {summary}")

        # Outgoing edges
        cursor = db.execute("""
            SELECT e.relation, n.name, n.type, e.context, e.weight, e.valid
            FROM edges e JOIN nodes n ON e.target_id = n.id
            WHERE e.source_id = ? ORDER BY e.weight DESC
        """, (nid,))
        outgoing = cursor.fetchall()
        if outgoing:
            print(f"  Connections →")
            for rel, target, ttype, ctx, weight, valid in outgoing:
                status = "" if valid else " [INVALIDATED]"
                print(f"    --{rel}--> {target} ({ttype}) [w={weight:.1f}]{status}")
                if ctx:
                    print(f"       {ctx}")

        # Incoming edges
        cursor = db.execute("""
            SELECT e.relation, n.name, n.type, e.context, e.weight, e.valid
            FROM edges e JOIN nodes n ON e.source_id = n.id
            WHERE e.target_id = ? ORDER BY e.weight DESC
        """, (nid,))
        incoming = cursor.fetchall()
        if incoming:
            print(f"  Connections ←")
            for rel, source, stype, ctx, weight, valid in incoming:
                status = "" if valid else " [INVALIDATED]"
                print(f"    <--{rel}-- {source} ({stype}) [w={weight:.1f}]{status}")
                if ctx:
                    print(f"       {ctx}")


def stats(db):
    """Print graph statistics."""
    n_nodes = db.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
    n_edges = db.execute("SELECT COUNT(*) FROM edges WHERE valid = 1").fetchone()[0]
    n_episodes = db.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
    n_types = db.execute("SELECT type, COUNT(*) FROM nodes GROUP BY type ORDER BY COUNT(*) DESC").fetchall()

    print(f"\n📊 Memory Graph Stats")
    print(f"  Nodes: {n_nodes}")
    print(f"  Edges: {n_edges} (valid)")
    print(f"  Episodes: {n_episodes}")
    print(f"  Node types:")
    for ntype, count in n_types:
        print(f"    {ntype}: {count}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Memory Graph: extract entities from text")
    parser.add_argument("--file", help="Process a single file")
    parser.add_argument("--dir", help="Process all .md files in directory")
    parser.add_argument("--since", help="Only process files modified after this date (YYYY-MM-DD)")
    parser.add_argument("--text", help="Extract from inline text")
    parser.add_argument("--query", help="Query a node by name")
    parser.add_argument("--stats", action="store_true", help="Show graph statistics")
    parser.add_argument("--db", default=DB_PATH, help="Database path")
    args = parser.parse_args()

    DB_PATH = args.db
    db = init_db()
    token = get_gateway_token()

    if args.stats:
        stats(db)
    elif args.query:
        query_node(db, args.query)
    elif args.text:
        timestamp = datetime.now(timezone.utc).isoformat()
        nodes, edges = extract_entities(args.text, token, timestamp)
        cursor = db.execute(
            "INSERT INTO episodes (source, timestamp, content, extracted) VALUES (?, ?, ?, 1)",
            ("inline", timestamp, args.text)
        )
        episode_id = cursor.lastrowid
        n, e = process_extraction(db, nodes, edges, episode_id, timestamp)
        print(f"Extracted: {n} nodes, {e} edges")
    elif args.file:
        process_file(db, args.file, token)
    elif args.dir:
        files = sorted(glob.glob(os.path.join(args.dir, "*.md")))
        if args.since:
            files = [f for f in files if os.path.basename(f).replace(".md", "") >= args.since]
        total_n, total_e = 0, 0
        for f in files:
            n, e = process_file(db, f, token)
            total_n += n
            total_e += e
        print(f"\nTotal: {total_n} nodes, {total_e} edges from {len(files)} files")
    else:
        parser.print_help()

    db.close()

    # Auto-cleanup after extraction
    import subprocess
    cleanup_script = os.path.join(os.path.dirname(__file__), "cleanup.py")
    if os.path.exists(cleanup_script):
        subprocess.run([sys.executable, cleanup_script, "--apply"], cwd=os.path.dirname(__file__))
