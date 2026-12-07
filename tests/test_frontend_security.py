"""Guards for the UI boundary rules in SECURITY.md. They read source files, so they run
without a browser. (The real-window behaviour was checked by hand; see the README.)"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "frontend" / "index.html"
SRC = ROOT / "frontend" / "src"
APP = ROOT / "backend" / "todo" / "app.py"


def csp() -> dict[str, list[str]]:
    html = INDEX.read_text(encoding="utf-8")
    m = re.search(r'http-equiv="Content-Security-Policy"\s+content="([^"]+)"', html)
    assert m, "index.html must declare a Content-Security-Policy"
    policy = {}
    for part in m.group(1).split(";"):
        name, *values = part.split()
        policy[name] = values
    return policy


def test_csp_default_is_deny():
    assert csp()["default-src"] == ["'none'"]


def test_csp_blocks_scripts_that_are_not_bundled():
    scripts = csp()["script-src"]
    assert scripts == ["'self'"]
    assert not {"'unsafe-inline'", "'unsafe-eval'", "*", "data:", "blob:"} & set(scripts)


def test_csp_has_no_network_and_no_plugins_forms_or_base():
    p = csp()
    assert p["connect-src"] == ["'none'"]
    assert p["object-src"] == ["'none'"]
    assert p["form-action"] == ["'none'"]
    assert p["base-uri"] == ["'none'"]


def test_csp_styles_have_no_unsafe_inline():
    assert "'unsafe-inline'" not in csp()["style-src"]


def test_csp_allows_no_remote_sources_anywhere():
    for directive, values in csp().items():
        for v in values:
            assert not re.match(r"(https?:|wss?:|\*)", v), f"{directive} allows {v}"


SVELTE = list(SRC.rglob("*.svelte")) + list(SRC.rglob("*.ts"))


@pytest.mark.parametrize("path", SVELTE, ids=lambda p: p.name)
def test_no_raw_html_injection_in_ui_code(path):
    text = path.read_text(encoding="utf-8")
    assert "{@html" not in text, "{@html} would render user text as markup"
    assert ".innerHTML" not in text and ".outerHTML" not in text
    assert "insertAdjacentHTML" not in text
    assert not re.search(r"\beval\s*\(|new Function\s*\(", text)
    assert not re.search(r"\b(fetch|XMLHttpRequest|WebSocket|EventSource)\b", text)
    assert "localStorage" not in text and "sessionStorage" not in text
    assert "document.write" not in text


@pytest.mark.parametrize("path", [p for p in SVELTE if p.suffix == ".svelte"], ids=lambda p: p.name)
def test_no_static_inline_style_attributes(path):
    # CSP forbids style="..." attributes. Svelte's style: directive is applied through the
    # CSS object model and is fine, so only a literal style attribute is rejected.
    assert not re.search(r'<[a-zA-Z][^>]*\sstyle="', path.read_text(encoding="utf-8"))


def test_app_never_starts_a_local_http_server():
    src = APP.read_text(encoding="utf-8")
    assert "http_server=True" not in src
    assert "debug=True" not in src
    assert "remote_debugging" not in src.lower()
    assert "index.as_uri()" in src, "the UI must be loaded by file:// URL, not a relative path"


def test_built_index_uses_classic_scripts_for_file_urls():
    dist = ROOT / "frontend" / "dist" / "index.html"
    if not dist.exists():
        pytest.skip("frontend not built")
    html = dist.read_text(encoding="utf-8")
    assert 'type="module"' not in html
    assert "crossorigin" not in html
    assert not re.search(r'(src|href)="(https?:)?//', html)
