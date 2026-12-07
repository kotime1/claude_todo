"""The only surface the UI can call.

pywebview exposes every public method of the object it is given, and it also walks into
every public non-callable attribute. So this class follows strict rules, enforced by tests:

* All state is in underscore-prefixed attributes (pywebview skips those).
* Every public method is on ``PUBLIC_API`` below, takes plain JSON-like arguments, checks
  their types, and does one narrow thing. There is no generic "run SQL/command" method.
* Nothing here can read a secret. The API key is write-only: ``set_api_key`` stores it and
  returns a masked hint, ``remove_api_key`` deletes it, and no method returns the real value.
* AI calls take seconds, so they must not hold the lock the whole time. ``_ai`` wraps them
  with the same error handling as ``_api`` but leaves locking to the AI service, which takes
  the lock only for its short database phases.
* Every method returns ``{"ok": True, "data": ...}`` or ``{"ok": False, "error": "..."}``.
  Error text is safe to show. Unexpected errors are reduced to a generic message so that
  task text, keys or file paths are never echoed back.
"""

from __future__ import annotations

import functools
import logging
import threading
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from .ai.service import AIError, AIService, ProviderFactory
from .domain import NodePatch, Outline, OutlineError
from .settings import Settings, load_settings, save_settings
from .storage.db import Connection
from .storage.secrets import SecretError, delete_secret, describe_secrets, set_secret

log = logging.getLogger("tasktree.bridge")

MAX_ID = 64

PUBLIC_API = frozenset(
    {
        "get_state",
        "get_outline",
        "list_archived",
        "create_list",
        "update_list",
        "move_list",
        "add_node",
        "update_node",
        "set_done",
        "set_collapsed",
        "delete_node",
        "indent",
        "outdent",
        "move_sibling",
        "undo",
        "redo",
        "save_settings",
        "ai_status",
        "set_api_key",
        "remove_api_key",
        "ai_estimate",
        "ai_resolve_estimate",
        "ai_propose_plan",
        "ai_apply_plan",
        "ai_dismiss_plan",
        "ai_audit",
        "ai_is_complex",
    }
)


class _BadRequest(ValueError):
    """The UI sent something malformed."""


def _id(value: Any, what: str = "id") -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_ID:
        raise _BadRequest(f"Invalid {what}.")
    return value


def _opt_id(value: Any, what: str = "id") -> str | None:
    return None if value is None else _id(value, what)


def _bool(value: Any, what: str) -> bool:
    if not isinstance(value, bool):
        raise _BadRequest(f"Invalid {what}.")
    return value


def _text(value: Any, what: str, limit: int = 10_000) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise _BadRequest(f"Invalid {what}.")
    return value


def _choice(value: Any, options: tuple, what: str) -> Any:
    if value not in options:
        raise _BadRequest(f"Invalid {what}.")
    return value


def _dict(value: Any, what: str) -> dict:
    if not isinstance(value, dict):
        raise _BadRequest(f"Invalid {what}.")
    return value


def _friendly(exc: ValidationError) -> str:
    first = exc.errors(include_input=False, include_url=False, include_context=False)[0]
    where = ".".join(str(p) for p in first["loc"])
    return f"{where}: {first['msg']}" if where else first["msg"]


def _api(fn: Callable[..., Any]) -> Callable[..., dict]:
    """Serialise access, convert errors into the response envelope."""

    @functools.wraps(fn)
    def wrapper(self: Bridge, *args: Any, **kwargs: Any) -> dict:
        with self._lock:
            try:
                return {"ok": True, "data": fn(self, *args, **kwargs)}
            except (OutlineError, _BadRequest) as exc:
                return {"ok": False, "error": str(exc)}
            except ValidationError as exc:
                return {"ok": False, "error": _friendly(exc)}
            except ValueError as exc:  # validators in domain.models raise plain ValueError
                return {"ok": False, "error": str(exc)}
            except Exception:
                # Log the type only: the message could contain user text.
                import sys

                log.error("Unexpected error in %s: %s", fn.__name__, sys.exc_info()[0])
                return {"ok": False, "error": "Something went wrong. Your data was not changed."}

    return wrapper


def _ai(fn: Callable[..., Any]) -> Callable[..., dict]:
    """Like ``_api`` but does NOT hold the lock: the AI service locks only its short phases,
    so a slow network call never freezes typing. Failures carry a stable ``code`` for the UI."""

    @functools.wraps(fn)
    def wrapper(self: Bridge, *args: Any, **kwargs: Any) -> dict:
        try:
            return {"ok": True, "data": fn(self, *args, **kwargs)}
        except AIError as exc:
            return {"ok": False, "error": exc.message, "code": exc.code}
        except (OutlineError, _BadRequest, SecretError) as exc:
            return {"ok": False, "error": str(exc), "code": "invalid"}
        except ValidationError as exc:
            return {"ok": False, "error": _friendly(exc), "code": "invalid"}
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "code": "invalid"}
        except Exception:
            import sys

            log.error("Unexpected error in %s: %s", fn.__name__, sys.exc_info()[0])
            return {
                "ok": False,
                "error": "Something went wrong. Your data was not changed.",
                "code": "error",
            }

    return wrapper


class Bridge:
    def __init__(self, conn: Connection, *, provider_factory: ProviderFactory | None = None):
        self._lock = threading.RLock()
        self._conn = conn
        self._outline = Outline(conn)
        self._ai = AIService(conn, lambda: self._lock, provider_factory=provider_factory)
        # If AI is already set up, load the (slow) SDK in the background so the first click
        # is quick. Skipped for tests, which pass their own provider.
        if provider_factory is None:
            self._ai.warm_up()

    # ---------------------------------------------------------------- helpers (private)

    def _flags(self) -> dict:
        return {"can_undo": self._outline.can_undo(), "can_redo": self._outline.can_redo()}

    def _snapshot(self, list_id: str | None = None) -> dict:
        """Fresh tab list and undo flags, plus the outline of one tab if given."""
        out = {"lists": self._outline.list_lists(), **self._flags()}
        if list_id is not None:
            out["outline"] = self._outline.get_outline(list_id)
        return out

    def _list_of(self, node_id: str) -> str:
        row = self._conn.execute("SELECT list_id FROM nodes WHERE id = ?", (node_id,)).fetchone()
        if row is None:
            raise OutlineError("That item no longer exists.")
        return row[0]

    # ---------------------------------------------------------------- reads

    @_api
    def get_state(self) -> dict:
        lists = self._outline.list_lists()
        return {
            "settings": load_settings(self._conn).model_dump(),
            "lists": lists,
            "outline": self._outline.get_outline(lists[0]["id"]) if lists else None,
            **self._flags(),
        }

    @_api
    def get_outline(self, list_id: str) -> dict:
        return self._snapshot(_id(list_id, "tab"))

    # ---------------------------------------------------------------- tabs

    @_api
    def list_archived(self) -> list:
        return [t for t in self._outline.list_lists(include_archived=True) if t["archived"]]

    @_api
    def create_list(self, name: str, after_id: str | None = None) -> dict:
        row = self._outline.create_list(_text(name, "name", 500), after_id=_opt_id(after_id))
        return {"created": row["id"], **self._snapshot(row["id"])}

    @_api
    def update_list(self, list_id: str, patch: dict) -> dict:
        lid = _id(list_id, "tab")
        self._outline.update_list(lid, _dict(patch, "changes"))
        return self._snapshot(lid)

    @_api
    def move_list(self, list_id: str, after_id: str | None = None, at: str = "end") -> dict:
        lid = _id(list_id, "tab")
        self._outline.move_list(
            lid, after_id=_opt_id(after_id), at=_choice(at, ("start", "end"), "position")
        )
        return self._snapshot(lid)

    # ---------------------------------------------------------------- items

    @_api
    def add_node(
        self,
        list_id: str,
        text: str = "",
        kind: str = "check",
        parent_id: str | None = None,
        after_id: str | None = None,
    ) -> dict:
        lid = _id(list_id, "tab")
        row = self._outline.add_node(
            lid,
            _text(text, "text", 5000),
            kind=_choice(kind, ("check", "bullet"), "kind"),
            parent_id=_opt_id(parent_id),
            after_id=_opt_id(after_id),
        )
        return {"created": row["id"], **self._snapshot(lid)}

    @_api
    def update_node(self, node_id: str, patch: dict) -> dict:
        nid = _id(node_id, "item")
        patch = _dict(patch, "changes")
        row = self._outline.update_node(nid, NodePatch.model_validate(patch))
        # Typing updates are frequent, so return only this item instead of the whole tab.
        return {"node": row, **self._flags()}

    @_api
    def set_done(self, node_id: str, done: bool, cascade: bool = False) -> dict:
        nid = _id(node_id, "item")
        self._outline.set_done(nid, _bool(done, "value"), cascade=_bool(cascade, "option"))
        return self._snapshot(self._list_of(nid))

    @_api
    def set_collapsed(self, node_id: str, collapsed: bool) -> dict:
        nid = _id(node_id, "item")
        self._outline.set_collapsed(nid, _bool(collapsed, "value"))
        return self._snapshot(self._list_of(nid))

    @_api
    def delete_node(self, node_id: str) -> dict:
        nid = _id(node_id, "item")
        lid = self._list_of(nid)
        self._outline.delete_node(nid)
        return self._snapshot(lid)

    @_api
    def indent(self, node_id: str) -> dict:
        nid = _id(node_id, "item")
        self._outline.indent(nid)
        return self._snapshot(self._list_of(nid))

    @_api
    def outdent(self, node_id: str) -> dict:
        nid = _id(node_id, "item")
        self._outline.outdent(nid)
        return self._snapshot(self._list_of(nid))

    @_api
    def move_sibling(self, node_id: str, direction: int) -> dict:
        nid = _id(node_id, "item")
        d = _choice(direction, (-1, 1), "direction")
        self._outline.move_sibling(nid, d)
        return self._snapshot(self._list_of(nid))

    # ---------------------------------------------------------------- undo / redo

    @_api
    def undo(self, current_list_id: str | None = None) -> dict:
        return self._step(self._outline.undo(), current_list_id)

    @_api
    def redo(self, current_list_id: str | None = None) -> dict:
        return self._step(self._outline.redo(), current_list_id)

    def _step(self, touched: list[str] | None, current: str | None) -> dict:
        current = _opt_id(current, "tab")
        lists = self._outline.list_lists()
        ids = {t["id"] for t in lists}
        # Show the tab the change happened in; fall back to the current or first tab.
        target = next((t for t in touched or [] if t in ids), None)
        if target is None:
            target = current if current in ids else (lists[0]["id"] if lists else None)
        return {"changed": touched is not None, **self._snapshot(target)}

    # ---------------------------------------------------------------- settings

    @_api
    def save_settings(self, settings: dict) -> dict:
        checked = Settings.model_validate(_dict(settings, "settings"))
        save_settings(self._conn, checked)
        self._ai.warm_up()
        return {"settings": load_settings(self._conn).model_dump(), "ai": self._ai.status()}

    # ---------------------------------------------------------------- AI: key and status

    @_api
    def ai_status(self) -> dict:
        return {**self._ai.status(), "key_hint": describe_secrets(self._conn)["anthropic_api_key"]}

    @_api
    def set_api_key(self, key: str) -> dict:
        """Store the Claude key. Returns only a masked hint; the value is never sent back."""
        set_secret(self._conn, "anthropic_api_key", _text(key, "key", 600))
        self._ai.warm_up()
        return {**self._ai.status(), "key_hint": describe_secrets(self._conn)["anthropic_api_key"]}

    @_api
    def remove_api_key(self) -> dict:
        delete_secret(self._conn, "anthropic_api_key")
        return {**self._ai.status(), "key_hint": None}

    @_api
    def ai_audit(self, limit: int = 50) -> list:
        if not isinstance(limit, int) or isinstance(limit, bool):
            raise _BadRequest("Invalid limit.")
        return self._ai.audit_entries(limit)

    @_api
    def ai_is_complex(self, text: str) -> bool:
        """Local, free, no network: should the plan button be offered for this text?"""
        return self._ai.complexity_hint(_text(text, "text", 5000))

    # ---------------------------------------------------------------- AI: features (slow)

    @_ai
    def ai_estimate(self, node_id: str) -> dict:
        nid = _id(node_id, "item")
        out = self._ai.estimate(nid)
        return {**out, "node": self._node_view(nid)}

    @_ai
    def ai_resolve_estimate(self, node_id: str, action: str) -> dict:
        nid = _id(node_id, "item")
        out = self._ai.resolve_estimate(nid, _choice(action, ("accept", "dismiss"), "action"))
        return {**out, "node": self._node_view(nid), **self._flags_locked()}

    @_ai
    def ai_propose_plan(self, node_id: str) -> dict:
        return self._ai.propose_plan(_id(node_id, "item"))

    @_ai
    def ai_apply_plan(self, node_id: str, audit_id: int, chosen: list) -> dict:
        nid = _id(node_id, "item")
        if not isinstance(audit_id, int) or isinstance(audit_id, bool):
            raise _BadRequest("Invalid plan.")
        if not isinstance(chosen, list) or len(chosen) > 20:
            raise _BadRequest("Invalid selection.")
        out = self._ai.apply_plan(nid, audit_id, chosen)
        with self._lock:
            return {**out, **self._snapshot(self._list_of(nid))}

    @_ai
    def ai_dismiss_plan(self, audit_id: int) -> dict:
        if not isinstance(audit_id, int) or isinstance(audit_id, bool):
            raise _BadRequest("Invalid plan.")
        return self._ai.dismiss_plan(audit_id)

    # ---------------------------------------------------------------- helpers for AI methods

    def _node_view(self, node_id: str) -> dict | None:
        with self._lock:
            row = self._outline._row("nodes", node_id)
            return row

    def _flags_locked(self) -> dict:
        with self._lock:
            return self._flags()
