# Security

This describes what tasktree protects, how, and what it does not protect. It covers what is built today (phases 1 and 2: storage, secrets, and the desktop window). Items for later phases are listed under [Not built yet](#not-built-yet).

## What is protected

| Asset | Protection |
|---|---|
| Tasks, lists, settings, API keys, logs | Stored in one SQLCipher database. The whole file is encrypted, including the task text. |
| The encryption key | A random 256-bit key held in Windows Credential Manager, which is protected by DPAPI and bound to your Windows login. It is never written to a file, never shown, and never derived from anything a person typed. |
| API keys and tokens | Stored in the encrypted database. The UI-facing functions can set, delete and see a masked hint such as `sk-…••••1a2b`. Only backend code can read the real value. |

## Threats this addresses

- **Stolen or copied database file** (laptop theft, backups, cloud-synced folders, another Windows user). Without the key it is unreadable. Tests check that the file has no SQLite header and contains no plaintext task text or API key.
- **Copying the database to another machine or account.** The key stays behind in Credential Manager, so the copy cannot be opened.
- **Wrong or missing key.** A wrong key is rejected. A missing key with an existing database stops startup with an explanation. The app never creates a replacement key over existing data, and never alters the file.
- **Damaged settings.** Saved settings are validated on load. A bad row falls back to defaults so the app still starts.
- **Failed upgrades.** Each migration runs in one transaction with its version bump, so a failure changes nothing. A database from a newer app version is refused instead of being opened and possibly damaged.
- **Vulnerable dependencies.** Dependencies are locked in `uv.lock` and checked with `pip-audit`. The last run found no known vulnerabilities.

## What this does NOT protect against

Be clear about these. Windows-login-bound encryption is a deliberate trade for convenience (no password at launch).

- **Malware or any program running as you.** It can read the key from Credential Manager the same way this app does.
- **Someone using your unlocked, logged-in Windows session.** The app opens without a prompt.
- **A weak Windows login.** The key is only as protected as your Windows account.
- **Data in memory** while the app is running.
- **Text you send to an AI provider.** Once AI is built and enabled, that text leaves your device and is subject to the provider's policies. See the AI safety rules in the README.
- **Losing the key.** If Credential Manager is cleared or your Windows profile is rebuilt, the database cannot be recovered. There is no recovery key at present.

A passphrase unlock mode would cover the unlocked-session case. It is a possible later setting and is not built.

## Rules the code follows

- Secrets are write-only toward the UI. `get_secret` is for backend code and must never be registered on the UI bridge.
- Only a fixed list of secret names is accepted, so a bug cannot create stray entries.
- Keys and malformed stored values are never included in error messages or logs.
- The key is read back after it is saved, so a key that was not really stored is caught on first run instead of as lost data later.
- Database keys are validated as exactly 32 bytes of hex before they are placed in the `PRAGMA key` statement.
- Secure delete is on, so deleted rows are overwritten.
- Tests that use the key store run against a fake in-memory one. Only one test, marked `credential_manager`, uses the real store, with a throwaway entry that it removes.

## The window and the Python bridge

The interface runs in a WebView2 window. These rules are in place:

- **No open port.** The page is loaded from a `file://` URL. pywebview only starts a local HTTP server for relative paths or when asked, and this app does neither. A real-window test found no listening port for the process. Remote debugging and debug mode are not enabled, and a test fails if `http_server=True`, `debug=True` or a debugging port appears in `app.py`.
- **Strict Content-Security-Policy.** `default-src 'none'`, scripts and styles only from the bundled files, no `unsafe-inline` or `unsafe-eval`, `connect-src 'none'`, no plugins, forms or `<base>`. The page cannot make network requests at all. Tests pin each of these directives, and a real-window test saw no violations.
- **Item text is only ever a value.** Task and tab text is set as an input value or text node. Tests fail the build if UI code uses `{@html}`, `innerHTML`, `eval`, `fetch`, `WebSocket`, `localStorage` or inline `style="..."` attributes. A real-window test confirmed `<img src=x onerror=...>` typed into an item stays as text.
- **The WebView keeps no browsing data.** pywebview's private mode is on, so cookies and web storage are not saved.
- **A narrow bridge.** The UI can call only the methods on an allowlist (`PUBLIC_API` in `bridge.py`). A test runs pywebview's own discovery logic and requires the exposed set to equal that list exactly, with no public attributes that hold state. No method reads secrets, runs SQL or touches files. Every argument is type-checked and validated. Unexpected errors return a generic message, so task text, keys and file paths are not echoed back.
- **All access is serialised** by a lock, since pywebview calls the bridge from several threads.
- **Undo history is treated as untrusted data.** Column names in stored snapshots are checked against the table's real columns before any SQL is built, and a test confirms a tampered snapshot is refused.
- **Text is cleaned on the way in.** Control characters (including newlines) become spaces and lengths are capped, in the backend, whatever the UI sent.

What this does not cover: a compromised WebView2 runtime or Windows itself, and any malware that can already run as you.

## Not built yet

These are planned and are not protections today:

- Every AI protection: schema-validated output, accept-before-apply, data minimization, per-tab "never send", the egress allowlist and the audit log writer. (The audit table exists, nothing writes to it.)
- Integration protections for Google and Slack.
- Code signing and encrypted backups.

## Reporting a problem

This is a personal project. Open an issue in the repository once it is on GitHub, and do not include real keys or database files in it.
