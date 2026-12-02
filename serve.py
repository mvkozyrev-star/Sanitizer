"""Headless server entry point for packaged builds.

The native shell (Sanitizer.exe) starts this with pythonw and owns the
window; this process only runs the engine. Portable installs keep using
desktop.pyw, which does both.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _Null:
    def write(self, s):  # noqa: ANN001
        return len(str(s)) if s else 0

    def flush(self):
        pass

    def isatty(self):
        return False


# pythonw has no stdio; give logging frameworks something harmless.
if sys.stdout is None:
    sys.stdout = _Null()
if sys.stderr is None:
    sys.stderr = _Null()


def main() -> None:
    from sanitizer.config import HOME, get_config

    log = HOME / "private" / "desktop-launch.log"
    log.parent.mkdir(parents=True, exist_ok=True)

    # Agent auto-registration removed — project folders are self-describing
    # (CONNECT.md), so any assistant reads them from the files alone.

    try:
        # OCR self-diagnosis: full probe report where support can read it.
        from sanitizer.convert.ocr import write_probe_report
        write_probe_report(HOME / "private" / "ocr-probe.txt")
    except Exception:  # noqa: BLE001
        pass

    try:
        # One icon only: drop the portable era's Start-Menu/Desktop shortcuts.
        from sanitizer.shortcuts import remove_legacy_shortcuts
        removed = remove_legacy_shortcuts()
        if removed:
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(f"removed legacy shortcuts: {removed}\n")
    except Exception:  # noqa: BLE001
        pass

    import os

    import uvicorn
    srv = get_config().server
    port = int(os.environ.get("SANITIZER_PORT")
               or srv.get("port", 8765))
    uvicorn.run("sanitizer.web.app:app",
                host=srv.get("host", "127.0.0.1"),
                port=port,
                log_level="warning", log_config=None)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001
        import traceback
        try:
            from sanitizer.config import HOME
            with open(HOME / "private" / "desktop-launch.log", "a",
                      encoding="utf-8") as fh:
                fh.write("SERVE CRASH:\n" + traceback.format_exc())
        except Exception:  # noqa: BLE001
            pass
        raise
