"""Initial schema: lists, nodes, settings, secrets, operation log, AI audit log."""

SQL = """
CREATE TABLE lists (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    color       TEXT,
    icon        TEXT,
    order_key   TEXT NOT NULL,
    archived    INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    -- 'inherit' follows global AI settings; 'never' means no text from this tab is ever sent.
    ai_policy   TEXT NOT NULL DEFAULT 'inherit' CHECK (ai_policy IN ('inherit', 'never')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE nodes (
    id                   TEXT PRIMARY KEY,
    list_id              TEXT NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    parent_id            TEXT REFERENCES nodes(id) ON DELETE CASCADE,
    order_key            TEXT NOT NULL,
    kind                 TEXT NOT NULL CHECK (kind IN ('check', 'bullet')),
    text                 TEXT NOT NULL,
    done                 INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    collapsed            INTEGER NOT NULL DEFAULT 0 CHECK (collapsed IN (0, 1)),
    -- Values the user set. These always win over AI values.
    user_priority        INTEGER CHECK (user_priority BETWEEN 1 AND 4),
    user_effort_min      INTEGER CHECK (user_effort_min >= 0),
    user_due             TEXT,
    -- Values the AI suggested. Kept separate so they can be shown as suggestions.
    ai_priority          INTEGER CHECK (ai_priority BETWEEN 1 AND 4),
    ai_effort_min        INTEGER CHECK (ai_effort_min >= 0),
    ai_confidence        REAL CHECK (ai_confidence BETWEEN 0 AND 1),
    ai_rationale         TEXT,
    ai_status            TEXT CHECK (ai_status IN ('suggested', 'accepted', 'dismissed')),
    -- Where the node came from, for later Google/Slack integrations.
    source_type          TEXT CHECK (source_type IN ('manual', 'slack', 'gmail', 'gcal')),
    source_external_id   TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);
CREATE INDEX nodes_by_parent ON nodes (list_id, parent_id, order_key);
CREATE UNIQUE INDEX nodes_by_source ON nodes (source_type, source_external_id)
    WHERE source_external_id IS NOT NULL;

CREATE TABLE settings (
    key         TEXT PRIMARY KEY,
    value_json  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE secrets (
    name        TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE operation_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    actor       TEXT NOT NULL CHECK (actor IN ('user', 'ai', 'integration', 'system')),
    op_type     TEXT NOT NULL,
    payload     TEXT NOT NULL,
    inverse     TEXT
);

CREATE TABLE ai_audit_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    provider      TEXT NOT NULL,
    model         TEXT NOT NULL,
    feature       TEXT NOT NULL,
    request_text  TEXT NOT NULL,
    response_text TEXT,
    tokens_in     INTEGER,
    tokens_out    INTEGER,
    decision      TEXT CHECK (decision IN ('accepted', 'edited', 'dismissed', 'pending', 'error'))
);
"""
