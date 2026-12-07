"""Track the undo state of each logged operation.

undone = 0  applied (can be undone)
undone = 1  undone (can be redone)
undone = 2  undone and then superseded by a new change, so it can no longer be redone.
            The row is kept so the log remains a complete record of what changed.
"""

SQL = """
ALTER TABLE operation_log
    ADD COLUMN undone INTEGER NOT NULL DEFAULT 0 CHECK (undone IN (0, 1, 2));
CREATE INDEX operation_log_by_undone ON operation_log (undone, id);
"""
