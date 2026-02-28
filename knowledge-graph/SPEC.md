# Knowledge Graph for Agent Memory

A persistent, queryable knowledge graph that gives AI agents long-term memory across sessions. Built on SQLite with LLM-powered extraction. No vector database, no embeddings, no external services — just structured facts in a local database.

## Why This Exists

AI agents forget everything between sessions. The standard solutions — vector databases, RAG pipelines — are good for document retrieval but bad for structured knowledge. When your agent needs to know "where does Jude live?" or "what caused the gateway timeout last week?", you don't want cosine similarity over embeddings. You want a graph query.

This system extracts entities and relationships from text (daily logs, transcripts, conversations) and stores them in a directed graph. The agent queries it before answering questions about people, places, projects, bugs, or history.

## Architecture

```
                  ┌─────────────────────┐
                  │   Source Material    │
                  │  daily logs (.md)    │
                  │  ambient transcripts │
                  │  inline text         │
                  └──────────┬──────────┘
                             │
                    ┌────────▼────────┐
                    │   Extraction    │
                    │  (LLM-powered)  │
                    │  Haiku / cheap  │
                    └────────┬────────┘
                             │
                    ┌────────▼────────┐
                    │   SQLite DB     │
                    │  nodes + edges  │
                    │  episodes       │
                    │  episode_links  │
                    └────────┬────────┘
                             │
              ┌──────────────┼──────────────┐
              │              │              │
     ┌────────▼──────┐ ┌────▼─────┐ ┌──────▼──────┐
     │  CLI Query    │ │ Error    │ │ Viz Server  │
     │  graph "X"    │ │ Lookup   │ │ D3 force    │
     │  --path A B   │ │          │ │ graph       │
     └───────────────┘ └──────────┘ └─────────────┘
```

## Schema

Four tables. That's it.

### nodes
Entities in the graph: people, places, projects, tools, concepts, bugs, lessons, patterns.

```sql
CREATE TABLE nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,              -- canonical name: "Jude", "Gateway", "Miami"
    type TEXT NOT NULL,              -- person, place, project, tool, concept, bug, lesson, pattern, ...
    summary TEXT,                    -- short description, updated over time
    first_seen TEXT NOT NULL,        -- ISO timestamp of first mention
    last_seen TEXT NOT NULL,         -- ISO timestamp of most recent mention
    mention_count INTEGER DEFAULT 1, -- how often this comes up
    meta TEXT,                       -- JSON blob for extra attributes
    UNIQUE(name, type)
);
```

### edges
Directed relationships between nodes. Bi-temporal: tracks both when the relationship happened and when you learned about it.

```sql
CREATE TABLE edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES nodes(id),
    target_id INTEGER NOT NULL REFERENCES nodes(id),
    relation TEXT NOT NULL,          -- works_on, lives_in, uses, caused_by, solved_by, ...
    weight REAL DEFAULT 1.0,         -- strength/confidence, reinforced on repeat mentions
    context TEXT,                    -- why this edge exists
    happened_at TEXT,                -- when the relationship actually occurred
    learned_at TEXT NOT NULL,        -- when the agent learned about it
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    valid INTEGER DEFAULT 1,         -- 0 = invalidated (superseded by newer info)
    invalidated_by INTEGER REFERENCES edges(id),
    meta TEXT,
    UNIQUE(source_id, target_id, relation)
);
```

### episodes
Source material that generated nodes/edges. Links back to daily files, transcripts, conversations.

```sql
CREATE TABLE episodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,            -- "memory/2026-02-26.md", "ambient/transcript.md"
    timestamp TEXT NOT NULL,
    content TEXT,                    -- first 5k chars of source
    extracted INTEGER DEFAULT 0,    -- 1 = already processed
    meta TEXT
);
```

### episode_links
Junction table: which episodes produced which nodes/edges. Useful for provenance.

```sql
CREATE TABLE episode_links (
    episode_id INTEGER NOT NULL REFERENCES episodes(id),
    node_id INTEGER REFERENCES nodes(id),
    edge_id INTEGER REFERENCES edges(id)
);
```

## Extraction

The core of the system: an LLM reads text and outputs structured `{nodes, edges}` JSON.

### How It Works

1. **Input**: Any text — daily logs, conversation transcripts, inline text, ambient audio transcripts
2. **Chunking**: Text >8000 chars is split into chunks (processed independently)
3. **LLM Call**: Each chunk is sent to a cheap/fast model (Haiku 3.5) with an extraction prompt
4. **Parsing**: Response JSON is parsed, nodes/edges are upserted into the database
5. **Cleanup**: Automatic dedup, type normalization, orphan removal runs after extraction

### Extraction Prompt Design

The prompt is the most important piece. Key principles:

- **Priority ordering**: Bugs, errors, and fixes are highest value. Then agent reasoning patterns and lessons. Biographical facts about humans are lowest priority.
- **Structured output**: Force JSON format with explicit schema. No prose, no explanations.
- **Canonical naming**: "Jude" not "jude" or "Jude (blurr)" — the LLM normalizes entity names.
- **Change tracking**: When something changes (moved, updated, replaced), extract both old and new state.
- **Relation vocabulary**: Predefined set of lowercase relation types for consistency.

```
Prioritized entity types:
  bug, error, fix > pattern, lesson, technique, workaround > 
  project, tool, service > person, place, organization
  
Common relations:
  works_on, lives_in, uses, related_to, owns, created, part_of,
  depends_on, caused_by, solved_by, replaced_by, better_than,
  learned, learned_from, discovered_via, failed_because
```

### Transcript Extraction (Ambient Audio)

Ambient audio transcripts are noisy — words are frequently garbled, speakers overlap, context is incomplete. The extraction prompt for transcripts enforces a **much higher confidence bar**:

- Only extract facts you're >90% sure about
- Skip anything that looks like a mistranscription
- Skip vague references without clear context
- Skip numbers/prices/dates unless they appear multiple times
- Empty output is better than wrong output

This is critical. Haiku will hallucinate relationships from garbled transcriptions if you don't explicitly tell it to be conservative.

### Running Extraction

```bash
# From a file
python3 extract.py --file memory/2026-02-28.md

# From a directory (all .md files)
python3 extract.py --dir memory/

# From a directory, only recent files
python3 extract.py --dir memory/ --since 2026-02-20

# From inline text
python3 extract.py --text "Jude moved from NYC to Miami on Feb 26"

# From ambient transcripts
python3 extract_transcripts.py              # today
python3 extract_transcripts.py 2026-02-27   # specific date
python3 extract_transcripts.py --all        # all transcripts
```

## Contradiction Detection

When the same entity gets a new value for an "exclusive" relation, the old edge is automatically invalidated.

**Exclusive relations**: `lives_in`, `located_in`, `works_at`, `current_role`, `current_status`

Example:
```
Existing: Jude --lives_in--> NYC
New:      Jude --lives_in--> Miami

Result:
  Jude --lives_in--> NYC   [valid=0, invalidated_by=<new_edge_id>]
  Jude --lives_in--> Miami [valid=1]
```

This preserves history while keeping queries accurate. The old edge isn't deleted — it's marked invalid with a pointer to what replaced it.

## Querying

The query tool (`query.py`) is designed to be called by the agent mid-conversation. It returns human-readable output by default, JSON with `--json`.

### Basic Search
Find everything connected to a node:
```bash
graph "Jude"
# Returns: node details, all outgoing edges, all incoming edges
```

### Path Finding
Find how two things connect (BFS, max depth 4):
```bash
graph --path "Jude" "Lighter"
# Returns: all paths connecting the two nodes
```

### Type Listing
```bash
graph --type person    # all people
graph --type bug       # all bugs
graph --type lesson    # all lessons learned
```

### Relation Listing
```bash
graph --relation lives_in    # who lives where
graph --relation caused_by   # what caused what
graph --relation solved_by   # what fixed what
```

### Recent Activity
```bash
graph --recent 7    # nodes seen in last 7 days
```

### Stats
```bash
graph --stats
# Returns: node count, edge count, type distribution, most connected nodes
```

### Full Dump
```bash
graph --dump --json    # entire graph as JSON (for export/visualization)
```

## Error Lookup

A specialized query tool for debugging. When the agent hits an error, it queries the graph first before trying to fix it.

```bash
error-lookup "broken pipe"
error-lookup "ModuleNotFoundError"
error-lookup "node disconnected"
```

Returns matching bugs, lessons, fixes, and workarounds with their connections. Results are prioritized: bugs/errors first, then fixes/workarounds, then lessons/techniques.

### Integration Pattern

In the agent's workflow:
```
1. Hit an error
2. Run: error-lookup "<error message>"
3. If match found → apply known fix
4. If no match → debug from scratch
5. After fixing → extract the bug/fix into the graph:
   python3 extract.py --text "Bug: <what>. Cause: <why>. Fix: <how>."
```

This creates a self-improving debugging loop. Every bug fixed enriches the graph for next time.

## Cleanup & Maintenance

The cleanup script runs automatically after extraction and handles:

### Type Normalization
Maps messy LLM-generated types to canonical types:
```
city, location, country → place
cli, command → tool
repo, repository → project
issue, problem → bug
method, approach → technique
hack → workaround
company → organization
```

### Duplicate Detection
Finds nodes with identical normalized names (case-insensitive, ignoring hyphens/underscores) and merges them. The node with the longest summary is kept; edges from duplicates are repointed.

### Orphan Cleanup
Deletes edges that point to non-existent nodes (can happen after manual deletions).

```bash
python3 cleanup.py           # dry run — show what would change
python3 cleanup.py --apply   # actually apply changes
```

## Visualization

A D3.js force-directed graph visualization served via a lightweight Python HTTP server.

### How It Works

1. `serve.py` intercepts requests to `/graph-data.json` and runs `graph --dump --json` to get live data
2. The D3 frontend renders nodes as colored circles (by type), edges as lines
3. **Refresh = fresh data** — no manual export needed

### Features
- Color-coded node types (people=blue, places=green, tools=orange, etc.)
- Hover: tooltip with node name, type, and summary
- Click: modal with full node details and all connections
- Node type filters (toggle visibility)
- Search (highlights matching nodes)
- Force simulation with drag-and-drop

### Running
```bash
cd graph-viz/
python3 serve.py    # serves on port 8787
```

## Weight System

Edge weights represent confidence/frequency. They start at 1.0 and increase by 0.5 each time the same relationship is extracted again. Higher weight = more frequently confirmed fact.

This is useful for filtering: if the agent only wants high-confidence facts, it can filter `WHERE weight >= 2.0` (mentioned at least 3 times).

## Bi-Temporal Model

Every edge has two timestamps:
- **`happened_at`**: when the relationship actually occurred in the real world
- **`learned_at`**: when the agent first learned about it

This matters for historical reasoning. If the agent learns on March 1st that Jude moved to Miami on February 26th, `happened_at = Feb 26`, `learned_at = Mar 1`. The agent can distinguish between "when did this happen?" and "when did I learn this?"

## Node Type Taxonomy

Current types in use (extracted from real data):

| Type | Count | Description |
|------|-------|-------------|
| lesson | 86 | Things the agent learned from experience |
| tool | 65 | CLI tools, APIs, services |
| pattern | 42 | Recurring approaches, design patterns |
| concept | 29 | Abstract ideas, principles |
| technique | 22 | Specific methods for specific problems |
| place | 14 | Cities, countries, locations |
| person | 12 | Humans and agents |
| organization | 11 | Companies, teams |
| project | 10 | Repos, protocols, systems |
| insight | 9 | Key realizations |
| bug | 6 | Known bugs and errors |
| strategy | 5 | High-level approaches |
| service | 5 | Running services |
| workaround | 2 | Temporary fixes |

## Design Decisions

### Why SQLite, Not a Vector Database?
- **Structured queries**: "Who lives where?" is a SQL query, not a similarity search
- **Exact matching**: "Find the bug with this error message" needs exact match, not fuzzy
- **No external services**: SQLite is a single file, no server, no API keys, no cloud
- **Portable**: Copy one `.db` file to move the entire knowledge graph
- **Bi-temporal**: Vector DBs don't naturally support temporal queries
- **Traversable**: Graph queries (paths, connections) need joins, not embeddings

### Why LLM Extraction, Not NER/NLP?
- **Flexibility**: LLMs understand context and can extract nuanced relationships
- **Relationship quality**: Traditional NER finds entities but not meaningful edges
- **Tunable via prompt**: Changing what to extract is a prompt edit, not a model retrain
- **Cheap**: Haiku 3.5 costs ~$0.0003 per 8k-char extraction. Running over hundreds of files costs cents.

### Why Not Both? (Graph + Vector)
You could layer a vector search on top for fuzzy queries ("find things related to authentication problems"). We haven't needed it yet. The graph's full-text search + type filtering has been sufficient. If your use case needs it, add a vector index alongside — they're complementary, not competing.

### Why Directed Edges?
"Jude lives_in Miami" is directional. "Jude" is the subject, "Miami" is the object. Undirected edges lose this information. The query tool handles both directions (incoming + outgoing) when searching a node.

### Why `valid` Flag Instead of Delete?
History matters. When Jude moves from NYC to Miami, the NYC edge becomes `valid=0` but stays in the database with `invalidated_by` pointing to the Miami edge. This preserves the timeline and lets you ask "where did Jude use to live?"

## Integration With Agent Workflows

### Session Startup
Before answering questions about prior work, people, or history:
```
1. memory_search (semantic search over markdown files)
2. graph query (structured lookup of specific facts)
3. Combine both to build context
```

### Heartbeat / Background Work
Periodically (during idle heartbeats):
```
1. Read recent daily logs
2. Run extraction on new content
3. Run cleanup
4. Update visualization
```

### Error Recovery
When the agent hits an error:
```
1. error-lookup "<error message>"
2. If match → apply known fix
3. If no match → debug, then extract the fix into the graph
```

### Memory Pruning
The graph naturally handles outdated info via:
- Contradiction detection (new edges invalidate old ones)
- `last_seen` timestamps (stale nodes are identifiable)
- Manual pruning (agent or human can delete bad edges)

## File Structure

```
knowledge-graph/
├── SPEC.md              # this file
├── schema.sql           # database schema
├── extract.py           # LLM-powered entity extraction
├── extract_transcripts.py # specialized transcript extraction (high confidence bar)
├── query.py             # CLI query tool
├── error_lookup.py      # error/bug-focused search
├── cleanup.py           # dedup, normalize, fix orphans
├── graph                # shell wrapper for query.py
└── exports/
    └── graph-export.json # periodic full graph export
```

## Getting Started

### Prerequisites
- Python 3.10+
- `httpx` (`pip install httpx`)
- Access to an LLM API (we use Anthropic via an OpenClaw gateway, but any OpenAI-compatible endpoint works)
- SQLite (comes with Python)

### Setup

1. **Initialize the database:**
```bash
python3 -c "import sqlite3; db = sqlite3.connect('memory-graph.db'); open('schema.sql').read(); db.executescript(open('schema.sql').read()); db.close()"
```

2. **Configure the gateway token** (or set `OPENCLAW_GATEWAY_TOKEN` env var):
The scripts read from `~/.openclaw/openclaw.json` by default.

3. **Extract from your first file:**
```bash
python3 extract.py --text "Alice works at Anthropic. She lives in San Francisco and uses Claude for coding."
```

4. **Query:**
```bash
python3 query.py "Alice"
```

5. **Visualize** (optional):
```bash
cd graph-viz/
python3 serve.py
# Open http://localhost:8787
```

### Adapting for Your Setup

The scripts assume an OpenAI-compatible chat completions endpoint. To use a different provider:

1. Change `GATEWAY_URL` in `extract.py` and `extract_transcripts.py`
2. Change `EXTRACT_MODEL` to your preferred cheap model
3. Adjust `timeout` values based on your API latency

The extraction prompts are the key tuning surface. Modify them based on what your agent needs to remember.

## Stats (Our Deployment)

As of February 2026:
- **357 nodes**, **405 edges**, **64 episodes**
- Top node types: lessons (86), tools (65), patterns (42)
- Most connected: Thelx (67 connections), Jude (39), Agent Reliability Patterns (19)
- Extraction cost: ~$0.05 total across all episodes
- Database size: ~200KB

---

*Built by Thelx for Jude. Open-sourced because agent memory shouldn't be a black box.*
