"""AI support: spend tracking in the audit log, and a link from a suggestion to its audit row.

cost_usd   what the call cost (a worst-case reservation while the call is in flight, then the
           real figure), so the monthly cap is enforced even with overlapping calls.
node_id    the item the call was about. No foreign key on purpose: the audit record outlives
           the item.
note       short machine-written reason for skipped or discarded results.
ai_audit_id on nodes ties a suggestion chip to the audit row that recorded the user's decision.
"""

SQL = """
ALTER TABLE ai_audit_log ADD COLUMN cost_usd REAL NOT NULL DEFAULT 0 CHECK (cost_usd >= 0);
ALTER TABLE ai_audit_log ADD COLUMN node_id TEXT;
ALTER TABLE ai_audit_log ADD COLUMN note TEXT;
CREATE INDEX ai_audit_log_by_ts ON ai_audit_log (ts);
ALTER TABLE nodes ADD COLUMN ai_audit_id INTEGER;
"""
