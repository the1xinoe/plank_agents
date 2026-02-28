#!/usr/bin/env python3
"""Look up errors/bugs in the knowledge graph.

Usage:
  python3 error_lookup.py "broken pipe"
  python3 error_lookup.py "ModuleNotFoundError"
  python3 error_lookup.py "node disconnected"
  
Returns matching bugs, lessons, fixes, and workarounds with their connections.
"""

import os
import sqlite3
import sys

DB_PATH = os.path.expanduser("~/.openclaw/memory-graph.db")


def search(query):
    """Search graph for nodes matching the query, prioritizing bugs/errors/fixes."""
    db = sqlite3.connect(DB_PATH)
    q = f"%{query.lower()}%"
    
    # Search nodes — name and summary
    nodes = db.execute("""
        SELECT id, name, type, summary FROM nodes 
        WHERE LOWER(name) LIKE ? OR LOWER(summary) LIKE ?
        ORDER BY 
            CASE type 
                WHEN 'bug' THEN 0 
                WHEN 'error' THEN 0
                WHEN 'fix' THEN 1
                WHEN 'workaround' THEN 1
                WHEN 'lesson' THEN 2 
                WHEN 'technique' THEN 3
                WHEN 'pattern' THEN 4
                ELSE 5 
            END,
            CASE WHEN LOWER(name) LIKE ? THEN 0 ELSE 1 END
    """, (q, q, q)).fetchall()
    
    if not nodes:
        # Try word-by-word search
        words = query.lower().split()
        for word in words:
            if len(word) < 3:
                continue
            w = f"%{word}%"
            nodes = db.execute("""
                SELECT id, name, type, summary FROM nodes 
                WHERE LOWER(name) LIKE ? OR LOWER(summary) LIKE ?
                ORDER BY type = 'bug' DESC, type = 'error' DESC, type = 'fix' DESC
                LIMIT 10
            """, (w, w)).fetchall()
            if nodes:
                break
    
    if not nodes:
        print("No matches found.")
        db.close()
        return
    
    print(f"Found {len(nodes)} matching nodes:\n")
    
    for nid, name, ntype, summary in nodes[:15]:
        print(f"  [{ntype}] {name}")
        if summary:
            print(f"    {summary}")
        
        # Get connected edges
        outgoing = db.execute("""
            SELECT e.relation, n.name, n.type, e.context
            FROM edges e JOIN nodes n ON e.target_id = n.id
            WHERE e.source_id = ? AND e.valid = 1
            ORDER BY e.relation
        """, (nid,)).fetchall()
        
        incoming = db.execute("""
            SELECT e.relation, n.name, n.type, e.context
            FROM edges e JOIN nodes n ON e.source_id = n.id
            WHERE e.target_id = ? AND e.valid = 1
            ORDER BY e.relation
        """, (nid,)).fetchall()
        
        for rel, target, ttype, ctx in outgoing:
            print(f"    → {rel} → {target} ({ttype})")
            if ctx:
                print(f"      {ctx}")
        for rel, source, stype, ctx in incoming:
            print(f"    ← {rel} ← {source} ({stype})")
            if ctx:
                print(f"      {ctx}")
        print()
    
    db.close()


def main():
    if len(sys.argv) < 2:
        print("Usage: error_lookup.py <query>")
        sys.exit(1)
    
    query = " ".join(sys.argv[1:])
    search(query)


if __name__ == "__main__":
    main()
