"""Launch the Sanitizer desktop app (local web server) and open the browser."""
from __future__ import annotations

import threading
import time
import webbrowser

import uvicorn

from sanitizer.config import get_config


def _open_browser(url: str) -> None:
    time.sleep(1.4)
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    cfg = get_config()
    cfg.ensure_dirs()
    srv = cfg.server
    host = srv.get("host", "127.0.0.1")
    port = int(srv.get("port", 8765))
    url = f"http://{host}:{port}"

    # Agent auto-registration removed — each project folder is self-describing
    # (CONNECT.md), so any assistant can read it from the files alone.
    results = []

    # Install Start-Menu / Desktop shortcuts (desktop-app entry points).
    try:
        from sanitizer.shortcuts import ensure_shortcuts
        made = ensure_shortcuts()
    except Exception:  # noqa: BLE001
        made = []

    print("=" * 60)
    print("  Sanitizer is starting…")
    print(f"  Open:  {url}")
    for r in results:
        print(f"  AI: {r['surface']}: {r['status']}")
    for m in made:
        print(f"  Shortcut created: {m}")
    if made:
        print("  Next time, start Sanitizer from the Start Menu or the")
        print("  desktop icon — it opens as a normal windowed app.")
    print("  Press Ctrl+C to stop.")
    print("=" * 60)

    if srv.get("open_browser", True):
        threading.Thread(target=_open_browser, args=(url,), daemon=True).start()

    uvicorn.run("sanitizer.web.app:app", host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
