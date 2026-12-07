import json

import pytest

from todo.domain import NodePatch, NotFoundError, Outline, OutlineError
from todo.domain.models import MAX_DEPTH, MAX_TEXT


@pytest.fixture
def o(conn):
    return Outline(conn)


@pytest.fixture
def tab(o):
    return o.create_list("Inbox")


def texts(o, list_id):
    return [(i["text"], i["depth"]) for i in o.get_outline(list_id)["items"]]


# ---------------------------------------------------------------- tabs


def test_tabs_keep_creation_order(o):
    _ = [o.create_list(n) for n in "ABC"]
    assert [t["name"] for t in o.list_lists()] == ["A", "B", "C"]


def test_create_tab_after_a_specific_tab(o):
    a, _ = o.create_list("A"), o.create_list("B")
    o.create_list("X", after_id=a["id"])
    assert [t["name"] for t in o.list_lists()] == ["A", "X", "B"]


def test_move_tab(o):
    a, _, c = (o.create_list(n) for n in "ABC")
    o.move_list(c["id"], at="start")
    assert [t["name"] for t in o.list_lists()] == ["C", "A", "B"]
    o.move_list(c["id"], after_id=a["id"])
    assert [t["name"] for t in o.list_lists()] == ["A", "C", "B"]


@pytest.mark.parametrize("name", ["", "   ", "\n\t"])
def test_blank_tab_name_rejected(o, name):
    with pytest.raises(OutlineError):
        o.create_list(name)


def test_tab_name_control_chars_become_spaces(o):
    t = o.create_list("a\nb")
    assert t["name"] == "a b"


def test_rename_and_color(o, tab):
    t = o.update_list(tab["id"], {"name": " Work ", "color": "#AABBCC"})
    assert t["name"] == "Work"
    assert t["color"] == "#aabbcc"
    t = o.update_list(tab["id"], {"clear": ["color"]})
    assert t["color"] is None


def test_bad_color_rejected(o, tab):
    with pytest.raises(ValueError):
        o.update_list(tab["id"], {"color": "red"})


def test_unknown_patch_field_rejected(o, tab):
    with pytest.raises(ValueError):
        o.update_list(tab["id"], {"id": "hijack"})
    with pytest.raises(ValueError):
        o.update_list(tab["id"], {"order_key": "a"})


def test_archive_hides_tab_but_last_open_tab_cannot_be_archived(o):
    a, b = o.create_list("A"), o.create_list("B")
    o.update_list(a["id"], {"archived": True})
    assert [t["name"] for t in o.list_lists()] == ["B"]
    assert len(o.list_lists(include_archived=True)) == 2
    with pytest.raises(OutlineError, match="at least one"):
        o.update_list(b["id"], {"archived": True})


def test_missing_tab(o):
    with pytest.raises(NotFoundError):
        o.get_outline("nope")
    with pytest.raises(NotFoundError):
        o.add_node("nope", "x")


# ---------------------------------------------------------------- items


def test_add_items_in_order(o, tab):
    for t in ("one", "two", "three"):
        o.add_node(tab["id"], t)
    assert texts(o, tab["id"]) == [("one", 0), ("two", 0), ("three", 0)]


def test_enter_adds_sibling_after_current(o, tab):
    a = o.add_node(tab["id"], "a")
    o.add_node(tab["id"], "c")
    o.add_node(tab["id"], "b", after_id=a["id"])
    assert [t for t, _ in texts(o, tab["id"])] == ["a", "b", "c"]


def test_nesting_and_display_order(o, tab):
    a = o.add_node(tab["id"], "a")
    o.add_node(tab["id"], "a1", parent_id=a["id"])
    a2 = o.add_node(tab["id"], "a2", parent_id=a["id"])
    o.add_node(tab["id"], "a2x", parent_id=a2["id"])
    o.add_node(tab["id"], "b")
    assert texts(o, tab["id"]) == [("a", 0), ("a1", 1), ("a2", 1), ("a2x", 2), ("b", 0)]
    items = {i["text"]: i for i in o.get_outline(tab["id"])["items"]}
    assert items["a"]["has_children"] == 1
    assert items["b"]["has_children"] == 0


def test_bullet_and_check_kinds_nest_together(o, tab):
    a = o.add_node(tab["id"], "task", kind="check")
    b = o.add_node(tab["id"], "note", kind="bullet", parent_id=a["id"])
    assert b["kind"] == "bullet"
    assert b["parent_id"] == a["id"]


def test_invalid_kind_rejected(o, tab):
    with pytest.raises(OutlineError):
        o.add_node(tab["id"], "x", kind="heading")  # type: ignore[arg-type]


def test_text_is_cleaned_and_limited(o, tab):
    n = o.add_node(tab["id"], "line1\nline2\x00")
    assert n["text"] == "line1 line2 "
    with pytest.raises(ValueError):
        o.add_node(tab["id"], "x" * (MAX_TEXT + 1))


def test_markup_is_stored_verbatim_not_interpreted(o, tab):
    payload = "<img src=x onerror=alert(1)>"
    assert o.add_node(tab["id"], payload)["text"] == payload


def test_cannot_nest_under_item_from_another_tab(o):
    a, b = o.create_list("A"), o.create_list("B")
    parent = o.add_node(a["id"], "p")
    with pytest.raises(OutlineError, match="different tab"):
        o.add_node(b["id"], "child", parent_id=parent["id"])


def test_depth_limit_on_add(o, tab):
    parent = None
    for i in range(MAX_DEPTH):
        parent = o.add_node(tab["id"], f"d{i}", parent_id=parent["id"] if parent else None)
    with pytest.raises(OutlineError, match="at most"):
        o.add_node(tab["id"], "too deep", parent_id=parent["id"])


def test_adding_a_child_expands_a_collapsed_parent(o, tab):
    p = o.add_node(tab["id"], "p")
    o.set_collapsed(p["id"], True)
    o.add_node(tab["id"], "c", parent_id=p["id"])
    assert o.get_outline(tab["id"])["items"][0]["collapsed"] == 0


def test_update_text_kind_and_fields(o, tab):
    n = o.add_node(tab["id"], "x")
    n = o.update_node(n["id"], {"text": "y", "user_priority": 2, "user_due": "2026-12-31"})
    assert (n["text"], n["user_priority"], n["user_due"]) == ("y", 2, "2026-12-31")
    n = o.update_node(n["id"], {"clear": ["user_priority", "user_due"]})
    assert n["user_priority"] is None and n["user_due"] is None


@pytest.mark.parametrize(
    "patch",
    [
        {"user_priority": 9},
        {"user_due": "tomorrow"},
        {"user_effort_min": -5},
        {"done": True},
        {"list_id": "other"},
        {"ai_priority": 1},
    ],
)
def test_bad_or_forbidden_patches_rejected(o, tab, patch):
    n = o.add_node(tab["id"], "x")
    with pytest.raises(ValueError):
        o.update_node(n["id"], patch)


def test_user_cannot_write_ai_fields_through_patch(o, tab):
    n = o.add_node(tab["id"], "x")
    with pytest.raises(ValueError):
        NodePatch.model_validate({"ai_status": "accepted"})
    assert o.update_node(n["id"], {"text": "x"})["ai_status"] is None


def test_set_done_and_converting_to_bullet_clears_done(o, tab):
    n = o.add_node(tab["id"], "x")
    assert o.set_done(n["id"], True)["done"] == 1
    assert o.update_node(n["id"], {"kind": "bullet"})["done"] == 0


def test_bullets_cannot_be_completed(o, tab):
    n = o.add_node(tab["id"], "x", kind="bullet")
    with pytest.raises(OutlineError, match="checkbox"):
        o.set_done(n["id"], True)


def test_cascade_completes_children_but_skips_bullets(o, tab):
    p = o.add_node(tab["id"], "p")
    o.add_node(tab["id"], "c", parent_id=p["id"])
    o.add_node(tab["id"], "b", kind="bullet", parent_id=p["id"])
    o.set_done(p["id"], True, cascade=True)
    rows = {i["text"]: i for i in o.get_outline(tab["id"])["items"]}
    assert rows["p"]["done"] == rows["c"]["done"] == 1
    assert rows["b"]["done"] == 0
    o.set_done(p["id"], False)  # without cascade
    rows = {i["text"]: i for i in o.get_outline(tab["id"])["items"]}
    assert rows["c"]["done"] == 1


def test_delete_removes_subtree(o, tab):
    p = o.add_node(tab["id"], "p")
    c = o.add_node(tab["id"], "c", parent_id=p["id"])
    o.add_node(tab["id"], "g", parent_id=c["id"])
    o.add_node(tab["id"], "keep")
    assert len(o.delete_node(p["id"])) == 3
    assert texts(o, tab["id"]) == [("keep", 0)]
    with pytest.raises(NotFoundError):
        o.delete_node(p["id"])


# ---------------------------------------------------------------- Tab / Shift+Tab / moves


def test_indent_nests_under_previous_sibling(o, tab):
    o.add_node(tab["id"], "a")
    b = o.add_node(tab["id"], "b")
    o.indent(b["id"])
    assert texts(o, tab["id"]) == [("a", 0), ("b", 1)]


def test_indent_first_item_is_refused(o, tab):
    a = o.add_node(tab["id"], "a")
    with pytest.raises(OutlineError, match="nothing above"):
        o.indent(a["id"])


def test_indent_goes_to_end_of_new_parent(o, tab):
    a = o.add_node(tab["id"], "a")
    o.add_node(tab["id"], "a1", parent_id=a["id"])
    b = o.add_node(tab["id"], "b")
    o.indent(b["id"])
    assert texts(o, tab["id"]) == [("a", 0), ("a1", 1), ("b", 1)]


def test_outdent_lands_just_after_parent(o, tab):
    a = o.add_node(tab["id"], "a")
    a1 = o.add_node(tab["id"], "a1", parent_id=a["id"])
    o.add_node(tab["id"], "b")
    o.outdent(a1["id"])
    assert texts(o, tab["id"]) == [("a", 0), ("a1", 0), ("b", 0)]


def test_outdent_top_level_refused(o, tab):
    a = o.add_node(tab["id"], "a")
    with pytest.raises(OutlineError, match="top level"):
        o.outdent(a["id"])


def test_children_travel_with_their_parent(o, tab):
    o.add_node(tab["id"], "a")
    b = o.add_node(tab["id"], "b")
    o.add_node(tab["id"], "b1", parent_id=b["id"])
    o.indent(b["id"])
    assert texts(o, tab["id"]) == [("a", 0), ("b", 1), ("b1", 2)]


def test_indent_respects_depth_limit_including_descendants(o, tab):
    parent = None
    for i in range(MAX_DEPTH):
        parent = o.add_node(tab["id"], f"d{i}", parent_id=parent["id"] if parent else None)
    o.add_node(tab["id"], "s")
    top = o.add_node(tab["id"], "top")
    o.add_node(tab["id"], "top-child", parent_id=top["id"])
    # Nesting `top` under the deepest chain would push its child past the limit.
    with pytest.raises(OutlineError, match="at most"):
        o.move_node(top["id"], parent_id=parent["id"])


def test_cannot_move_item_into_its_own_subtree(o, tab):
    a = o.add_node(tab["id"], "a")
    a1 = o.add_node(tab["id"], "a1", parent_id=a["id"])
    with pytest.raises(OutlineError, match="inside itself"):
        o.move_node(a["id"], parent_id=a1["id"])
    with pytest.raises(OutlineError, match="inside itself"):
        o.move_node(a["id"], parent_id=a["id"])


def test_failed_move_changes_nothing(o, tab):
    a = o.add_node(tab["id"], "a")
    a1 = o.add_node(tab["id"], "a1", parent_id=a["id"])
    before = texts(o, tab["id"])
    with pytest.raises(OutlineError):
        o.move_node(a["id"], parent_id=a1["id"])
    assert texts(o, tab["id"]) == before


def test_move_sibling_up_and_down(o, tab):
    _a, _b, c = (o.add_node(tab["id"], t) for t in "abc")
    o.move_sibling(c["id"], -1)
    assert [t for t, _ in texts(o, tab["id"])] == ["a", "c", "b"]
    o.move_sibling(c["id"], -1)
    assert [t for t, _ in texts(o, tab["id"])] == ["c", "a", "b"]
    o.move_sibling(c["id"], -1)  # already first: no-op
    assert [t for t, _ in texts(o, tab["id"])] == ["c", "a", "b"]
    o.move_sibling(c["id"], 1)
    o.move_sibling(c["id"], 1)
    o.move_sibling(c["id"], 1)  # already last: no-op
    assert [t for t, _ in texts(o, tab["id"])] == ["a", "b", "c"]


def test_many_inserts_at_same_position_keep_order(o, tab):
    first = o.add_node(tab["id"], "first")
    o.add_node(tab["id"], "last")
    for i in range(60):
        o.add_node(tab["id"], f"m{i}", after_id=first["id"])
    names = [t for t, _ in texts(o, tab["id"])]
    assert names[0] == "first" and names[-1] == "last"
    assert names[1:-1] == [f"m{i}" for i in reversed(range(60))]


# ---------------------------------------------------------------- undo / redo


def test_undo_redo_add(o, tab):
    n = o.add_node(tab["id"], "x")
    assert o.undo() == [tab["id"]]
    assert texts(o, tab["id"]) == []
    assert o.redo() == [tab["id"]]
    assert texts(o, tab["id"]) == [("x", 0)]
    assert o.get_outline(tab["id"])["items"][0]["id"] == n["id"]


def test_undo_with_nothing_returns_none(o):
    assert o.undo() is None
    assert o.redo() is None
    assert not o.can_undo() and not o.can_redo()


def test_undo_delete_restores_whole_subtree_with_order(o, tab):
    p = o.add_node(tab["id"], "p")
    o.add_node(tab["id"], "c1", parent_id=p["id"])
    o.add_node(tab["id"], "c2", parent_id=p["id"])
    o.add_node(tab["id"], "after")
    before = texts(o, tab["id"])
    o.delete_node(p["id"])
    o.undo()
    assert texts(o, tab["id"]) == before


def test_undo_indent_and_outdent(o, tab):
    o.add_node(tab["id"], "a")
    b = o.add_node(tab["id"], "b")
    before = texts(o, tab["id"])
    o.indent(b["id"])
    o.undo()
    assert texts(o, tab["id"]) == before
    o.redo()
    assert texts(o, tab["id"]) == [("a", 0), ("b", 1)]


def test_new_change_discards_redo(o, tab):
    o.add_node(tab["id"], "a")
    o.add_node(tab["id"], "b")
    o.undo()
    assert o.can_redo()
    o.add_node(tab["id"], "c")
    assert not o.can_redo()
    assert [t for t, _ in texts(o, tab["id"])] == ["a", "c"]


def test_discarded_redo_stays_in_log(o, tab, conn):
    o.add_node(tab["id"], "a")
    o.undo()
    o.add_node(tab["id"], "b")
    states = [r[0] for r in conn.execute("SELECT undone FROM operation_log ORDER BY id")]
    assert 2 in states


def test_undo_tab_creation_and_rename(o):
    t = o.create_list("A")
    o.update_list(t["id"], {"name": "B"})
    o.undo()
    assert o.list_lists()[0]["name"] == "A"
    o.undo()
    assert o.list_lists() == []


def test_undo_cascade_done(o, tab):
    p = o.add_node(tab["id"], "p")
    o.add_node(tab["id"], "c", parent_id=p["id"])
    o.set_done(p["id"], True, cascade=True)
    o.undo()
    assert all(i["done"] == 0 for i in o.get_outline(tab["id"])["items"])


def test_text_edits_coalesce_into_one_undo_step(o, tab):
    n = o.add_node(tab["id"], "")
    for text in ("h", "he", "hel", "hell", "hello"):
        o.update_node(n["id"], {"text": text})
    o.undo()  # one step undoes all the typing
    assert o.get_outline(tab["id"])["items"][0]["text"] == ""
    o.redo()
    assert o.get_outline(tab["id"])["items"][0]["text"] == "hello"


def test_edits_to_different_items_do_not_coalesce(o, tab):
    a, b = o.add_node(tab["id"], "a"), o.add_node(tab["id"], "b")
    o.update_node(a["id"], {"text": "a2"})
    o.update_node(b["id"], {"text": "b2"})
    o.undo()
    assert [t for t, _ in texts(o, tab["id"])] == ["a2", "b"]


def test_ai_actor_changes_are_recorded_and_undoable(conn, tab):
    ai = Outline(conn, actor="ai")
    n = ai.add_node(tab["id"], "from ai")
    row = conn.execute("SELECT actor FROM operation_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row[0] == "ai"
    assert Outline(conn).undo() == [tab["id"]]
    assert n["id"] not in {i["id"] for i in Outline(conn).get_outline(tab["id"])["items"]}


def test_coalescing_never_merges_across_actors(conn, tab):
    user, ai = Outline(conn), Outline(conn, actor="ai")
    n = user.add_node(tab["id"], "")
    user.update_node(n["id"], {"text": "a"})
    ai.update_node(n["id"], {"text": "b"})
    assert conn.execute("SELECT count(*) FROM operation_log").fetchone()[0] == 4


def test_failed_operation_leaves_no_log_entry(o, tab, conn):
    a = o.add_node(tab["id"], "a")
    count = conn.execute("SELECT count(*) FROM operation_log").fetchone()[0]
    with pytest.raises(OutlineError):
        o.indent(a["id"])
    assert conn.execute("SELECT count(*) FROM operation_log").fetchone()[0] == count


def test_noop_update_is_not_logged(o, tab, conn):
    n = o.add_node(tab["id"], "x")
    count = conn.execute("SELECT count(*) FROM operation_log").fetchone()[0]
    o.update_node(n["id"], {"text": "x"})
    assert conn.execute("SELECT count(*) FROM operation_log").fetchone()[0] == count


def test_tampered_log_cannot_inject_sql(o, tab, conn):
    o.add_node(tab["id"], "x")
    row = conn.execute("SELECT id, payload FROM operation_log ORDER BY id DESC LIMIT 1").fetchone()
    payload = json.loads(row[1])
    _node_id, (_before, after) = next(iter(payload["nodes"].items()))
    after["text); DROP TABLE lists; --"] = "x"
    conn.execute("UPDATE operation_log SET payload = ? WHERE id = ?", (json.dumps(payload), row[0]))
    o.undo()
    # Redo applies the tampered `after` snapshot and must refuse it without side effects.
    with pytest.raises(OutlineError, match="damaged"):
        o.redo()
    assert conn.execute("SELECT count(*) FROM lists").fetchone()[0] == 1


def test_collapse_state_is_not_an_undo_step(o, tab, conn):
    p = o.add_node(tab["id"], "p")
    count = conn.execute("SELECT count(*) FROM operation_log").fetchone()[0]
    o.set_collapsed(p["id"], True)
    assert conn.execute("SELECT count(*) FROM operation_log").fetchone()[0] == count
