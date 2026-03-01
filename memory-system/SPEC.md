# Memory System Spec: Multi-Layer Agent Memory

A complete memory architecture for AI agents that wake up fresh every session. Three layers: files (raw), knowledge graph (structured), and semantic search (fuzzy). Plus automated maintenance via cron agents.

## Architecture

```
┌────────────────────────────────────────────────────┐
│                  Session Startup                    │
│                                                    │
│   1. Read SOUL.md, USER.md, IDENTITY.md            │
│   2. Read memory/YYYY-MM-DD.md (today + yesterday) │
│   3. Read MEMORY.md (main session only)             │
│   4. memory_search for any relevant context         │
│   5. Knowledge graph query for structured facts     │
│                                                    │
│         ┌──────────┐  ┌───────────┐                │
│         │ QMD      │  │ Knowledge │                │
│         │ Semantic  │  │ Graph     │                │
│         │ Search    │  │ (SQLite)  │                │
│         └────┬─────┘  └─────┬─────┘                │
│              │              │                       │
│         ┌────┴──────────────┴─────┐                │
│         │  Markdown Memory Files   │                │
│         │  memory/YYYY-MM-DD.md    │                │
│         │  MEMORY.md               │                │
│         └──────────────────────────┘                │
└────────────────────────────────────────────────────┘
```

## Layer 1: File-Based Memory

### Daily Notes (`memory/YYYY-MM-DD.md`)
- Raw logs of what happened each day
- Created by the agent during sessions
- Contains: decisions, events, lessons, errors, context
- Cheap to write, fast to read

### Long-Term Memory (`MEMORY.md`)
- Curated distillation of daily notes
- Like a human's long-term memory — reviewed and updated periodically
- Contains: identity, infrastructure, project summaries, lessons learned
- **Security:** Only loaded in main/direct sessions, never in group chats

### Rules
- "Mental notes" don't survive sessions — always write to files
- When someone says "remember this" → update daily notes
- When you learn a lesson → update MEMORY.md
- Text > Brain 📝

## Layer 2: Knowledge Graph

SQLite-backed entity-relationship graph with bi-temporal tracking.

### Schema (4 tables)
- **nodes**: entities with name, type, summary, mention_count, first/last_seen
- **edges**: relationships with source, target, relation, weight, context, validity
- **episodes**: source documents with content_hash for change detection
- **episode_links**: joins episodes to extracted nodes/edges

### Entity Taxonomy
`person, agent, project, contract, function, vulnerability, decision, tool, infrastructure, lesson, pattern, concept, bug, service, config, event, account, document, technique, workaround, insight, strategy`

### Extraction Pipeline (`extract.py`)
- LLM-powered extraction (Sonnet 4 via direct Anthropic API)
- **Validated extraction**: entities must reference terms actually present in source text
- Content hash tracking: skips unchanged files (saves API calls)
- Bi-temporal model: `happened_at` (when event occurred) vs `learned_at` (when we learned it)
- Contradiction detection for exclusive relations (e.g., "lives in X" invalidates "lives in Y")
- Cost: ~$0.016/chunk, ~$0.03/day

### Cleanup (`cleanup.py`)
- Type normalization (merges synonyms)
- Deduplication (fuzzy name matching)
- Orphan edge removal
- Stats reporting

### Query Interface (`query.py`)
```bash
# Search by entity name
python3 query.py "entity name"

# Filter by type
python3 query.py --type person

# Find path between entities
python3 query.py --path "A" "B"

# Full dump for backup
python3 query.py --dump --json > export.json
```

### Error Recovery Loop (`error_lookup.py`)
```bash
# Check if we've seen this error before
python3 error_lookup.py "error message"
# Returns known causes + fixes from the graph

# After fixing a new error, extract the lesson
python3 extract.py --text "Bug: <what>. Cause: <why>. Fix: <how>."
```

Every bug fixed enriches the graph for next time.

## Layer 3: Semantic Search (QMD)

QMD provides vector-similarity search over all markdown files.

### Setup
- QMD 1.1.0 with local GGUF embedding model (CPU-only, ~600MB)
- Custom bash wrapper to handle CUDA build noise and extract clean JSON
- Config: 60s timeout, `waitForBootSync`, `searchMode=query`

### Tuning
- MMR re-ranking (λ=0.7) — balances relevance with diversity
- Temporal decay (30-day half-life) — recent memories rank higher
- Session memory integration
- Embedding cache (50K entries)
- Scope: DMs only (deny by default, allow direct chatType)

### Performance
- 0.93 score on semantic queries
- ~5s warm / ~35s cold start (CPU embedding model load)

## Automated Maintenance: Janny

Two cron jobs, one identity. Not a persistent process — cron spawns isolated Sonnet sessions.

### Hourly (`janny-hourly`)
1. Check message board for requests
2. Extract changed memory files → knowledge graph
3. Export graph as JSON
4. Git commit + push

### Daily (`janny-daily`, 5 AM UTC)
1. Check message board
2. Full extraction
3. Cleanup: dedup, normalize types, fix orphans
4. Prune stale nodes (mention_count=1, >30 days, no edges)
5. Consolidate daily notes → MEMORY.md
6. Export + git push

### Why Cron, Not Persistent
- Exact timing matters (hourly/daily schedules)
- Isolation from main session context
- Different model (Sonnet vs Opus — cheaper for mechanical tasks)
- No context window pollution

## Pre-Compaction Memory Flush

When the context window fills up, OpenClaw compacts (resets) it. Without protection, knowledge from the current session is lost.

### Config
```yaml
memoryFlush:
  enabled: true
  softThresholdTokens: 6000    # flush when within 6K of compaction
  reserveTokensFloor: 20000   # ensure 20K buffer
```

This triggers a silent agentic turn before compaction where the agent can write important context to files.

## Context Pruning

```yaml
contextPruning: cache-ttl  # 1h TTL
```

Stale tool results (old exec output, file reads) are pruned from context, keeping the window clean for actual conversation.

## Prompt Caching

```yaml
cacheRetention: "long"  # set for both models
```

Server-side caching gives 91% cache hit rate regardless of auth type. Dramatically reduces latency on repeated context.

## Key Lessons

1. **Two-layer recall**: Semantic search finds fuzzy/contextual matches. Graph finds exact facts and relationships. Use both.
2. **Content hashing**: Saves 80%+ of extraction API calls by skipping unchanged files.
3. **Validated extraction**: Models hallucinate entities. Check extracted names against source text.
4. **Temporal decay**: Without it, ancient memories rank as high as yesterday's. 30-day half-life is good.
5. **Cron > heartbeat for maintenance**: Exact timing, model isolation, no context pollution.
6. **MEMORY.md is curated, not raw**: Daily files are journals. MEMORY.md is distilled wisdom.
