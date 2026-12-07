"""Desktop entry point: open the encrypted store and show the window.

The UI is loaded from a file:// URL, never a relative path. pywebview starts a local HTTP
server for relative paths, which would open a port; with a file:// URL it does not.
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

import webview

from .bridge import Bridge
from .storage import StartupError, keystore, open_store

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def _show_error(message: str) -> None:
    """A double-clicked app has no console, so show startup problems in a dialog."""
    print(message, file=sys.stderr)
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(0, message, "tasktree", 0x10)  # MB_ICONERROR


def run(
    data_dir: Path | None = None,
    *,
    key_service: str = keystore.DEFAULT_SERVICE,
    key_account: str = keystore.DEFAULT_ACCOUNT,
    on_started=None,
) -> int:
    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        _show_error("The interface has not been built. Run `npm run build` in the frontend folder.")
        return 1

    try:
        # The bridge serialises all access with a lock, so cross-thread use is safe.
        conn = open_store(
            data_dir, key_service=key_service, key_account=key_account, check_same_thread=False
        )
    except StartupError as exc:
        _show_error(str(exc))
        return 1

    try:
        window = webview.create_window(
            "tasktree",
            url=index.as_uri(),
            js_api=Bridge(conn),
            width=980,
            height=720,
            min_size=(520, 420),
        )
        # private_mode (the default) keeps cookies and web storage from persisting;
        # http_server stays off and no remote debugging port is opened.
        webview.start(on_started, window) if on_started else webview.start()
    finally:
        conn.close()
    return 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
