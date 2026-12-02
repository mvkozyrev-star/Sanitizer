"""Sanitizer — desktop launcher.

Started by the Start-Menu / Desktop shortcut via pythonw.exe (no console).
Runs the local server in-process and opens the UI as a native-feeling app
window (Edge/Chrome app mode). Closing the window exits the app; a second
launch reuses the running server.

pythonw has no console, so this launcher is written to NEVER fail silently:
every step is appended to private/desktop-launch.log and any fatal problem
is shown in a Windows message box.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from sanitizer.config import HOME as APP_HOME
except Exception:  # noqa: BLE001 - fall back to portable layout
    APP_HOME = ROOT

LOG = APP_HOME / "private" / "desktop-launch.log"


def _log(msg: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except Exception:  # noqa: BLE001
        pass


class _LogStream:
    """stdout/stderr replacement for pythonw (where both are None).

    Libraries (uvicorn logging among them) crash when writing to a None
    stream; everything they print is routed into the launch log instead.
    """

    def write(self, s):  # noqa: ANN001
        try:
            s = str(s).rstrip()
            if s:
                _log(s)
        except Exception:  # noqa: BLE001
            pass
        return len(str(s)) if s else 0

    def flush(self):
        pass

    def isatty(self):
        return False


if sys.stdout is None:
    sys.stdout = _LogStream()
if sys.stderr is None:
    sys.stderr = _LogStream()


def _alert(msg: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "Sanitizer", 0x10)
    except Exception:  # noqa: BLE001
        pass


def _reexec_into_venv() -> None:
    """If launched by a non-venv Python (e.g. double-clicking desktop.pyw
    with a system Python), relaunch with the app's own interpreter."""
    if os.name != "nt":
        return
    scripts = ROOT / ".venv" / "Scripts"
    pyw, py = scripts / "pythonw.exe", scripts / "python.exe"
    try:
        if not pyw.exists():
            return
        cur = Path(sys.executable).resolve()
        if cur not in (pyw.resolve(), py.resolve()):
            _log(f"launched by {cur}; re-exec into venv pythonw")
            subprocess.Popen([str(pyw), str(ROOT / "desktop.pyw")],
                             close_fds=True)
            sys.exit(0)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        _log(f"venv re-exec failed (continuing with current python): {e}")


def _alive(host: str, port: int) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(
                f"http://{host}:{port}/api/health", timeout=1.5) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def _brand_window(title: str = "Sanitizer", timeout: float = 30.0) -> None:
    """Give the Edge/Chrome app window Sanitizer's own taskbar identity.

    App-mode windows belong to msedge.exe, so Windows shows Edge's icon.
    Fix: find our window (by title + Chromium window class), assign it a
    dedicated AppUserModelID (its own taskbar group), and set our .ico via
    WM_SETICON. Runs in a background thread; failures only log.
    """
    if os.name != "nt":
        return
    icon = ROOT / "sanitizer.ico"
    try:
        import win32con
        import win32gui
        from win32com.propsys import propsys, pscon
    except Exception as e:  # noqa: BLE001
        _log(f"branding unavailable (pywin32): {e}")
        return

    found: list[int] = []

    def _cb(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            if win32gui.GetClassName(hwnd) != "Chrome_WidgetWin_1":
                return True
            t = win32gui.GetWindowText(hwnd)
            if t == title or t.startswith(title):
                found.append(hwnd)
        except Exception:  # noqa: BLE001
            pass
        return True

    deadline = time.time() + timeout
    while time.time() < deadline and not found:
        try:
            win32gui.EnumWindows(_cb, None)
        except Exception:  # noqa: BLE001
            pass
        if found:
            break
        time.sleep(0.5)
    if not found:
        _log("branding: app window not found within timeout")
        return
    hwnd = found[0]

    try:
        from sanitizer.shortcuts import APP_ID
    except Exception:  # noqa: BLE001
        APP_ID = "Sanitizer.Desktop"

    try:
        ps = propsys.SHGetPropertyStoreForWindow(
            hwnd, propsys.IID_IPropertyStore)
        ps.SetValue(pscon.PKEY_AppUserModel_ID,
                    propsys.PROPVARIANTType(APP_ID))
        ps.Commit()
        _log("branding: AppUserModelID assigned")
    except Exception as e:  # noqa: BLE001
        _log(f"branding: AUMID failed: {e}")

    if not icon.exists():
        return
    try:
        import ctypes
        big = win32gui.LoadImage(0, str(icon), win32con.IMAGE_ICON, 48, 48,
                                 win32con.LR_LOADFROMFILE)
        small = win32gui.LoadImage(0, str(icon), win32con.IMAGE_ICON, 16, 16,
                                   win32con.LR_LOADFROMFILE)
        GCLP_HICON, GCLP_HICONSM = -14, -34
        set_class = ctypes.windll.user32.SetClassLongPtrW
        applied_once = False
        # Edge re-applies its own icon after the page loads, so enforcement
        # must be persistent: re-assert ours for the window's lifetime.
        while win32gui.IsWindow(hwnd):
            try:
                win32gui.SendMessage(hwnd, win32con.WM_SETICON,
                                     win32con.ICON_BIG, big)
                win32gui.SendMessage(hwnd, win32con.WM_SETICON,
                                     win32con.ICON_SMALL, small)
                set_class(hwnd, GCLP_HICON, big)
                set_class(hwnd, GCLP_HICONSM, small)
                if not applied_once:
                    _log("branding: window icon set (persistent enforcement)")
                    applied_once = True
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2.0)
        _log("branding: window gone, enforcement stopped")
    except Exception as e:  # noqa: BLE001
        _log(f"branding: icon failed: {e}")


def _find_app_browser() -> str | None:
    import shutil
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if not base:
            continue
        for rel in (r"Microsoft\Edge\Application\msedge.exe",
                    r"Google\Chrome\Application\chrome.exe"):
            p = Path(base) / rel
            if p.exists():
                return str(p)
    return shutil.which("msedge") or shutil.which("chrome")


def main() -> None:
    _log("=== launcher start ===")
    _reexec_into_venv()

    from sanitizer.config import get_config
    cfg = get_config()
    cfg.ensure_dirs()
    srv_cfg = cfg.server
    host = srv_cfg.get("host", "127.0.0.1")
    port = int(srv_cfg.get("port", 8765))
    url = f"http://{host}:{port}"

    server = None
    server_error: list[str] = []
    if not _alive(host, port):
        _log("no running server detected; starting one")
        try:
            from sanitizer.projects import ProjectStore
            from sanitizer.register import register_all
            register_all(ProjectStore(cfg))
            _log("assistant registration done")
        except Exception:  # noqa: BLE001
            _log("registration failed:\n" + traceback.format_exc())
        try:
            from sanitizer.shortcuts import ensure_shortcuts
            ensure_shortcuts()
        except Exception:  # noqa: BLE001
            _log("shortcut check failed:\n" + traceback.format_exc())

        import uvicorn
        server = uvicorn.Server(uvicorn.Config(
            "sanitizer.web.app:app", host=host, port=port,
            log_level="warning", log_config=None))

        def _run_server():
            try:
                server.run()
            except Exception:  # noqa: BLE001
                server_error.append(traceback.format_exc())
                _log("SERVER CRASHED:\n" + server_error[-1])

        threading.Thread(target=_run_server, daemon=True).start()
        for _ in range(150):
            if _alive(host, port) or server_error:
                break
            time.sleep(0.1)

        if server_error or not _alive(host, port):
            tail = (server_error[-1].strip().splitlines()[-1]
                    if server_error else "the server did not start in time")
            _log(f"startup failed: {tail}")
            _alert("Sanitizer failed to start.\n\n"
                   f"{tail}\n\nDetails were saved to:\n{LOG}")
            return
        _log("server is up")
    else:
        _log("server already running; opening a window onto it")

    browser = _find_app_browser()
    if browser:
        _log(f"opening app window via {browser}")
        try:
            profile = APP_HOME / "private" / ".appwindow-profile"
            profile.mkdir(parents=True, exist_ok=True)
            proc = subprocess.Popen([
                browser, f"--app={url}", f"--user-data-dir={profile}",
                "--window-size=1280,900", "--no-first-run",
                "--no-default-browser-check",
            ])
            threading.Thread(target=_brand_window, daemon=True).start()
            proc.wait()
            _log("app window closed")
            if server is not None:
                server.should_exit = True
                time.sleep(1.0)
                _log("server stopped; exiting")
            return
        except Exception:  # noqa: BLE001
            _log("app-window launch failed:\n" + traceback.format_exc())

    _log("falling back to the default browser")
    import webbrowser
    webbrowser.open(url)
    if server is not None:
        while not server.should_exit:
            time.sleep(3600)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        pass
    except Exception:  # noqa: BLE001
        _log("FATAL:\n" + traceback.format_exc())
        _alert("Sanitizer failed to start.\n\nDetails were saved to:\n"
               f"{LOG}")
