"""Runs AI features: gate, spend cap, provider call, validation, audit.

Threading model. The bridge holds one lock around database work, but a model call takes
seconds and must not freeze typing. So each feature runs in three phases:

  prepare   (lock held)     gate, read the item, reserve worst-case spend, write an audit row
  call      (lock NOT held) the network request
  finish    (lock held)     re-check the item is unchanged, store the result, settle spend

``prepare`` and ``finish`` take the lock through the ``locked`` context manager passed in by the
bridge, so this module never touches the lock directly and tests can pass a plain one.

Spend. The reservation is a worst-case cost written as ``cost_usd`` on the audit row before the
call. The monthly total sums that column, so overlapping calls cannot together overshoot the
cap, and a crash mid-call leaves a (conservative) charge rather than a missing one.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Any

from ..domain import Outline
from ..settings import Settings, load_settings
from ..storage.db import Connection
from ..storage.secrets import get_secret
from . import features, gate
from .pricing import UnknownModelError, cost_usd, price_of, worst_case_usd
from .provider import AIProvider, ProviderError, StructuredResult

log = logging.getLogger("tasktree.ai")

Locked = Callable[[], AbstractContextManager[Any]]
ProviderFactory = Callable[[str], AIProvider]

ESTIMATE_MAX_TOKENS = 300
PLAN_MAX_TOKENS = 1200
# Rough upper bound on prompt tokens from characters, deliberately pessimistic.
_CHARS_PER_TOKEN = 3


def _claude_provider(key: str) -> AIProvider:
    # Imported here because the SDK takes ~12s to import on this machine, and most launches
    # never make an AI call.
    from .claude import ClaudeProvider

    return ClaudeProvider(key)


class AIError(Exception):
    """A feature could not complete. ``code`` is stable for the UI; ``message`` is safe to show."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _month_start() -> str:
    n = datetime.now(UTC)
    return datetime(n.year, n.month, 1, tzinfo=UTC).isoformat()


def _estimate_tokens(*texts: str) -> int:
    return sum(len(t) for t in texts) // _CHARS_PER_TOKEN + 50


class AIService:
    def __init__(
        self,
        conn: Connection,
        locked: Locked,
        *,
        provider_factory: ProviderFactory | None = None,
    ):
        self._conn = conn
        self._locked = locked
        self._factory: ProviderFactory = provider_factory or _claude_provider
        self._ai_outline = Outline(conn, actor="ai")
        self._user_outline = Outline(conn, actor="user")
        self._warming = False

    # ------------------------------------------------------------------ status

    def warm_up(self) -> None:
        """Load the SDK in the background when AI is configured, so the first call is quick and
        never imports it while the database lock is held. Safe to call repeatedly."""
        if self._warming or not self.status()["ready"]:
            return
        self._warming = True

        def work() -> None:
            try:
                features.warm_up()
            except Exception as exc:
                # A failed warm-up only means a slower first call, so it is not fatal. Reset the
                # flag so a later attempt can retry, and log the type only (never the message).
                self._warming = False
                log.warning("AI warm-up failed: %s", type(exc).__name__)

        threading.Thread(target=work, name="ai-warmup", daemon=True).start()

    def month_spend(self) -> float:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) FROM ai_audit_log WHERE ts >= ?", (_month_start(),)
        ).fetchone()
        return float(row[0])

    def status(self) -> dict:
        s = load_settings(self._conn).ai
        has_key = get_secret(self._conn, "anthropic_api_key") is not None
        spent = self.month_spend()
        return {
            "enabled": s.enabled,
            "has_key": has_key,
            "ready": s.enabled and has_key and s.provider == "anthropic",
            "month_spend_usd": round(spent, 4),
            "monthly_cap_usd": s.monthly_cap_usd,
            "tokens_this_month": self._tokens_this_month(),
        }

    def _tokens_this_month(self) -> dict:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(tokens_in), 0), COALESCE(SUM(tokens_out), 0), count(*) "
            "FROM ai_audit_log WHERE ts >= ? AND decision != 'error'",
            (_month_start(),),
        ).fetchone()
        return {"input": row[0], "output": row[1], "calls": row[2]}

    # ------------------------------------------------------------------ shared steps

    def _node_for_ai(self, node_id: str) -> tuple[dict, dict]:
        node = self._conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
        if node is None:
            raise AIError("not_found", "That item no longer exists.")
        cols = [d[0] for d in self._conn.execute("SELECT * FROM nodes LIMIT 0").description]
        node_d = dict(zip(cols, node, strict=True))
        tab = self._conn.execute(
            "SELECT id, ai_policy FROM lists WHERE id = ?", (node_d["list_id"],)
        ).fetchone()
        return node_d, {"id": tab[0], "ai_policy": tab[1]}

    def _prepare(
        self,
        *,
        feature_flag: str,
        feature: str,
        node_id: str,
        model_field: str,
        schema: dict,
        system: str,
        build_user: Callable[[dict], str],
        max_tokens: int,
        require_nontrivial: bool,
    ) -> dict:
        settings: Settings = load_settings(self._conn)
        ai = settings.ai
        node, tab = self._node_for_ai(node_id)

        try:
            gate.check_feature(ai, feature_flag, tab_policy=tab["ai_policy"])
            text = gate.check_text(node["text"], require_nontrivial=require_nontrivial)
        except gate.GateRefusal as refusal:
            raise AIError(refusal.code, refusal.message) from None

        key = get_secret(self._conn, "anthropic_api_key")
        if not key:
            raise AIError("no_key", "Add your Claude API key in Settings first.")

        model = getattr(ai, model_field)
        try:
            price_of(model)
        except UnknownModelError:
            raise AIError(
                "bad_model", "That model has no known price, so it cannot be used."
            ) from None

        node_for_prompt = {**node, "text": text}
        user = build_user(node_for_prompt)
        reserved = worst_case_usd(model, _estimate_tokens(system, user), max_tokens)
        if self.month_spend() + reserved > ai.monthly_cap_usd:
            raise AIError(
                "cap_reached",
                f"This would go over your ${ai.monthly_cap_usd:.2f} monthly AI limit. "
                "Raise the limit in Settings to continue.",
            )

        cur = self._conn.execute(
            "INSERT INTO ai_audit_log (ts, provider, model, feature, request_text, decision, "
            "cost_usd, node_id) VALUES (?, 'anthropic', ?, ?, ?, 'pending', ?, ?)",
            (_now(), model, feature, user, reserved, node_id),
        )
        return {
            "audit_id": cur.lastrowid,
            "key": key,
            "model": model,
            "system": system,
            "user": user,
            "schema": schema,
            "max_tokens": max_tokens,
            "node_id": node_id,
            "text": node["text"],
            "ai": ai,
        }

    def _settle(
        self, audit_id: int, result: StructuredResult | None, model: str, **fields: Any
    ) -> None:
        """Replace the reservation with the real cost (or zero if nothing was billed)."""
        cost = cost_usd(model, result.usage) if result else 0.0
        self._conn.execute(
            "UPDATE ai_audit_log SET cost_usd = ?, tokens_in = ?, tokens_out = ?, "
            "response_text = ?, decision = ?, note = ? WHERE id = ?",
            (
                cost,
                result.usage.input_tokens if result else None,
                result.usage.output_tokens if result else None,
                fields.get("response_text"),
                fields.get("decision", "pending"),
                fields.get("note"),
                audit_id,
            ),
        )

    def _call(self, prep: dict, *, effort: str) -> StructuredResult:
        try:
            provider = self._factory(prep["key"])
            return provider.generate_structured(
                model=prep["model"],
                system=prep["system"],
                user=prep["user"],
                schema=prep["schema"],
                max_tokens=prep["max_tokens"],
                effort=effort,  # type: ignore[arg-type]
            )
        except ProviderError:
            raise
        except Exception:
            # Never let a library error (which may quote the request) reach the UI.
            raise ProviderError("The AI request failed.", kind="error") from None

    def _fail(self, audit_id: int, model: str, err: ProviderError) -> AIError:
        # Failed calls are not billed, so release the reservation.
        with self._locked():
            self._settle(audit_id, None, model, decision="error", note=err.kind)
        return AIError(err.kind, err.message)

    # ------------------------------------------------------------------ effort and priority

    def estimate(self, node_id: str) -> dict:
        """Suggest priority and effort for one item. Stores it as a *suggestion* only."""
        schema = features.estimate_schema()  # may import the SDK: never while locked
        with self._locked():
            node, _ = self._node_for_ai(node_id)
            if node["user_priority"] is not None and node["user_effort_min"] is not None:
                # The user already decided both. Do not spend money second-guessing them.
                raise AIError("skipped", "You already set priority and effort for this item.")
            # Only this item's own text is sent: no parent, siblings or tab name.
            prep = self._prepare(
                feature_flag="effort_and_priority",
                feature="estimate",
                node_id=node_id,
                model_field="fast_model",
                schema=schema,
                system=features.ESTIMATE_SYSTEM,
                build_user=lambda n: features.estimate_user_prompt(n["text"]),
                max_tokens=ESTIMATE_MAX_TOKENS,
                require_nontrivial=True,
            )

        try:
            result = self._call(prep, effort="low")
            out = features.parse_estimate(result.data)
        except ProviderError as err:
            raise self._fail(prep["audit_id"], prep["model"], err) from None

        with self._locked():
            current, _ = self._node_for_ai(node_id) if self._exists(node_id) else (None, None)
            if current is None or current["text"] != prep["text"]:
                # Edited or deleted while we waited: the answer is about text that is gone.
                self._settle(
                    prep["audit_id"], result, prep["model"],
                    response_text=json.dumps(result.data), decision="dismissed", note="stale",
                )  # fmt: skip
                raise AIError(
                    "stale",
                    "The item changed while the AI was thinking, so the answer was dropped.",
                )

            hidden = out.confidence < prep["ai"].min_confidence
            self._settle(
                prep["audit_id"], result, prep["model"],
                response_text=out.model_dump_json(),
                decision="dismissed" if hidden else "pending",
                note="low_confidence" if hidden else None,
            )  # fmt: skip
            if hidden:
                return {"shown": False, "reason": "low_confidence", "audit_id": prep["audit_id"]}

            self._ai_outline.set_ai_suggestion(
                node_id,
                priority=out.priority,
                effort_min=out.effort_minutes,
                confidence=out.confidence,
                rationale=out.rationale,
                audit_id=prep["audit_id"],
            )
            return {"shown": True, "audit_id": prep["audit_id"]}

    def _exists(self, node_id: str) -> bool:
        return (
            self._conn.execute("SELECT 1 FROM nodes WHERE id = ?", (node_id,)).fetchone()
            is not None
        )

    def resolve_estimate(self, node_id: str, action: str) -> dict:
        """The user's decision on a suggestion: accept it into their own fields, or dismiss it."""
        if action not in ("accept", "dismiss"):
            raise AIError("invalid", "Unknown action.")
        with self._locked():
            node, _ = self._node_for_ai(node_id)
            if node["ai_status"] != "suggested":
                raise AIError("invalid", "There is no suggestion to act on.")
            audit_id = node["ai_audit_id"]
            if action == "accept":
                self._user_outline.accept_ai_suggestion(node_id)
            else:
                self._user_outline.dismiss_ai_suggestion(node_id)
            if audit_id is not None:
                self._conn.execute(
                    "UPDATE ai_audit_log SET decision = ? WHERE id = ?",
                    ("accepted" if action == "accept" else "dismissed", audit_id),
                )
        return {"resolved": action}

    # ------------------------------------------------------------------ plans

    def propose_plan(self, node_id: str) -> dict:
        """Ask for sub-steps. Nothing is written to the list; the steps come back as a preview."""
        schema = features.plan_schema()  # may import the SDK: never while locked
        with self._locked():
            prep = self._prepare(
                feature_flag="plans",
                feature="plan",
                node_id=node_id,
                model_field="plan_model",
                schema=schema,
                system=features.PLAN_SYSTEM,
                build_user=lambda n: features.plan_user_prompt(n["text"]),
                max_tokens=PLAN_MAX_TOKENS,
                require_nontrivial=True,
            )

        try:
            result = self._call(prep, effort="medium")
            out = features.parse_plan(result.data)
        except ProviderError as err:
            raise self._fail(prep["audit_id"], prep["model"], err) from None

        with self._locked():
            self._settle(
                prep["audit_id"], result, prep["model"],
                response_text=out.model_dump_json(), decision="pending",
            )  # fmt: skip
            if not self._exists(node_id):
                self._conn.execute(
                    "UPDATE ai_audit_log SET decision = 'dismissed', note = 'stale' WHERE id = ?",
                    (prep["audit_id"],),
                )
                raise AIError("stale", "The item was deleted while the AI was thinking.")
        return {
            "audit_id": prep["audit_id"],
            "source_text": prep["text"],
            "steps": [s.text for s in out.steps],
        }

    def apply_plan(self, node_id: str, audit_id: int, chosen: list[int]) -> dict:
        """Add the chosen steps as children. Steps come from the stored audit row, never from the
        caller, so the UI can only say *which* of the AI's steps to keep, not inject new text."""
        if not isinstance(chosen, list) or not all(
            isinstance(i, int) and not isinstance(i, bool) for i in chosen
        ):
            raise AIError("invalid", "Invalid selection.")
        with self._locked():
            row = self._conn.execute(
                "SELECT response_text, decision, node_id, feature FROM ai_audit_log WHERE id = ?",
                (audit_id,),
            ).fetchone()
            if row is None or row[3] != "plan" or row[2] != node_id:
                raise AIError("invalid", "That plan does not belong to this item.")
            if row[1] != "pending":
                raise AIError("invalid", "That plan was already used or dismissed.")
            try:
                steps = [s["text"] for s in json.loads(row[0])["steps"]]
            except (ValueError, KeyError, TypeError):
                raise AIError("invalid", "The stored plan is unreadable.") from None
            picks = sorted(set(chosen))
            if not picks or picks[0] < 0 or picks[-1] >= len(steps):
                raise AIError("invalid", "Choose at least one step from the plan.")

            node, _ = self._node_for_ai(node_id)
            added = self._ai_outline.add_children(
                node_id, [steps[i] for i in picks], kind=node["kind"]
            )
            self._conn.execute(
                "UPDATE ai_audit_log SET decision = ?, note = ? WHERE id = ?",
                (
                    "accepted" if len(picks) == len(steps) else "edited",
                    f"{len(picks)}/{len(steps)} steps",
                    audit_id,
                ),
            )
        return {"added": len(added)}

    def dismiss_plan(self, audit_id: int) -> dict:
        with self._locked():
            self._conn.execute(
                "UPDATE ai_audit_log SET decision = 'dismissed' WHERE id = ? AND feature = 'plan' "
                "AND decision = 'pending'",
                (audit_id,),
            )
        return {"dismissed": True}

    # ------------------------------------------------------------------ helpers for the UI

    @staticmethod
    def complexity_hint(text: str) -> bool:
        return gate.seems_complex(text)

    # ------------------------------------------------------------------ privacy

    def audit_entries(self, limit: int = 50) -> list[dict]:
        rows = self._conn.execute(
            "SELECT id, ts, provider, model, feature, tokens_in, tokens_out, cost_usd, "
            "decision, note "
            "FROM ai_audit_log ORDER BY id DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        ).fetchall()
        keys = (
            "id",
            "ts",
            "provider",
            "model",
            "feature",
            "tokens_in",
            "tokens_out",
            "cost_usd",
            "decision",
            "note",
        )
        return [dict(zip(keys, r, strict=True)) for r in rows]
