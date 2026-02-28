#!/usr/bin/env python3
"""Memory graph cleanup: dedup nodes, normalize types, merge near-duplicates.

Usage:
  python3 cleanup.py              # dry run — show what would change
  python3 cleanup.py --apply      # actually apply changes
"""

import json
import os
import sqlite3
import sys

DB_PATH = os.path.expanduser("~/.openclaw/memory-graph.db")

# Canonical type mappings — normalize messy extraction types
TYPE_NORMALIZATION = {
    "person": "person",
    "agent": "agent",
    "place": "place",
    "city": "place",
    "location": "place",
    "country": "place",
    "tool": "tool",
    "cli": "tool",
    "command": "tool",
    "project": "project",
    "repo": "project",
    "repository": "project",
    "concept": "concept",
    "idea": "concept",
    "lesson": "lesson",
    "learning": "lesson",
    "pattern": "pattern",
    "technique": "technique",
    "method": "technique",
    "approach": "technique",
    "workaround": "workaround",
    "hack": "workaround",
    "bug": "bug",
    "issue": "bug",
    "problem": "bug",
    "insight": "insight",
    "strategy": "strategy",
    "organization": "organization",
    "company": "organization",
    "org": "organization",
    "service": "service",
    "platform": "service",
    "infrastructure": "infrastructure",
    "server": "infrastructure",
    "device": "device",
    "hardware": "device",
    "software": "software",
    "app": "software",
    "application": "software",
    "config": "config",
    "configuration": "config",
    "setting": "config",
    "event": "event",
    "channel": "channel",
    "document": "document",
    "file": "document",
    "voice": "voice",
    "feature": "feature",
    "paper": "paper",
    "account": "account",
    "task": "task",
}


def normalize_name(name):
    """Canonical name for comparison."""
    return name.strip().lower().replace("-", " ").replace("_", " ")


def find_duplicates(db):
    """Find nodes with same normalized name."""
    nodes = db.execute("SELECT id, name, type, summary FROM nodes").fetchall()
    by_name = {}
    for nid, name, ntype, summary in nodes:
        key = normalize_name(name)
        by_name.setdefault(key, []).append((nid, name, ntype, summary))
    return {k: v for k, v in by_name.items() if len(v) > 1}


def find_type_fixes(db):
    """Find nodes whose type should be normalized."""
    nodes = db.execute("SELECT id, name, type FROM nodes").fetchall()
    fixes = []
    for nid, name, ntype in nodes:
        canonical = TYPE_NORMALIZATION.get(ntype.lower())
        if canonical and canonical != ntype:
            fixes.append((nid, name, ntype, canonical))
    return fixes


def merge_nodes(db, keep_id, kill_id):
    """Merge kill_id into keep_id, repointing all edges."""
    # Remove conflicting edges
    db.execute('''DELETE FROM edges WHERE source_id = ? AND EXISTS (
        SELECT 1 FROM edges e2 WHERE e2.source_id = ? 
        AND e2.target_id = edges.target_id AND e2.relation = edges.relation
    )''', (kill_id, keep_id))
    db.execute('''DELETE FROM edges WHERE target_id = ? AND EXISTS (
        SELECT 1 FROM edges e2 WHERE e2.target_id = ? 
        AND e2.source_id = edges.source_id AND e2.relation = edges.relation
    )''', (kill_id, keep_id))
    # Remove self-referential
    db.execute('DELETE FROM edges WHERE source_id = ? AND target_id = ?', (kill_id, keep_id))
    db.execute('DELETE FROM edges WHERE source_id = ? AND target_id = ?', (keep_id, kill_id))
    # Repoint
    db.execute('UPDATE edges SET source_id = ? WHERE source_id = ?', (keep_id, kill_id))
    db.execute('UPDATE edges SET target_id = ? WHERE target_id = ?', (keep_id, kill_id))
    # Delete
    db.execute('DELETE FROM nodes WHERE id = ?', (kill_id,))


def pick_keeper(group):
    """Pick the best node to keep from a duplicate group.
    Prefer: longer summary, more specific type, lower id (older)."""
    # Sort by summary length desc, then id asc
    return sorted(group, key=lambda x: (-len(x[3] or ""), x[0]))[0]


def main():
    apply = "--apply" in sys.argv
    db = sqlite3.connect(DB_PATH)
    
    changes = 0
    
    # 1. Type normalization
    type_fixes = find_type_fixes(db)
    if type_fixes:
        print(f"\n🔧 Type normalization ({len(type_fixes)} fixes):")
        for nid, name, old_type, new_type in type_fixes:
            print(f"  {name}: {old_type} → {new_type}")
            if apply:
                db.execute("UPDATE nodes SET type = ? WHERE id = ?", (new_type, nid))
            changes += 1
    
    # 2. Duplicate detection & merge
    dupes = find_duplicates(db)
    if dupes:
        print(f"\n🔀 Duplicate nodes ({len(dupes)} groups):")
        for key, group in dupes.items():
            keeper = pick_keeper(group)
            others = [n for n in group if n[0] != keeper[0]]
            print(f"  '{key}':")
            print(f"    KEEP: id={keeper[0]} type={keeper[2]} summary={keeper[3][:60] if keeper[3] else 'none'}")
            for o in others:
                print(f"    MERGE: id={o[0]} type={o[2]} summary={o[3][:60] if o[3] else 'none'}")
                if apply:
                    merge_nodes(db, keeper[0], o[0])
                changes += 1
    
    # 3. Orphan edges (edges pointing to deleted nodes)
    orphans = db.execute('''
        SELECT e.id FROM edges e 
        LEFT JOIN nodes n1 ON e.source_id = n1.id 
        LEFT JOIN nodes n2 ON e.target_id = n2.id 
        WHERE n1.id IS NULL OR n2.id IS NULL
    ''').fetchall()
    if orphans:
        print(f"\n🗑️  Orphan edges: {len(orphans)}")
        if apply:
            db.execute('''DELETE FROM edges WHERE id IN (
                SELECT e.id FROM edges e 
                LEFT JOIN nodes n1 ON e.source_id = n1.id 
                LEFT JOIN nodes n2 ON e.target_id = n2.id 
                WHERE n1.id IS NULL OR n2.id IS NULL
            )''')
        changes += len(orphans)
    
    if apply:
        db.commit()
        print(f"\n✅ Applied {changes} changes")
    else:
        if changes:
            print(f"\n📋 {changes} changes pending — run with --apply to execute")
        else:
            print("\n✨ Graph is clean — nothing to do")
    
    # Stats
    node_count = db.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
    edge_count = db.execute("SELECT COUNT(*) FROM edges WHERE valid = 1").fetchone()[0]
    print(f"\n📊 Current: {node_count} nodes, {edge_count} edges")
    
    db.close()


if __name__ == "__main__":
    main()
