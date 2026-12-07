# tasktree

A desktop todo app for one user. It is an outliner (tabs, nested checkboxes and bullets) with an optional AI layer for suggestions, effort and priority estimates, and plans for complex tasks.

> **Status: phases 1 and 2 are built.** The app runs as a desktop window with tabs, nested checkbox and bullet lists, keyboard editing, undo and redo, and a settings panel, all stored in an encrypted database. There is no AI code yet: the AI settings are saved but the feature switch is disabled. Phases 3 onward are still design. Items marked **(unverified)** are assumptions to check before relying on them.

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
│  ├─ ai/               # provider.py, claude.py, gemini.py, openai.py,
│  │                    #   custom.py, features/, budget.py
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
- **Bridge** (`bridge.py`): the only thing the UI can call. A test runs the same discovery pywebview uses and checks that exactly the 17 allowlisted methods are exposed, with no public state.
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

176 automated tests pass (storage, key handling, ordering, every outline operation including undo of each, the bridge, and guards on the UI's security rules). The interface itself was driven in a real WebView window by a script that typed, nested, completed, undid and redid items, switched theme and added a tab. It saw no Content-Security-Policy violations, no listening network port, markup in item text stayed plain text, and the database file on disk was encrypted. That window script is not part of the repository, so UI behaviour is not covered by the automated suite.

## AI features

All AI features are off until the user enables AI and adds a provider key.

### Features

| Feature | Behaviour | Model tier |
|---|---|---|
| **Todo suggestions** | Ghost text after the last item, accepted with Tab, plus an optional "you may be missing…" row. Runs when typing pauses, not on each keystroke. | Small, fast |
| **Automatic effort and priority** | Runs when an item loses focus. Returns effort, priority, a confidence score and a one-line rationale. Shown as a small chip, and nothing is shown below a confidence threshold. | Small, fast |
| **Plan for a complex task** | A ✨ button appears on tasks the complexity gate flags. It generates nested sub-items as a preview. The user can accept all, accept some, or dismiss. | Stronger |
| **Learning from corrections** | Accepted and overridden values are stored locally and included as examples in later prompts. No fine-tuning. | n/a |

### Complexity gate

The gate runs before any call and keeps cost and noise down:

1. If AI is disabled globally, for the feature, or for the tab, stop.
2. If the text is short and has no vague planning verb, treat it as trivial and stop. "Buy milk" never reaches a model.
3. If the spend cap is reached, stop.
4. If an identical text hash is cached, reuse the result.
5. Otherwise make the call. Tasks flagged as complex are offered a plan.

The exact heuristics (length, verbs such as "plan", "launch", "organize") are to be tuned during phase 3.

### Request flow

```
UI event ─► complexity gate ─► feature (prompt + JSON schema) ─► provider adapter ─► model
                                                                         │
                          proposal ◄── schema validation ◄──────────────┘
                              │
              user accepts / edits / dismisses ─► applied as an undoable operation
```

### Provider interface

Features call one interface and never know which vendor they are using:

```python
class AIProvider(Protocol):
    def generate_structured(
        self, schema: type[BaseModel], prompt: str, *, tier: Tier
    ) -> BaseModel: ...
```

| Provider | Phase | Notes |
|---|---|---|
| Claude | 3 | First adapter. Key entered in settings. |
| Gemini | 4 | Another adapter, with no change to features |
| OpenAI | 4 | Another adapter, with no change to features |
| ICA / custom | Reserved | Interface slot and `custom.py` stub only. **Not implemented.** Its documentation is mostly private, so no API is assumed. |

### AI safety rules

- **AI output is untrusted.** It is validated against a schema, shown as a proposal, and applied only after the user accepts. It never executes anything.
- **Data minimization.** A request contains only the text it needs, not the whole list. A tab can be marked "never send to AI".
- **Egress allowlist.** The backend can reach only the hosts of enabled providers and integrations.
- **Audit log.** Every call records what was sent, the provider and model, what came back, the token count and the user's decision.
- **Spend controls.** Monthly cap, a visible token counter, and response caching.
- **Graceful failure.** If a call fails or the app is offline, the UI behaves as if AI were off.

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
- Dependencies are few and pinned with hashes. `pip-audit` and `npm audit` run in CI.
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
| 3. AI v1 | Provider interface, Claude adapter, key entry, complexity gate, effort and priority chips, plan proposals, audit log |
| 4. AI v2 and integrations | Suggestions, learning from corrections, spend caps, Gemini and OpenAI adapters, Google Calendar, Slack |
| 5. Agents | MCP connectors, then a sandboxed computer-use experiment |

## Open items

- Decide how ICA will be integrated once its documentation is available.
- Tune the complexity gate against real task lists.
- Decide the conflict rule for each integration when it is built.
