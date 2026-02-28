#!/usr/bin/env python3
"""Memory Graph Query Tool: traverse the knowledge graph.

Designed to be called by the agent mid-conversation. Returns structured
context from the graph — relevant nodes, edges, and paths.

Usage:
  # Find everything about a topic
  python3 query.py "Jude"

  # Find connections between two things
  python3 query.py --path "Jude" "Lighter"

  # Find all nodes of a type
  python3 query.py --type person

  # Find recent activity
  python3 query.py --recent 7

  # Full graph dump (small graphs only)
  python3 query.py --dump

  # Stats
  python3 query.py --stats

  # Search by relationship type
  python3 query.py --relation lives_in
"""

import os
import sys
import json
import sqlite3
import argparse
from datetime import datetime, timezone, timedelta

DB_PATH = os.path.expanduser("~/.openclaw/memory-graph.db")


def get_db():
    if not os.path.exists(DB_PATH):
        print("No memory graph found. Run extract.py first.")
        sys.exit(1)
    return sqlite3.connect(DB_PATH)


def search_node(db, query):
    """Find nodes matching a query string. Returns full context for each."""
    cursor = db.execute(
        "SELECT id, name, type, summary, mention_count, first_seen, last_seen FROM nodes WHERE name LIKE ? ORDER BY mention_count DESC",
        (f"%{query}%",)
    )
    nodes = cursor.fetchall()

    if not nodes:
        # Try partial match on summary too
        cursor = db.execute(
            "SELECT id, name, type, summary, mention_count, first_seen, last_seen FROM nodes WHERE summary LIKE ? ORDER BY mention_count DESC",
            (f"%{query}%",)
        )
        nodes = cursor.fetchall()

    results = []
    for nid, name, ntype, summary, mentions, first_seen, last_seen in nodes:
        node_data = {
            "name": name,
            "type": ntype,
            "summary": summary,
            "mentions": mentions,
            "first_seen": first_seen,
            "last_seen": last_seen,
            "outgoing": [],
            "incoming": []
        }

        # Outgoing edges
        cursor = db.execute("""
            SELECT e.relation, n.name, n.type, e.context, e.weight, e.valid,
                   e.happened_at, e.learned_at
            FROM edges e JOIN nodes n ON e.target_id = n.id
            WHERE e.source_id = ? ORDER BY e.valid DESC, e.weight DESC
        """, (nid,))
        for rel, target, ttype, ctx, weight, valid, happened, learned in cursor.fetchall():
            node_data["outgoing"].append({
                "relation": rel,
                "target": target,
                "target_type": ttype,
                "context": ctx,
                "weight": weight,
                "valid": bool(valid),
                "happened_at": happened,
                "learned_at": learned
            })

        # Incoming edges
        cursor = db.execute("""
            SELECT e.relation, n.name, n.type, e.context, e.weight, e.valid,
                   e.happened_at, e.learned_at
            FROM edges e JOIN nodes n ON e.source_id = n.id
            WHERE e.target_id = ? ORDER BY e.valid DESC, e.weight DESC
        """, (nid,))
        for rel, source, stype, ctx, weight, valid, happened, learned in cursor.fetchall():
            node_data["incoming"].append({
                "relation": rel,
                "source": source,
                "source_type": stype,
                "context": ctx,
                "weight": weight,
                "valid": bool(valid),
                "happened_at": happened,
                "learned_at": learned
            })

        results.append(node_data)

    return results


def find_path(db, start_query, end_query, max_depth=4):
    """Find connection paths between two nodes using BFS."""
    # Find start and end nodes
    start_nodes = db.execute(
        "SELECT id, name FROM nodes WHERE name LIKE ?", (f"%{start_query}%",)
    ).fetchall()
    end_nodes = db.execute(
        "SELECT id, name FROM nodes WHERE name LIKE ?", (f"%{end_query}%",)
    ).fetchall()

    if not start_nodes:
        return {"error": f"No node matching '{start_query}'"}
    if not end_nodes:
        return {"error": f"No node matching '{end_query}'"}

    start_ids = {n[0] for n in start_nodes}
    end_ids = {n[0] for n in end_nodes}

    # BFS
    paths = []
    for start_id in start_ids:
        queue = [(start_id, [(start_id, None, None)])]
        visited = {start_id}

        while queue:
            current, path = queue.pop(0)
            if len(path) > max_depth:
                continue

            # Get all connected nodes (both directions)
            neighbors = []
            for row in db.execute(
                "SELECT target_id, relation, 'out' FROM edges WHERE source_id = ? AND valid = 1",
                (current,)
            ):
                neighbors.append(row)
            for row in db.execute(
                "SELECT source_id, relation, 'in' FROM edges WHERE target_id = ? AND valid = 1",
                (current,)
            ):
                neighbors.append(row)

            for neighbor_id, relation, direction in neighbors:
                if neighbor_id in visited:
                    continue
                new_path = path + [(neighbor_id, relation, direction)]
                if neighbor_id in end_ids:
                    # Found a path — resolve names
                    resolved = []
                    for nid, rel, dirn in new_path:
                        name = db.execute("SELECT name FROM nodes WHERE id = ?", (nid,)).fetchone()[0]
                        resolved.append({"node": name, "relation": rel, "direction": dirn})
                    paths.append(resolved)
                else:
                    visited.add(neighbor_id)
                    queue.append((neighbor_id, new_path))

    return {"start": start_query, "end": end_query, "paths": paths}


def nodes_by_type(db, node_type):
    """Get all nodes of a given type."""
    cursor = db.execute(
        "SELECT name, summary, mention_count, last_seen FROM nodes WHERE type = ? ORDER BY mention_count DESC",
        (node_type,)
    )
    return [{"name": n, "summary": s, "mentions": m, "last_seen": l} for n, s, m, l in cursor.fetchall()]


def recent_nodes(db, days=7):
    """Get nodes seen in the last N days."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    cursor = db.execute(
        "SELECT name, type, summary, mention_count, last_seen FROM nodes WHERE last_seen >= ? ORDER BY last_seen DESC",
        (cutoff,)
    )
    return [{"name": n, "type": t, "summary": s, "mentions": m, "last_seen": l}
            for n, t, s, m, l in cursor.fetchall()]


def edges_by_relation(db, relation):
    """Get all edges of a given relation type."""
    cursor = db.execute("""
        SELECT s.name, e.relation, t.name, e.context, e.weight, e.valid
        FROM edges e
        JOIN nodes s ON e.source_id = s.id
        JOIN nodes t ON e.target_id = t.id
        WHERE e.relation = ?
        ORDER BY e.weight DESC
    """, (relation,))
    return [{"source": s, "relation": r, "target": t, "context": c, "weight": w, "valid": bool(v)}
            for s, r, t, c, w, v in cursor.fetchall()]


def graph_stats(db):
    """Return graph statistics."""
    stats = {}
    stats["nodes"] = db.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
    stats["edges_valid"] = db.execute("SELECT COUNT(*) FROM edges WHERE valid = 1").fetchone()[0]
    stats["edges_invalid"] = db.execute("SELECT COUNT(*) FROM edges WHERE valid = 0").fetchone()[0]
    stats["episodes"] = db.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
    stats["node_types"] = dict(db.execute(
        "SELECT type, COUNT(*) FROM nodes GROUP BY type ORDER BY COUNT(*) DESC"
    ).fetchall())
    stats["relation_types"] = dict(db.execute(
        "SELECT relation, COUNT(*) FROM edges WHERE valid = 1 GROUP BY relation ORDER BY COUNT(*) DESC"
    ).fetchall())
    stats["most_connected"] = [
        {"name": n, "type": t, "connections": c} for n, t, c in db.execute("""
            SELECT n.name, n.type, COUNT(DISTINCT e.id) as conn
            FROM nodes n
            LEFT JOIN edges e ON n.id = e.source_id OR n.id = e.target_id
            WHERE e.valid = 1
            GROUP BY n.id
            ORDER BY conn DESC
            LIMIT 10
        """).fetchall()
    ]
    return stats


def dump_graph(db):
    """Dump the full graph as a readable format."""
    output = {"nodes": [], "edges": []}
    for nid, name, ntype, summary, mentions in db.execute(
        "SELECT id, name, type, summary, mention_count FROM nodes ORDER BY mention_count DESC"
    ).fetchall():
        output["nodes"].append({"id": nid, "name": name, "type": ntype, "summary": summary, "mentions": mentions})

    for source, rel, target, ctx, weight, valid in db.execute("""
        SELECT s.name, e.relation, t.name, e.context, e.weight, e.valid
        FROM edges e
        JOIN nodes s ON e.source_id = s.id
        JOIN nodes t ON e.target_id = t.id
        ORDER BY e.valid DESC, e.weight DESC
    """).fetchall():
        output["edges"].append({
            "source": source, "relation": rel, "target": target,
            "context": ctx, "weight": weight, "valid": bool(valid)
        })

    return output


def format_human(results, query_type="search"):
    """Format results for human/agent consumption."""
    if query_type == "search":
        if not results:
            return "No results found."
        lines = []
        for node in results:
            lines.append(f"\n{'='*50}")
            lines.append(f"  {node['name']} ({node['type']}) — {node['mentions']}x mentioned")
            if node['summary']:
                lines.append(f"  {node['summary']}")
            if node['outgoing']:
                lines.append(f"  →")
                for e in node['outgoing']:
                    valid = "" if e['valid'] else " ✗"
                    lines.append(f"    --{e['relation']}--> {e['target']} ({e['target_type']}) [w={e['weight']:.1f}]{valid}")
                    if e['context']:
                        lines.append(f"       {e['context']}")
            if node['incoming']:
                lines.append(f"  ←")
                for e in node['incoming']:
                    valid = "" if e['valid'] else " ✗"
                    lines.append(f"    <--{e['relation']}-- {e['source']} ({e['source_type']}) [w={e['weight']:.1f}]{valid}")
                    if e['context']:
                        lines.append(f"       {e['context']}")
        return "\n".join(lines)

    elif query_type == "path":
        if "error" in results:
            return results["error"]
        if not results["paths"]:
            return f"No path found between '{results['start']}' and '{results['end']}'"
        lines = [f"Paths from '{results['start']}' to '{results['end']}':"]
        for i, path in enumerate(results["paths"]):
            chain = []
            for step in path:
                if step["relation"]:
                    arrow = f" --{step['relation']}--> " if step["direction"] == "out" else f" <--{step['relation']}-- "
                    chain.append(arrow)
                chain.append(step["node"])
            lines.append(f"  {i+1}. {''.join(chain)}")
        return "\n".join(lines)

    elif query_type == "stats":
        lines = ["\n📊 Memory Graph"]
        lines.append(f"  Nodes: {results['nodes']}")
        lines.append(f"  Edges: {results['edges_valid']} valid, {results['edges_invalid']} invalidated")
        lines.append(f"  Episodes: {results['episodes']}")
        lines.append(f"  Node types: {', '.join(f'{t}({c})' for t,c in results['node_types'].items())}")
        lines.append(f"  Relations: {', '.join(f'{r}({c})' for r,c in results['relation_types'].items())}")
        lines.append(f"  Most connected:")
        for n in results['most_connected'][:5]:
            lines.append(f"    {n['name']} ({n['type']}): {n['connections']} connections")
        return "\n".join(lines)

    return json.dumps(results, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Query the memory graph")
    parser.add_argument("query", nargs="?", help="Search for a node")
    parser.add_argument("--path", nargs=2, metavar=("FROM", "TO"), help="Find path between two nodes")
    parser.add_argument("--type", help="List nodes of a type")
    parser.add_argument("--relation", help="List edges of a relation type")
    parser.add_argument("--recent", type=int, metavar="DAYS", help="Nodes seen in last N days")
    parser.add_argument("--stats", action="store_true", help="Graph statistics")
    parser.add_argument("--dump", action="store_true", help="Dump full graph")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--db", default=DB_PATH, help="Database path")
    args = parser.parse_args()

    DB_PATH = args.db
    db = get_db()

    if args.stats:
        result = graph_stats(db)
        print(format_human(result, "stats") if not args.json else json.dumps(result, indent=2))
    elif args.dump:
        result = dump_graph(db)
        print(json.dumps(result, indent=2))
    elif args.path:
        result = find_path(db, args.path[0], args.path[1])
        print(format_human(result, "path") if not args.json else json.dumps(result, indent=2))
    elif args.type:
        result = nodes_by_type(db, args.type)
        print(json.dumps(result, indent=2) if args.json else "\n".join(
            f"  {n['name']}: {n['summary'] or '—'} ({n['mentions']}x)" for n in result
        ))
    elif args.relation:
        result = edges_by_relation(db, args.relation)
        print(json.dumps(result, indent=2) if args.json else "\n".join(
            f"  {e['source']} --{e['relation']}--> {e['target']}{'' if e['valid'] else ' ✗'}" for e in result
        ))
    elif args.recent:
        result = recent_nodes(db, args.recent)
        print(json.dumps(result, indent=2) if args.json else "\n".join(
            f"  {n['name']} ({n['type']}): {n['summary'] or '—'}" for n in result
        ))
    elif args.query:
        result = search_node(db, args.query)
        print(format_human(result, "search") if not args.json else json.dumps(result, indent=2))
    else:
        parser.print_help()

    db.close()
