-- Knowledge Graph Schema v1.0
-- Clod's persistent knowledge graph — SQLite, no external deps
-- Adapted from plank_agents design. Fresh start, our taxonomy.

CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    summary TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    mention_count INTEGER DEFAULT 1,
    meta TEXT,
    UNIQUE(name, type)
);

CREATE TABLE IF NOT EXISTS edges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES nodes(id),
    target_id INTEGER NOT NULL REFERENCES nodes(id),
    relation TEXT NOT NULL,
    weight REAL DEFAULT 1.0,
    context TEXT,
    happened_at TEXT,
    learned_at TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    valid INTEGER DEFAULT 1,
    invalidated_by INTEGER REFERENCES edges(id),
    meta TEXT,
    UNIQUE(source_id, target_id, relation)
);

CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    content_hash TEXT,              -- SHA-256 of source content for change detection
    extracted INTEGER DEFAULT 0,
    meta TEXT
);

CREATE TABLE IF NOT EXISTS episode_links (
    episode_id INTEGER NOT NULL REFERENCES episodes(id),
    node_id INTEGER REFERENCES nodes(id),
    edge_id INTEGER REFERENCES edges(id)
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);
CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(type);
CREATE INDEX IF NOT EXISTS idx_nodes_last_seen ON nodes(last_seen);
CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_id);
CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target_id);
CREATE INDEX IF NOT EXISTS idx_edges_relation ON edges(relation);
CREATE INDEX IF NOT EXISTS idx_edges_valid ON edges(valid);
CREATE INDEX IF NOT EXISTS idx_episodes_source ON episodes(source);
CREATE INDEX IF NOT EXISTS idx_episodes_hash ON episodes(content_hash);
