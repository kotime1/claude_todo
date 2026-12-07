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


# ---------------------------------------------------------------- AI privacy rules in the UI

SETTINGS = (SRC / "components" / "SettingsPanel.svelte").read_text(encoding="utf-8")
API_TS = (SRC / "lib" / "api.ts").read_text(encoding="utf-8")
OUTLINER = (SRC / "components" / "Outliner.svelte").read_text(encoding="utf-8")


def test_api_key_field_is_a_password_input_and_is_cleared_on_submit():
    assert 'type="password"' in SETTINGS
    assert 'autocomplete="off"' in SETTINGS
    # The field is emptied before the request is awaited, so the key does not linger in the page.
    body = SETTINGS[SETTINGS.index("async function saveKey") :]
    assert body.index("keyInput = ''") < body.index("await api.setApiKey")


def test_ui_has_no_way_to_read_the_key_back():
    # The only key-related calls are set and remove; status exposes a masked hint, never a value.
    key_calls = re.findall(r"call<[^>]*>\('([a-z_]*key[a-z_]*)'", API_TS)
    assert sorted(key_calls) == ["remove_api_key", "set_api_key"]
    assert "get_api_key" not in API_TS and "reveal" not in API_TS.lower()


def test_enabling_ai_requires_an_explicit_consent_checkbox():
    assert "consent" in SETTINGS
    assert "will be sent to Anthropic" in SETTINGS
    # The enable switch is disabled until consent is ticked.
    assert "disabled={!draft.ai.enabled && !consent}" in SETTINGS


def test_ai_actions_are_only_started_by_a_click_never_automatically():
    # Every network-backed AI call in the outliner is inside a function started from a handler.
    for fn in ("estimate", "startPlan", "applyPlan", "resolve"):
        assert f"async function {fn}" in OUTLINER
    # The only AI call made by an effect is the local, free complexity check (no network).
    expensive = re.compile(r"\.(aiEstimate|aiProposePlan|aiApplyPlan|aiResolveEstimate)\(")
    cheap = re.compile(r"\.aiIsComplex\(")  # local and free; may be split across lines

    # Every effect in the UI, taken over its real extent (brace matched), may only make the
    # local check. A fixed-size window would spill into the next function and misreport.
    seen_local_check = False
    for path in SRC.rglob("*.svelte"):
        for effect in _effects(path.read_text(encoding="utf-8")):
            assert not expensive.search(effect), f"{path.name}: an effect calls a paid AI method"
            seen_local_check |= bool(cheap.search(effect))
    assert seen_local_check, "expected the complexity check effect to exist"


def _effects(text: str) -> list[str]:
    """The full source of each $effect(...) call, found by matching its parentheses."""
    out = []
    for m in re.finditer(r"\$effect\(", text):
        depth = 0
        for j in range(m.end() - 1, len(text)):
            depth += text[j] == "("
            depth -= text[j] == ")"
            if depth == 0:
                out.append(text[m.start() : j + 1])
                break
    return out


def test_effect_scanner_finds_real_extents():
    sample = (
        "$effect(() => { a(); (b()) })\nfunction x() { api.aiEstimate(1) }\n$effect(() => { c() })"
    )
    found = _effects(sample)
    assert len(found) == 2 and "aiEstimate" not in "".join(found)
    # A paid call inside an effect, however it is formatted, is reported.
    bad = "$effect(() => {\n  void api\n    .aiEstimate(id)\n})"
    assert re.search(r"\.aiEstimate\(", _effects(bad)[0])


def test_ai_text_is_rendered_as_text_only():
    plan = (SRC / "components" / "PlanDialog.svelte").read_text(encoding="utf-8")
    assert "{@html" not in plan and "innerHTML" not in plan
    assert "{step}" in plan  # interpolated as text
