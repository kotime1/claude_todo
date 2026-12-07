"""Tabs (lists) and the nested items inside them, with undo and redo.

Every change goes through ``_change``, which:
  1. runs in one database transaction (all or nothing),
  2. records a before and after snapshot of every row it touched in ``operation_log``,
  3. supersedes any redo history.

Because the log stores whole-row snapshots, undo and redo are the same mechanism for any
actor ("user" now, "ai" and "integration" later) and need no per-operation inverse code.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from ..storage.db import Connection
from .models import MAX_DEPTH, MAX_NAME, MAX_TEXT, ListPatch, NodePatch, clean_text
from .ordering import key_between

Actor = Literal["user", "ai", "integration", "system"]
Kind = Literal["check", "bullet"]
Row = dict[str, Any]

_TABLES = ("lists", "nodes")
# Edits to the same item's text by the same actor within this window become one undo step.
COALESCE_WINDOW = timedelta(seconds=5)


class OutlineError(ValueError):
    """A request that cannot be carried out. The message is safe to show to the user."""


class NotFoundError(OutlineError):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat()


class _Recorder:
    """Remembers each touched row as it was before the change. Call ``touch_*`` BEFORE
    modifying a row (also before inserting one, so that "did not exist" is recorded)."""

    def __init__(self, outline: Outline):
        self._o = outline
        self.before: dict[str, dict[str, Row | None]] = {t: {} for t in _TABLES}

    def touch(self, table: str, row_id: str) -> None:
        if row_id not in self.before[table]:
            self.before[table][row_id] = self._o._row(table, row_id)

    def node(self, row_id: str) -> None:
        self.touch("nodes", row_id)

    def list(self, row_id: str) -> None:
        self.touch("lists", row_id)


class Outline:
    def __init__(self, conn: Connection, actor: Actor = "user"):
        self.conn = conn
        self.actor: Actor = actor
        self._columns = {
            t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")} for t in _TABLES
        }

    def as_actor(self, actor: Actor) -> Outline:
        return Outline(self.conn, actor)

    # ------------------------------------------------------------------ plumbing

    def _row(self, table: str, row_id: str) -> Row | None:
        cur = self.conn.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,))  # noqa: S608
        found = cur.fetchone()
        if found is None:
            return None
        return dict(zip((d[0] for d in cur.description), found, strict=True))

    def _rows(self, sql: str, params: tuple = ()) -> list[Row]:
        cur = self.conn.execute(sql, params)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r, strict=True)) for r in cur.fetchall()]

    @contextmanager
    def _transaction(self, *, defer_fk: bool = False) -> Iterator[None]:
        if self.conn.in_transaction:
            raise RuntimeError("Nested transactions are not supported.")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if defer_fk:
                # Undo/redo rewrite rows in log order, which may insert a child first.
                self.conn.execute("PRAGMA defer_foreign_keys = ON")
            yield
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise

    def _change(
        self,
        op_type: str,
        body: Callable[[_Recorder], Any],
        *,
        coalesce: str | None = None,
    ) -> Any:
        with self._transaction():
            rec = _Recorder(self)
            result = body(rec)
            payload = self._build_payload(rec)
            if payload is not None:
                self._log(op_type, payload, coalesce)
        return result

    def _build_payload(self, rec: _Recorder) -> dict[str, dict[str, list[Row | None]]] | None:
        payload: dict[str, dict[str, list[Row | None]]] = {}
        for table in _TABLES:
            changed = {}
            for row_id, before in rec.before[table].items():
                after = self._row(table, row_id)
                if before != after:
                    changed[row_id] = [before, after]
            if changed:
                payload[table] = changed
        return payload or None

    def _log(self, op_type: str, payload: dict, coalesce: str | None) -> None:
        now = _now()
        if coalesce and self._try_coalesce(payload, coalesce, now):
            return
        # A new change makes anything that was undone permanently unreachable by redo.
        self.conn.execute("UPDATE operation_log SET undone = 2 WHERE undone = 1")
        stored = {**payload, "coalesce": coalesce}
        self.conn.execute(
            "INSERT INTO operation_log (ts, actor, op_type, payload) VALUES (?, ?, ?, ?)",
            (now, self.actor, op_type, json.dumps(stored)),
        )

    def _try_coalesce(self, payload: dict, key: str, now: str) -> bool:
        if self.conn.execute("SELECT 1 FROM operation_log WHERE undone = 1 LIMIT 1").fetchone():
            return False  # there is redo history; start a fresh step instead
        last = self.conn.execute(
            "SELECT id, ts, actor, payload FROM operation_log WHERE undone = 0 "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if last is None or last[2] != self.actor:
            return False
        prev = json.loads(last[3])
        if prev.get("coalesce") != key:
            return False
        if datetime.fromisoformat(now) - datetime.fromisoformat(last[1]) > COALESCE_WINDOW:
            return False
        for table in _TABLES:
            for row_id, (before, after) in payload.get(table, {}).items():
                existing = prev.setdefault(table, {}).get(row_id)
                if existing is None:
                    prev[table][row_id] = [before, after]
                else:
                    existing[1] = after
        self.conn.execute(
            "UPDATE operation_log SET ts = ?, payload = ? WHERE id = ?",
            (now, json.dumps(prev), last[0]),
        )
        return True

    # ------------------------------------------------------------------ undo / redo

    def can_undo(self) -> bool:
        return (
            self.conn.execute("SELECT 1 FROM operation_log WHERE undone = 0").fetchone() is not None
        )

    def can_redo(self) -> bool:
        return (
            self.conn.execute("SELECT 1 FROM operation_log WHERE undone = 1").fetchone() is not None
        )

    def undo(self) -> list[str] | None:
        """Undo the most recent change. Returns the affected list ids, or None if empty."""
        return self._step(want=0, new_state=1, side=0)

    def redo(self) -> list[str] | None:
        return self._step(want=1, new_state=0, side=1)

    def _step(self, *, want: int, new_state: int, side: int) -> list[str] | None:
        order = "DESC" if want == 0 else "ASC"
        with self._transaction(defer_fk=True):
            found = self.conn.execute(
                f"SELECT id, payload FROM operation_log WHERE undone = ? "  # noqa: S608
                f"ORDER BY id {order} LIMIT 1",
                (want,),
            ).fetchone()
            if found is None:
                return None
            payload = json.loads(found[1])
            touched: set[str] = set()
            for table in _TABLES:
                for row_id, pair in payload.get(table, {}).items():
                    snapshot = pair[side]
                    self._restore(table, row_id, snapshot)
                    for snap in pair:
                        if snap is not None:
                            touched.add(snap["id"] if table == "lists" else snap["list_id"])
            self.conn.execute(
                "UPDATE operation_log SET undone = ? WHERE id = ?", (new_state, found[0])
            )
        return sorted(touched)

    def _restore(self, table: str, row_id: str, snapshot: Row | None) -> None:
        if snapshot is None:
            self.conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))  # noqa: S608
            return
        cols = list(snapshot)
        # The log is data in the database; never build SQL from names it does not vouch for.
        if set(cols) - self._columns[table] or "id" not in cols:
            raise OutlineError("The undo history is damaged and cannot be applied.")
        names = ", ".join(cols)
        marks = ", ".join("?" for _ in cols)
        updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c != "id")
        self.conn.execute(
            f"INSERT INTO {table} ({names}) VALUES ({marks}) "  # noqa: S608
            f"ON CONFLICT(id) DO UPDATE SET {updates}",
            [snapshot[c] for c in cols],
        )

    # ------------------------------------------------------------------ placement helpers

    def _sibling_ids(self, table: str, scope: tuple, exclude: str | None = None) -> list[Row]:
        if table == "lists":
            rows = self._rows("SELECT id, order_key FROM lists ORDER BY order_key, id")
        else:
            list_id, parent_id = scope
            rows = self._rows(
                "SELECT id, order_key FROM nodes WHERE list_id = ? AND parent_id IS ? "
                "ORDER BY order_key, id",
                (list_id, parent_id),
            )
        return [r for r in rows if r["id"] != exclude]

    def _key_for(
        self,
        siblings: list[Row],
        after_id: str | None,
        at: Literal["start", "end"],
    ) -> str:
        keys = [s["order_key"] for s in siblings]
        if after_id is not None:
            ids = [s["id"] for s in siblings]
            if after_id not in ids:
                raise OutlineError("The item to place after is not in that group.")
            i = ids.index(after_id)
            return key_between(keys[i], keys[i + 1] if i + 1 < len(keys) else None)
        if at == "start":
            return key_between(None, keys[0] if keys else None)
        return key_between(keys[-1] if keys else None, None)

    def _depth(self, node_id: str) -> int:
        row = self.conn.execute(
            "WITH RECURSIVE up(id, parent_id, d) AS ("
            " SELECT id, parent_id, 0 FROM nodes WHERE id = ?"
            " UNION ALL SELECT n.id, n.parent_id, up.d + 1"
            " FROM nodes n JOIN up ON n.id = up.parent_id"
            ") SELECT max(d) FROM up",
            (node_id,),
        ).fetchone()
        return row[0] or 0

    def _subtree(self, node_id: str) -> list[tuple[str, int]]:
        """(id, relative depth) for the node and all its descendants."""
        return [
            (r[0], r[1])
            for r in self.conn.execute(
                "WITH RECURSIVE sub(id, d) AS ("
                " SELECT id, 0 FROM nodes WHERE id = ?"
                " UNION ALL SELECT n.id, sub.d + 1 FROM nodes n JOIN sub ON n.parent_id = sub.id"
                ") SELECT id, d FROM sub",
                (node_id,),
            )
        ]

    def _require_node(self, node_id: str) -> Row:
        row = self._row("nodes", node_id)
        if row is None:
            raise NotFoundError("That item no longer exists.")
        return row

    def _require_list(self, list_id: str) -> Row:
        row = self._row("lists", list_id)
        if row is None:
            raise NotFoundError("That tab no longer exists.")
        return row

    # ------------------------------------------------------------------ tabs

    def list_lists(self, *, include_archived: bool = False) -> list[Row]:
        where = "" if include_archived else "WHERE archived = 0"
        return self._rows(f"SELECT * FROM lists {where} ORDER BY order_key, id")  # noqa: S608

    def create_list(
        self, name: str, *, after_id: str | None = None, at: Literal["start", "end"] = "end"
    ) -> Row:
        cleaned = clean_text(name, limit=MAX_NAME).strip()
        if not cleaned:
            raise OutlineError("A tab needs a name.")
        new_id = uuid.uuid4().hex

        def body(rec: _Recorder) -> None:
            if after_id is not None:
                self._require_list(after_id)
            key = self._key_for(self._sibling_ids("lists", ()), after_id, at)
            rec.list(new_id)
            now = _now()
            self.conn.execute(
                "INSERT INTO lists (id, name, order_key, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (new_id, cleaned, key, now, now),
            )

        self._change("create_list", body)
        return self._require_list(new_id)

    def update_list(self, list_id: str, patch: ListPatch | dict) -> Row:
        p = patch if isinstance(patch, ListPatch) else ListPatch.model_validate(patch)

        def body(rec: _Recorder) -> None:
            self._require_list(list_id)
            if p.archived is True:
                others = self.conn.execute(
                    "SELECT count(*) FROM lists WHERE archived = 0 AND id != ?", (list_id,)
                ).fetchone()[0]
                if others == 0:
                    raise OutlineError("You need at least one open tab.")
            sets: dict[str, Any] = {}
            if p.name is not None:
                sets["name"] = p.name
            if p.color is not None:
                sets["color"] = p.color
            if p.icon is not None:
                sets["icon"] = p.icon
            if p.archived is not None:
                sets["archived"] = int(p.archived)
            if p.ai_policy is not None:
                sets["ai_policy"] = p.ai_policy
            for field in p.clear:
                sets[field] = None
            if not sets:
                return
            rec.list(list_id)
            self._update("lists", list_id, sets)

        self._change("update_list", body)
        return self._require_list(list_id)

    def move_list(
        self, list_id: str, *, after_id: str | None = None, at: Literal["start", "end"] = "end"
    ) -> Row:
        def body(rec: _Recorder) -> None:
            self._require_list(list_id)
            if after_id == list_id:
                raise OutlineError("A tab cannot be placed after itself.")
            siblings = self._sibling_ids("lists", (), exclude=list_id)
            key = self._key_for(siblings, after_id, at)
            rec.list(list_id)
            self._update("lists", list_id, {"order_key": key})

        self._change("move_list", body)
        return self._require_list(list_id)

    def _update(self, table: str, row_id: str, sets: dict[str, Any]) -> None:
        if set(sets) - self._columns[table]:
            raise OutlineError("Unknown field.")
        sets = {**sets, "updated_at": _now()}
        assignments = ", ".join(f"{c} = ?" for c in sets)
        self.conn.execute(
            f"UPDATE {table} SET {assignments} WHERE id = ?",  # noqa: S608
            [*sets.values(), row_id],
        )

    # ------------------------------------------------------------------ items

    def get_outline(self, list_id: str) -> dict[str, Any]:
        """The tab plus every item in display order, with depth and has_children."""
        tab = self._require_list(list_id)
        items = self._rows(
            "WITH RECURSIVE t(id, depth, path) AS ("
            " SELECT id, 0, order_key FROM nodes WHERE list_id = ? AND parent_id IS NULL"
            " UNION ALL"
            " SELECT n.id, t.depth + 1, t.path || '/' || n.order_key"
            " FROM nodes n JOIN t ON n.parent_id = t.id"
            ") SELECT n.*, t.depth AS depth,"
            " EXISTS (SELECT 1 FROM nodes c WHERE c.parent_id = n.id) AS has_children"
            " FROM t JOIN nodes n ON n.id = t.id ORDER BY t.path, n.id",
            (list_id,),
        )
        return {"list": tab, "items": items}

    def add_node(
        self,
        list_id: str,
        text: str = "",
        *,
        kind: Kind = "check",
        parent_id: str | None = None,
        after_id: str | None = None,
        at: Literal["start", "end"] = "end",
    ) -> Row:
        if kind not in ("check", "bullet"):
            raise OutlineError("An item must be a checkbox or a bullet.")
        cleaned = clean_text(text, limit=MAX_TEXT)
        new_id = uuid.uuid4().hex

        def body(rec: _Recorder) -> None:
            self._require_list(list_id)
            if parent_id is not None:
                parent = self._require_node(parent_id)
                if parent["list_id"] != list_id:
                    raise OutlineError("The parent item is in a different tab.")
                if self._depth(parent_id) + 1 > MAX_DEPTH - 1:
                    raise OutlineError(f"Items can be nested at most {MAX_DEPTH} levels deep.")
                rec.node(parent_id)
                self._update("nodes", parent_id, {"collapsed": 0})
            key = self._key_for(self._sibling_ids("nodes", (list_id, parent_id)), after_id, at)
            rec.node(new_id)
            now = _now()
            self.conn.execute(
                "INSERT INTO nodes (id, list_id, parent_id, order_key, kind, text, "
                "source_type, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'manual', ?, ?)",
                (new_id, list_id, parent_id, key, kind, cleaned, now, now),
            )

        self._change("add_node", body)
        return self._require_node(new_id)

    def update_node(self, node_id: str, patch: NodePatch | dict) -> Row:
        p = patch if isinstance(patch, NodePatch) else NodePatch.model_validate(patch)
        only_text = p.text is not None and not (
            p.kind or p.user_priority or p.user_effort_min or p.user_due or p.clear
        )

        def body(rec: _Recorder) -> None:
            node = self._require_node(node_id)
            sets: dict[str, Any] = {}
            if p.text is not None:
                sets["text"] = p.text
            if p.kind is not None:
                sets["kind"] = p.kind
                if p.kind == "bullet":
                    sets["done"] = 0  # a bullet has no done state; do not hide one
            if p.user_priority is not None:
                sets["user_priority"] = p.user_priority
            if p.user_effort_min is not None:
                sets["user_effort_min"] = p.user_effort_min
            if p.user_due is not None:
                sets["user_due"] = p.user_due
            for field in p.clear:
                sets[field] = None
            sets = {k: v for k, v in sets.items() if node[k] != v}
            if not sets:
                return
            if "text" in sets and node["ai_status"] == "suggested":
                # The suggestion was about the old wording. Do not leave it next to new text.
                sets.update(
                    ai_status=None,
                    ai_priority=None,
                    ai_effort_min=None,
                    ai_confidence=None,
                    ai_rationale=None,
                    ai_audit_id=None,
                )
            rec.node(node_id)
            self._update("nodes", node_id, sets)

        self._change("update_node", body, coalesce=f"text:{node_id}" if only_text else None)
        return self._require_node(node_id)

    def set_done(self, node_id: str, done: bool, *, cascade: bool = False) -> Row:
        def body(rec: _Recorder) -> None:
            node = self._require_node(node_id)
            if node["kind"] != "check":
                raise OutlineError("Only checkbox items can be completed.")
            targets = [node_id]
            if cascade:
                targets = [i for i, _ in self._subtree(node_id)]
            for tid in targets:
                row = self._require_node(tid)
                if row["kind"] == "check" and row["done"] != int(done):
                    rec.node(tid)
                    self._update("nodes", tid, {"done": int(done)})

        self._change("set_done", body)
        return self._require_node(node_id)

    # ------------------------------------------------------------------ AI suggestions

    def set_ai_suggestion(
        self,
        node_id: str,
        *,
        priority: int,
        effort_min: int,
        confidence: float,
        rationale: str,
        audit_id: int | None = None,
    ) -> Row:
        """Record an AI estimate as a *suggestion*. It never touches the user's own fields."""
        if self.actor != "ai":
            raise OutlineError("Only the AI actor can record suggestions.")

        def body(rec: _Recorder) -> None:
            self._require_node(node_id)
            rec.node(node_id)
            self._update(
                "nodes",
                node_id,
                {
                    "ai_priority": priority,
                    "ai_effort_min": effort_min,
                    "ai_confidence": confidence,
                    "ai_rationale": rationale,
                    "ai_status": "suggested",
                    "ai_audit_id": audit_id,
                },
            )

        self._change("ai_suggest", body)
        return self._require_node(node_id)

    def accept_ai_suggestion(self, node_id: str) -> Row:
        """The user takes the suggestion: its values become the user's own values."""

        def body(rec: _Recorder) -> None:
            node = self._require_node(node_id)
            if node["ai_status"] != "suggested":
                raise OutlineError("There is no suggestion to accept.")
            rec.node(node_id)
            sets: dict[str, Any] = {"ai_status": "accepted"}
            # A value the user already set is never overwritten by a suggestion.
            if node["user_priority"] is None and node["ai_priority"] is not None:
                sets["user_priority"] = node["ai_priority"]
            if node["user_effort_min"] is None and node["ai_effort_min"] is not None:
                sets["user_effort_min"] = node["ai_effort_min"]
            self._update("nodes", node_id, sets)

        self._change("accept_ai", body)
        return self._require_node(node_id)

    def dismiss_ai_suggestion(self, node_id: str) -> Row:
        def body(rec: _Recorder) -> None:
            node = self._require_node(node_id)
            if node["ai_status"] != "suggested":
                raise OutlineError("There is no suggestion to dismiss.")
            rec.node(node_id)
            self._update("nodes", node_id, {"ai_status": "dismissed"})

        self._change("dismiss_ai", body)
        return self._require_node(node_id)

    def add_children(self, parent_id: str, texts: list[str], *, kind: Kind = "check") -> list[Row]:
        """Add several items under one parent as a single undo step."""
        if not texts:
            raise OutlineError("There is nothing to add.")
        cleaned = [clean_text(t, limit=MAX_TEXT) for t in texts]
        ids = [uuid.uuid4().hex for _ in cleaned]

        def body(rec: _Recorder) -> None:
            parent = self._require_node(parent_id)
            if self._depth(parent_id) + 1 > MAX_DEPTH - 1:
                raise OutlineError(f"Items can be nested at most {MAX_DEPTH} levels deep.")
            rec.node(parent_id)
            self._update("nodes", parent_id, {"collapsed": 0})
            siblings = self._sibling_ids("nodes", (parent["list_id"], parent_id))
            key = siblings[-1]["order_key"] if siblings else None
            now = _now()
            for new_id, text in zip(ids, cleaned, strict=True):
                key = key_between(key, None)
                rec.node(new_id)
                self.conn.execute(
                    "INSERT INTO nodes (id, list_id, parent_id, order_key, kind, text, "
                    "source_type, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'manual', ?, ?)",
                    (new_id, parent["list_id"], parent_id, key, kind, text, now, now),
                )

        self._change("add_children", body)
        return [self._require_node(i) for i in ids]

    def set_collapsed(self, node_id: str, collapsed: bool) -> None:
        """View state only: not logged and not undoable."""
        self._require_node(node_id)
        self.conn.execute("UPDATE nodes SET collapsed = ? WHERE id = ?", (int(collapsed), node_id))

    def delete_node(self, node_id: str) -> list[str]:
        """Delete an item and everything nested under it. Undoable."""

        def body(rec: _Recorder) -> list[str]:
            self._require_node(node_id)
            ids = [i for i, _ in self._subtree(node_id)]
            for i in ids:
                rec.node(i)
            self.conn.execute("DELETE FROM nodes WHERE id = ?", (node_id,))
            return ids

        return self._change("delete_node", body)

    def move_node(
        self,
        node_id: str,
        *,
        parent_id: str | None,
        after_id: str | None = None,
        at: Literal["start", "end"] = "end",
    ) -> Row:
        def body(rec: _Recorder) -> None:
            self._reparent(rec, node_id, parent_id, after_id, at)

        self._change("move_node", body)
        return self._require_node(node_id)

    def _reparent(
        self,
        rec: _Recorder,
        node_id: str,
        parent_id: str | None,
        after_id: str | None,
        at: Literal["start", "end"],
    ) -> None:
        node = self._require_node(node_id)
        if after_id == node_id:
            raise OutlineError("An item cannot be placed after itself.")
        sub = self._subtree(node_id)
        height = max(d for _, d in sub)
        if parent_id is not None:
            parent = self._require_node(parent_id)
            if parent["list_id"] != node["list_id"]:
                raise OutlineError("Items cannot be moved between tabs yet.")
            if parent_id in {i for i, _ in sub}:
                raise OutlineError("An item cannot be moved inside itself.")
            new_depth = self._depth(parent_id) + 1
        else:
            new_depth = 0
        if new_depth + height > MAX_DEPTH - 1:
            raise OutlineError(f"Items can be nested at most {MAX_DEPTH} levels deep.")
        siblings = self._sibling_ids("nodes", (node["list_id"], parent_id), exclude=node_id)
        key = self._key_for(siblings, after_id, at)
        if parent_id is not None:
            rec.node(parent_id)
            self._update("nodes", parent_id, {"collapsed": 0})
        rec.node(node_id)
        self._update("nodes", node_id, {"parent_id": parent_id, "order_key": key})

    def indent(self, node_id: str) -> Row:
        """Make the item a child of the sibling just above it (Tab)."""

        def body(rec: _Recorder) -> None:
            node = self._require_node(node_id)
            sibs = self._sibling_ids("nodes", (node["list_id"], node["parent_id"]))
            ids = [s["id"] for s in sibs]
            i = ids.index(node_id)
            if i == 0:
                raise OutlineError("There is nothing above to nest this under.")
            self._reparent(rec, node_id, ids[i - 1], None, "end")

        self._change("indent", body)
        return self._require_node(node_id)

    def outdent(self, node_id: str) -> Row:
        """Move the item up one level, to just after its parent (Shift+Tab)."""

        def body(rec: _Recorder) -> None:
            node = self._require_node(node_id)
            if node["parent_id"] is None:
                raise OutlineError("This item is already at the top level.")
            parent = self._require_node(node["parent_id"])
            self._reparent(rec, node_id, parent["parent_id"], parent["id"], "end")

        self._change("outdent", body)
        return self._require_node(node_id)

    def move_sibling(self, node_id: str, direction: Literal[-1, 1]) -> Row:
        """Swap with the neighbouring item above (-1) or below (+1). A no-op at the ends."""

        def body(rec: _Recorder) -> None:
            node = self._require_node(node_id)
            ids = [
                s["id"] for s in self._sibling_ids("nodes", (node["list_id"], node["parent_id"]))
            ]
            i = ids.index(node_id)
            if direction == -1:
                if i == 0:
                    return
                after = ids[i - 2] if i >= 2 else None
                self._reparent(rec, node_id, node["parent_id"], after, "start")
            else:
                if i == len(ids) - 1:
                    return
                self._reparent(rec, node_id, node["parent_id"], ids[i + 1], "end")

        self._change("move_sibling", body)
        return self._require_node(node_id)
