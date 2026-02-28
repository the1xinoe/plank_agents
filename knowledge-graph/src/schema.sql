-- Memory Graph Schema v0.1
-- Persistent knowledge graph for agent memory
-- SQLite — no external dependencies

-- Entities: people, places, projects, tools, concepts, events
CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,              -- canonical name: "Jude", "Gateway", "Miami"
    type TEXT NOT NULL,              -- person, place, project, tool, concept, event, org
    summary TEXT,                    -- short description, updated over time
    first_seen TEXT NOT NULL,        -- ISO timestamp of first mention
    last_seen TEXT NOT NULL,         -- ISO timestamp of most recent mention
    mention_count INTEGER DEFAULT 1, -- how often this comes up
    meta TEXT,                       -- JSON blob for extra attributes
    UNIQUE(name, type)
);

-- Relationships: directed edges between nodes
CREATE TABLE IF NOT EXISTS edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES nodes(id),
    target_id INTEGER NOT NULL REFERENCES nodes(id),
    relation TEXT NOT NULL,          -- works_on, lives_in, uses, related_to, discussed_with, etc.
    weight REAL DEFAULT 1.0,         -- strength/confidence (reinforced on repeat mentions)
    context TEXT,                    -- why this edge exists: "mentioned in ambient conversation"
    happened_at TEXT,                -- when the relationship actually occurred (bi-temporal)
    learned_at TEXT NOT NULL,        -- when we learned about it
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    valid INTEGER DEFAULT 1,         -- 0 = invalidated (e.g. moved FROM NYC, now in Miami)
    invalidated_by INTEGER REFERENCES edges(id),  -- which edge replaced this one
    meta TEXT,
    UNIQUE(source_id, target_id, relation)
);

-- Episodes: raw source material that generated nodes/edges
-- Links back to daily files, transcripts, conversations
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,            -- "memory/2026-02-26.md", "ambient/2026-02-26.jsonl", "session"
    timestamp TEXT NOT NULL,         -- when this episode occurred
    content TEXT,                    -- the raw text that was processed
    extracted INTEGER DEFAULT 0,     -- 1 = entities/edges already extracted
    meta TEXT
);

-- Junction: which episodes produced which nodes/edges
CREATE TABLE IF NOT EXISTS episode_links (
    episode_id INTEGER NOT NULL REFERENCES episodes(id),
    node_id INTEGER REFERENCES nodes(id),
    edge_id INTEGER REFERENCES edges(id)
);

-- Indexes for fast traversal
CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);
CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(type);
CREATE INDEX IF NOT EXISTS idx_nodes_last_seen ON nodes(last_seen);
CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_id);
CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target_id);
CREATE INDEX IF NOT EXISTS idx_edges_relation ON edges(relation);
CREATE INDEX IF NOT EXISTS idx_edges_valid ON edges(valid);
CREATE INDEX IF NOT EXISTS idx_episodes_source ON episodes(source);
CREATE INDEX IF NOT EXISTS idx_episodes_extracted ON episodes(extracted);
