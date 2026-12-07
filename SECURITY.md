# Security

This describes what tasktree protects, how, and what it does not protect. It covers what is built today (phase 1). Items for later phases are listed under [Not built yet](#not-built-yet).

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

## Not built yet

These are planned and are not protections today:

- The UI boundary rules (no localhost server, strict Content-Security-Policy, text always rendered as text, a narrow validated bridge).
- Every AI protection: schema-validated output, accept-before-apply, data minimization, per-tab "never send", the egress allowlist and the audit log writer. (The audit table exists, nothing writes to it.)
- Integration protections for Google and Slack.
- Code signing and encrypted backups.

## Reporting a problem

This is a personal project. Open an issue in the repository once it is on GitHub, and do not include real keys or database files in it.
