# tasktree

A desktop todo app for one user. It is an outliner (tabs, nested checkboxes and bullets) with an optional AI layer for suggestions, effort and priority estimates, and plans for complex tasks.

> **Status: phases 1 to 3 are built.** The app runs as a desktop window with tabs, nested checkbox and bullet lists, keyboard editing, undo and redo, and a settings panel, all stored in an encrypted database. Phase 3 adds the first AI features (effort and priority estimates, plans for complex tasks) using Claude, off by default. **They have never run against the real Claude API**: all AI tests use a mock, so try it with a small spend cap first (see [AI v1 (phase 3)](#ai-v1-phase-3)). Phases 4 onward are still design. Items marked **(unverified)** are assumptions to check before relying on them.

## Run it

```powershell
uv sync                                  # install locked Python dependencies
cd frontend; npm ci; npm run build; cd ..  # build the interface once (and after UI changes)
uv run tasktree                          # start the app (no console window)
```

`uv run python -m todo` also works and keeps a console open, which is useful for seeing errors.

The app database lives in your user data folder (`%LOCALAPPDATA%\tasktree\tasktree.db`) and its key in Windows Credential Manager under the name `tasktree`. Run `npm run dev` in `frontend` to rebuild on every save.

## Develop

```powershell
uv run pytest                            # tests (uses a fake keyring, never your real one)
uv run pytest -m credential_manager      # one extra test against the real Windows Credential Manager
uv run ruff check .; uv run ruff format --check .
uv run pip-audit
cd frontend; npm run check; npm audit    # type-check the UI; audit its dependencies
```

### Keyboard

| Keys | Action |
|---|---|
| `Enter` | New item below. On an empty nested item, un-nests instead. |
| `Tab` / `Shift+Tab` | Nest under the item above / un-nest |
| `Shift+Enter` | New nested item |
| `Ctrl+Enter` | Complete (a parent also completes its checkbox children) |
| `Alt+↑` / `Alt+↓` | Move item up or down among its siblings |
| `Ctrl+.` | Collapse or expand children |
| `Ctrl+Shift+B` | Switch between checkbox and bullet |
| `Backspace` on an empty item | Delete it (not if it has children) |
| `Ctrl+Backspace` | Delete an item and everything nested in it |
| `Ctrl+Z` / `Ctrl+Shift+Z` | Undo / redo |
| `Ctrl+1`…`9`, `Ctrl+Tab` | Switch tabs |

Typing `- ` or `[] ` at the start of an item turns it into a bullet or a checkbox.

## Goals

| Goal | How it is met |
|---|---|
| Simple and easy to look at | Optional structure, a restrained UI, and AI that stays quiet unless it is useful |
| Customizable | Design tokens (CSS variables) for theme, density, font and accent. Remappable keybindings. |
| Intuitive | Keyboard-first outliner: Enter adds an item, Tab and Shift+Tab nest and un-nest |
| AI-enhanced, not AI-dependent | Every AI feature is opt-in and the app is fully usable with AI off |
| Scalable | Tree data model with fractional ordering, a provider interface for AI, and source fields for integrations |
| Security-first | See [Security](#security) |

## Decisions

| Question | Decision |
|---|---|
| User | One individual |
| Platform | Desktop app first (Windows 11) |
| Distribution | Standalone app. Google and Slack integrations come later. |
| AI scope | Scales with task complexity. Trivial tasks never trigger an AI call. |
| Config and secrets storage | One encrypted database (SQLCipher), whole file encrypted |
| Unlock mode | Bound to the Windows login. No prompt at launch. |
| Language | Python for all core logic, since it is the language the owner knows |

## Stack

| Layer | Choice | Reason |
|---|---|---|
| Core logic | Python 3.12 | Database, AI, integrations and security all live here |
| Window | pywebview (WebView2) | Native window without bundling a browser |
| UI | Svelte, TypeScript, Vite | Nested, keyboard-driven editors and theming are much easier in web tech than in Qt |
| Database | SQLite with SQLCipher | Whole-file encryption |
| Validation | Pydantic | Schemas for settings, UI calls and AI responses |
| Tooling | uv, ruff, pytest, pip-audit | Locked dependencies, linting, tests, vulnerability scans |
| Packaging | PyInstaller | A single Windows distributable |

PySide6 (all Python, no JavaScript) is the fallback if the web UI becomes a burden. The cost is more work on theming and the outliner editor.

## Minimum features

- **Tabs** to section lists. They can be renamed, reordered by drag, and given a colour or icon. `Ctrl+1..9` jumps between them. Tabs are archived, not deleted.
- **Checkbox and bullet items**, convertible at any time. Typing `[] ` or `- ` converts a row.
- **Nesting** of both kinds, with collapse and expand.
- **Enter adds an item.** Tab indents, Shift+Tab outdents, Enter on an empty row outdents, and `Ctrl+Enter` toggles done.
- **Persistent settings**, saved in the encrypted database and versioned for migration.

## Foundation (phase 1)

### Data model

Tabs, checkboxes, bullets and nesting are one structure: a tree of nodes.

```ts
type Node = {
  id: string
  listId: string            // the tab
  parentId: string | null   // nesting
  order: string             // fractional index, so reordering never rewrites siblings
  kind: 'check' | 'bullet'
  text: string
  done: boolean
  user: { priority?: 1|2|3|4; effort?: number; due?: string }
  ai?: {
    priority?: 1|2|3|4; effort?: number
    confidence: number; rationale: string
    status: 'suggested' | 'accepted' | 'dismissed'
  }
  source?: { type: 'slack'|'gmail'|'gcal'|'manual'; externalId: string }
  createdAt: string; updatedAt: string
}
```

- **User and AI values are separate fields.** The user's value always wins. AI values are shown as suggestions, and accepting or overriding them is recorded.
- **`source`** lets Google and Slack integrations be added without a schema change.
- **Fractional ordering and per-node timestamps** leave the door open for sync later.

### Operation log

Every change, whether made by the user or accepted from the AI, is recorded as an operation. This provides undo, a record of what the AI changed, and a safe base for any future agent.

### Settings

Settings are Pydantic models stored in the database, with a `schema_version` and numbered migrations. Settings cover appearance tokens, keybindings, AI enablement (global, per feature and per tab), provider choice, spend cap and integration toggles. API keys are not settings. They are kept in the `secrets` table.

### Storage and key management

```
Windows Credential Manager (DPAPI, bound to the Windows login)
   └─ one random 256-bit master key (the only secret outside the database)
            │ unlocks
            ▼
SQLCipher database
   ├─ lists, nodes
   ├─ settings
   ├─ secrets          (API keys, OAuth tokens)
   ├─ operation_log
   └─ ai_audit_log
```

- The master key is generated on first run. The user never sees or types it.
- If the database is copied to another machine or account, it cannot be opened.
- **Verified:** the `sqlcipher3` wheel (0.6.5, SQLCipher 4.20.0) installs on Windows with Python 3.12. A test confirms the file on disk has no SQLite header, contains no plaintext, opens with the right key and is rejected with a wrong one. The AES-GCM fallback is not needed.
- If the database exists but its key is missing from Credential Manager (for example a restored Windows profile), the app stops with an explanation and does not touch the file. It never creates a replacement key over an existing database.
- A passphrase unlock mode (Argon2id-derived key) is a possible later setting. It is not part of the first build.

### Project layout

```
claude_todo/
├─ backend/todo/
│  ├─ app.py            # pywebview entry, registers the bridge
│  ├─ bridge.py         # the only surface the UI can call
│  ├─ domain/           # Node, List, operations, complexity gate
│  ├─ storage/          # db.py, migrations/, keystore.py, secrets.py
│  ├─ settings/         # Pydantic models, defaults, versioning
│  ├─ ai/               # built: provider.py, claude.py, gate.py, features.py,
│  │                    #   pricing.py, service.py.  Later: gemini.py, openai.py, custom.py
│  └─ integrations/     # google/, slack/ (empty until later)
├─ frontend/            # Svelte app, tokens.css, outliner components
├─ tests/
├─ SECURITY.md
└─ README.md
```

### Phase 1 deliverables

All done. Code is in `backend/todo/`, tests in `tests/`.

1. [x] Project skeleton with locked dependencies (`pyproject.toml`, `uv.lock`).
2. [x] Confirm SQLCipher works (see above).
3. [x] Keystore: generate the master key and store and retrieve it through Windows Credential Manager (`storage/keystore.py`).
4. [x] Encrypted database with transactional migrations (`storage/db.py`, `storage/migrations/`).
5. [x] Settings models with strict validation, defaults and a migration hook (`settings/`).
6. [x] Write-only secrets API with masked output (`storage/secrets.py`).
7. [x] `SECURITY.md` with the threat model and its limits.
8. [x] Tests covering key generation, wrong-key and missing-key cases, encryption on disk, migration rollback, settings fallback and secret masking.

## Core UI (phase 2)

Built and tested. Code is in `backend/todo/domain/`, `backend/todo/bridge.py`, `backend/todo/app.py` and `frontend/`.

- **Outline operations** (`domain/outline.py`): create, rename, colour, reorder and archive tabs; add, edit, nest, move, complete and delete items. Items nest up to 12 levels. Every change is one database transaction.
- **Undo and redo** for every change, including tab changes. Each change stores a before and after copy of the rows it touched in `operation_log`, so undo and redo are the same mechanism for any actor (`user` now, `ai` and `integration` later). Rapid edits to one item's text within 5 seconds are one undo step. A change made after an undo discards the redo history but keeps its log rows. Collapsing is view state and is not undoable.
- **Ordering** (`domain/ordering.py`): fractional keys, so moving an item rewrites only that item.
- **Bridge** (`bridge.py`): the only thing the UI can call. A test runs the same discovery pywebview uses and checks that exactly the allowlisted methods are exposed (17 after phase 2, 27 after phase 3), with no public state.
- **UI**: Svelte, built to a single classic script and loaded by `file://` URL. All colours, density and fonts come from CSS variables, so the theme, accent colour, density, font and text size in Settings are live and saved.

### Known gaps and decisions

- **Keybindings are fixed.** The settings model already stores remappable chords for the main actions, but the UI only displays them. Remapping is not built.
- **Items cannot yet be moved between tabs**, and there is no drag-and-drop for items (tabs can be dragged). Use `Alt+↑/↓`, Tab and Shift+Tab.
- **Priority, effort and due date** exist in the data model and show as chips, but there is no UI to set them yet. They matter first for the AI features.
- **Archived tabs** are restored from Settings.
- **Virtualised rendering** for very long lists is not built. The tree query handles thousands of items, but the UI renders every visible row.
- **No installer yet.** It runs from source.
- **Not tested on a high-DPI or screen reader setup.** Tab and row roles are in place, but accessibility has not been properly reviewed.

### How it was checked

After phase 2, 176 automated tests passed (storage, key handling, ordering, every outline operation including undo of each, the bridge, and guards on the UI's security rules). Phase 3 brings the total to 299, adding the gate, the Claude adapter against a mock transport, and the AI service (cap, concurrency, stale results, audit). Several concurrency and security tests were checked by deliberately breaking the code to confirm the test fails. The phase 2 interface was driven in a real WebView window by a script that typed, nested, completed, undid and redid items, switched theme and added a tab. It saw no Content-Security-Policy violations, no listening network port, markup in item text stayed plain text, and the database file on disk was encrypted. That window script is not part of the repository, so UI behaviour is not covered by the automated suite.

## AI features

All AI features are off until the user enables AI and adds a provider key.

### Features

| Feature | Status | Behaviour | Model tier |
|---|---|---|---|
| **Automatic effort and priority** | Built (phase 3) | A button on an item asks for effort, priority, a confidence score and a one-line rationale, shown as a chip. Nothing is shown below the confidence threshold (default 0.6). | Small, fast |
| **Plan for a complex task** | Built (phase 3) | A button appears on tasks the complexity check flags. It returns nested sub-items as a preview. The user can accept all, accept some, or dismiss. | Stronger |
| **Todo suggestions** | Phase 4 | Ghost text after the last item, accepted with Tab, plus an optional "you may be missing…" row. Runs when typing pauses, not on each keystroke. | Small, fast |
| **Learning from corrections** | Phase 4 | Accepted and overridden values are stored locally and included as examples in later prompts. No fine-tuning. | n/a |

The setting for suggestions exists but does nothing yet.

### Gate

The gate runs before any call, in this order, so a refused call has cost nothing and sent nothing:

1. AI is switched on, and so is this feature. Otherwise stop.
2. The tab is not marked "Never send to AI". Otherwise stop.
3. The text is worth a call. Very short, plain text ("Buy milk") never reaches a model.
4. The text does not look like a pasted secret (API keys, tokens, private keys, long opaque strings, `password: ...`). It errs towards refusing.
5. The monthly cap has room for the worst case of this call. Otherwise stop.

Whether a task is "complex" (offer a plan) is a separate, local, free check based on length and planning verbs. It never triggers a call. The user always asks.

### AI v1 (phase 3)

Built and tested against a mock transport. Code is in `backend/todo/ai/`, the UI in `frontend/src/components/` (`SettingsPanel`, `PlanDialog`, `Outliner`, `Row`).

**Set up:** Settings → AI → tick the consent box (it says the item's text is sent to Anthropic), paste a Claude API key, and switch AI on. The key is write-only: the field is cleared on submit and the app only shows a masked hint afterwards. Models can be chosen among Haiku, Sonnet and Opus 5.5 (defaults: Haiku for estimates, Opus for plans). The monthly cap defaults to $5.

**What is sent.** Only the text of the one item. Not its parent, siblings, tab name or other tabs. The text is wrapped in a `<task>` element, with any tag-like text escaped, and the system prompt says to treat it as data, not instructions.

**What comes back is untrusted.** It is requested as structured JSON, then validated again locally. Markup and control characters are stripped and lengths are capped. Nothing is applied until you accept. The steps added by a plan come from the saved audit row, and the UI only sends the numbers of the steps you ticked, so the UI cannot inject text.

**Spend cap.** Before each call the worst-case cost is reserved against the month's total in the audit log, so overlapping calls cannot overshoot the cap together. The real cost replaces the reservation afterwards. A model missing from the price table is refused rather than assumed free.

**Audit log.** Every call that is actually made writes a row: time, provider, model, feature, the exact text sent, the reply, token counts, cost, the decision (`pending`, `accepted`, `edited`, `dismissed` or `error`) and a note. A call the gate refuses writes nothing, because nothing was sent. The text and replies are kept (in the encrypted database) because applying a plan reads its steps from the saved reply. Settings lists recent entries with only the metadata, not the text. There is no way to clear the log from the UI yet.

**Concurrency.** Network calls are made without holding the database lock, so typing is never blocked while a request is in flight. If the item was edited, moved or deleted while waiting, the result is discarded.

**Undo.** Accepting an estimate or a plan is one undoable operation recorded with actor `ai`. Editing an item's text clears any estimate shown for it.

**Failure.** If a call fails, the app shows a short message and carries on as if AI were off. A failed call is not retried automatically.

Not built: suggestions (ghost text), learning from corrections, response caching, other providers, and fallbacks when a model is unavailable.

### Request flow

```
click ─► gate ─► feature (prompt + JSON schema) ─► Claude adapter ─► api.anthropic.com
                                                                         │
              proposal ◄── local validation and cleaning ◄───────────────┘
                  │
 user accepts / dismisses ─► applied as an undoable operation, audit row updated
```

### Provider interface

Features call one interface and never know which vendor they are using (`ai/provider.py`):

```python
class AIProvider(Protocol):
    def generate_structured(
        self, *, model: str, system: str, user: str,
        schema: dict[str, Any], max_tokens: int, effort: Effort = "low",
    ) -> StructuredResult: ...
```

| Provider | Phase | Notes |
|---|---|---|
| Claude | 3 (built) | First adapter. Key entered in settings. Requests carry no tools, so the model has nothing it could call. |
| Gemini | 4 | Another adapter, with no change to features |
| OpenAI | 4 | Another adapter, with no change to features |
| ICA / custom | Reserved | Interface slot and `custom.py` stub only. **Not implemented.** Its documentation is mostly private, so no API is assumed. |

### AI safety rules

- **AI output is untrusted.** It is validated against a schema, shown as a proposal, and applied only after the user accepts. It never executes anything. *(Built.)*
- **Data minimization.** A request contains only the text of one item, not the whole list. A tab can be marked "never send to AI", and text that looks like a secret is never sent. *(Built.)*
- **Egress allowlist.** The Claude adapter can reach only `api.anthropic.com` over HTTPS on port 443, follows no redirects, and ignores `ANTHROPIC_*` environment variables. Other hosts are added with their adapters. *(Built for Claude.)*
- **Audit log.** Every call made records the provider, model, feature, what was sent and returned, token counts, cost and the user's decision, in the encrypted database. *(Built.)*
- **Spend controls.** Monthly cap with a worst-case reservation per call. A running total is in Settings. Response caching is not built.
- **Graceful failure.** If a call fails or the app is offline, the UI shows a short message and otherwise behaves as if AI were off. *(Built.)*

## Reach features

### Google and Slack (phase 4)

- **Google:** OAuth with PKCE on a loopback redirect, with minimal scopes. Calendar read-only comes first, so effort estimates can feed scheduling. Tokens are stored in the encrypted database.
- **Slack:** Socket Mode, so no public endpoint is needed. A message shortcut such as "Add to todo" creates a task.
- Both are sources that create nodes with `source` set. Which side wins on a conflict is decided when each integration is built.
- Slack and Gmail content is written by other people. It is untrusted and gets the same treatment as AI output.

### Computer-use agent (phase 5, far reach)

Feasible as a supervised prototype and not as unattended automation. **(unverified)** This is based on general knowledge of the computer-use tool, which changes quickly, so check the current documentation before committing to it.

- Slow and token-heavy, because each step involves a screenshot.
- Reliable on short, well-defined tasks and less so on long ones.
- Vulnerable to prompt injection from what appears on screen. It must run in a sandbox or VM, never on the real desktop with logged-in sessions.

Use the cheapest reliable method for each task:

1. Direct APIs and MCP connectors (Gmail, Calendar, Slack).
2. Scripted browser automation for known sites.
3. Full computer use, only for the long tail.

Every approach needs human approval before each side-effecting step, an audit log, and a stop button. The data model reserves an optional `agent: { eligible, status, log }` field and nothing else is built until phase 5.

## Security

### Threat model

In rough order of likelihood:

1. Prompt injection through AI and integration content.
2. Leaked API keys.
3. Stolen files or backups.
4. XSS in the UI.
5. Supply-chain attacks.

### Controls

**Secrets**
- API keys are write-only from the UI. After entry, the UI sees only a masked form such as `sk-…••••1a2b`.
- All provider calls are made by Python, so keys never exist in JavaScript.
- Keys are never logged and error messages are scrubbed. Exports and backups exclude the `secrets` table by default.

**UI and process boundary**
- No localhost server. The UI talks to Python through pywebview's in-process bridge, so no port is open. If HTTP is ever needed, it will use a random port and a per-session token.
- The WebView loads only bundled files, under a strict Content-Security-Policy (no remote scripts, no `eval`).
- Task text is always rendered as text, never as HTML.
- Every bridge method has a validated input and a single narrow purpose. There is no generic "run this" call.

**Integrations and agents**
- No component may combine private data, untrusted content and a way to send data out without a human approval step.

**Supply chain and distribution**
- Dependencies are few and pinned with hashes. `pip-audit` and `npm audit` are run by hand for now (there is no CI yet).
- Releases are code-signed once the app is distributed.

**Resilience**
- Versioned migrations, transactional writes and encrypted backups.

### What this does not protect against

Windows-login-bound encryption protects against stolen files, backups, synced folders and other users on the machine. It does **not** protect against malware running as the logged-in user, or someone using an unlocked session. `SECURITY.md` will state this plainly.

## Roadmap

| Phase | Scope |
|---|---|
| 1. Foundation | Skeleton, keystore, encrypted DB, settings and migrations, write-only secrets, `SECURITY.md` |
| 2. Core UI | Tabs, outliner with nesting and keyboard model, theme tokens, undo |
| 3. AI v1 (built) | Provider interface, Claude adapter, key entry, gate, effort and priority chips, plan proposals, audit log, spend cap |
| 4. AI v2 and integrations | Suggestions, learning from corrections, response caching, Gemini and OpenAI adapters, Google Calendar, Slack |
| 5. Agents | MCP connectors, then a sandboxed computer-use experiment |

## Open items

- Decide how ICA will be integrated once its documentation is available.
- **Run the AI features against the real API once, with a small cap.** Nothing in phase 3 has touched the live service. The structured-output request shape, the model names and the price table (`ai/pricing.py`, copied 2026-11-03) are unverified against it. A stale price table fails safe for unknown models but could mis-state costs for known ones.
- **Look at the phase 3 UI in a real window.** The phase 3 interface passes type checks, builds and its source-level security tests, but unlike phase 2 it was not driven in a live WebView window.
- Tune the complexity check and the secret patterns against real task lists.
- Decide the conflict rule for each integration when it is built.
