import inspect
import threading

import pytest

from todo.bridge import PUBLIC_API, Bridge
from todo.storage import open_store


@pytest.fixture
def bridge(tmp_path, memory_keyring):
    conn = open_store(tmp_path, check_same_thread=False)
    yield Bridge(conn)
    conn.close()


@pytest.fixture
def tab(bridge):
    return bridge.create_list("Inbox")["data"]["created"]


def exposed_like_pywebview(obj, base="", found=None, seen=None):
    """Mirror of webview.util.get_functions: public methods, recursing into public objects."""
    found = {} if found is None else found
    seen = set() if seen is None else seen
    if id(obj) in seen:
        return found
    seen.add(id(obj))
    for name in dir(obj):
        if name.startswith("_"):
            continue
        full = f"{base}.{name}" if base else name
        attr = getattr(obj, name)
        if inspect.ismethod(attr) or inspect.isfunction(attr):
            found[full] = True
        elif inspect.isclass(attr) or (not callable(attr) and hasattr(attr, "__module__")):
            exposed_like_pywebview(attr, full, found, seen)
    return found


def test_exposed_surface_is_exactly_the_allowlist(bridge):
    assert set(exposed_like_pywebview(bridge)) == PUBLIC_API


def test_no_public_attributes_that_hold_state(bridge):
    public = [n for n in vars(bridge) if not n.startswith("_")]
    assert public == []


# The only methods allowed to mention keys. Both are one-way: they store or delete.
KEY_METHODS = {"set_api_key", "remove_api_key"}


def test_no_secret_or_generic_methods_on_the_bridge():
    forbidden = ("secret", "key", "sql", "execute", "eval", "exec", "shell", "open", "file")
    for name in PUBLIC_API - KEY_METHODS:
        assert not any(f in name for f in forbidden), name


def test_no_method_can_read_a_key_back():
    # A read would be named get_/read_/show_/reveal_/export_... plus key or secret.
    for name in PUBLIC_API:
        if "key" in name or "secret" in name:
            assert name in KEY_METHODS, name
            assert name.startswith(("set_", "remove_")), name


def test_responses_use_the_envelope(bridge, tab):
    r = bridge.add_node(tab, "hello")
    assert r["ok"] is True
    assert r["data"]["outline"]["items"][0]["text"] == "hello"
    assert r["data"]["can_undo"] is True


def test_get_state_on_fresh_database(bridge):
    s = bridge.get_state()["data"]
    assert s["lists"] == []
    assert s["outline"] is None
    assert s["settings"]["ai"]["enabled"] is False


@pytest.mark.parametrize(
    "call",
    [
        lambda b: b.get_outline(None),
        lambda b: b.get_outline(""),
        lambda b: b.get_outline("x" * 500),
        lambda b: b.get_outline(123),
        lambda b: b.create_list(None),
        lambda b: b.create_list(["a"]),
        lambda b: b.add_node("x", kind="heading"),
        lambda b: b.set_done("x", "yes"),
        lambda b: b.move_sibling("x", 5),
        lambda b: b.update_node("x", "not a dict"),
        lambda b: b.save_settings([]),
        lambda b: b.move_list("x", at="middle"),
    ],
)
def test_malformed_requests_return_errors_not_exceptions(bridge, call):
    r = call(bridge)
    assert r["ok"] is False
    assert isinstance(r["error"], str) and r["error"]


def test_domain_errors_are_reported_cleanly(bridge, tab):
    first = bridge.add_node(tab, "a")["data"]["created"]
    r = bridge.indent(first)
    assert r == {"ok": False, "error": "There is nothing above to nest this under."}


def test_validation_errors_do_not_echo_input(bridge, tab):
    n = bridge.add_node(tab, "a")["data"]["created"]
    secret_like = "sk-ant-SECRETVALUE"
    r = bridge.update_node(n, {"user_due": secret_like})
    assert r["ok"] is False
    assert secret_like not in r["error"]


def test_unexpected_errors_are_generic_and_leak_nothing(bridge, tab, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("database at C:/Users/me/secret.db contains task 'fire the CEO'")

    monkeypatch.setattr(bridge._outline, "add_node", boom)
    r = bridge.add_node(tab, "x")
    assert r["ok"] is False
    assert "secret.db" not in r["error"] and "CEO" not in r["error"]


def test_unknown_patch_fields_rejected(bridge, tab):
    n = bridge.add_node(tab, "a")["data"]["created"]
    for bad in ({"done": True}, {"id": "other"}, {"ai_status": "accepted"}, {"list_id": "q"}):
        assert bridge.update_node(n, bad)["ok"] is False


def test_full_keyboard_flow(bridge, tab):
    a = bridge.add_node(tab, "a")["data"]["created"]
    b = bridge.add_node(tab, "b", after_id=a)["data"]["created"]
    r = bridge.indent(b)["data"]["outline"]["items"]
    assert [(i["text"], i["depth"]) for i in r] == [("a", 0), ("b", 1)]
    r = bridge.outdent(b)["data"]["outline"]["items"]
    assert [(i["text"], i["depth"]) for i in r] == [("a", 0), ("b", 0)]
    r = bridge.set_done(a, True, cascade=True)["data"]["outline"]["items"]
    assert r[0]["done"] == 1


def test_undo_returns_the_tab_where_the_change_happened(bridge):
    t1 = bridge.create_list("A")["data"]["created"]
    t2 = bridge.create_list("B")["data"]["created"]
    bridge.add_node(t1, "in A")
    # user is now looking at tab B and presses undo
    r = bridge.undo(current_list_id=t2)["data"]
    assert r["changed"] is True
    assert r["outline"]["list"]["id"] == t1
    assert r["outline"]["items"] == []


def test_undo_when_empty_keeps_current_tab(bridge, tab):
    r = bridge.undo(current_list_id=tab)["data"]
    # creating the tab is itself an undoable step; undo it, then it has nothing left
    r = bridge.undo(current_list_id=tab)["data"]
    assert r["changed"] is False


def test_save_settings_validates_and_persists(bridge):
    s = bridge.get_state()["data"]["settings"]
    s["appearance"]["theme"] = "dark"
    assert bridge.save_settings(s)["data"]["settings"]["appearance"]["theme"] == "dark"
    assert bridge.get_state()["data"]["settings"]["appearance"]["theme"] == "dark"
    s["appearance"]["accent"] = "javascript:alert(1)"
    assert bridge.save_settings(s)["ok"] is False
    assert bridge.get_state()["data"]["settings"]["appearance"]["accent"] != "javascript:alert(1)"


def test_concurrent_calls_are_serialised(bridge, tab):
    errors = []

    def worker(n):
        for i in range(20):
            r = bridge.add_node(tab, f"{n}-{i}")
            if not r["ok"]:
                errors.append(r)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(bridge.get_outline(tab)["data"]["outline"]["items"]) == 120
