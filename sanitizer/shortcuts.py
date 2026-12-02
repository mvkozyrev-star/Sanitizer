"""Start-Menu and Desktop shortcuts — Sanitizer starts like a normal
Windows program.

Created automatically at startup (self-healing for the Start Menu; the
Desktop shortcut is created once and then respected if the user deletes it).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CREATE_NO_WINDOW = 0x08000000

from .config import HOME as _APP_HOME, IS_PACKAGED  # noqa: E402

_DESKTOP_MARKER = _APP_HOME / "private" / ".desktop-shortcut-created"

# Shared taskbar identity: the app window (desktop.pyw) and the shortcuts
# carry the same AppUserModelID, so Windows maps the running window to the
# shortcut and shows OUR icon on the taskbar (not Edge's).
APP_ID = "Sanitizer.Desktop"


def _set_link_appid(link: Path) -> bool:
    """Stamp the AppUserModelID onto a .lnk's property store."""
    try:
        from win32com.propsys import propsys, pscon
        GPS_READWRITE = 2
        ps = propsys.SHGetPropertyStoreFromParsingName(
            str(link), None, GPS_READWRITE, propsys.IID_IPropertyStore)
        ps.SetValue(pscon.PKEY_AppUserModel_ID,
                    propsys.PROPVARIANTType(APP_ID))
        ps.Commit()
        return True
    except Exception:  # noqa: BLE001
        return False


def _pythonw() -> str:
    cand = Path(sys.executable).with_name("pythonw.exe")
    return str(cand if cand.exists() else sys.executable)


def _make_link(link: Path) -> bool:
    icon = ROOT / "sanitizer.ico"
    ps = (
        "$W=New-Object -ComObject WScript.Shell;"
        f"$S=$W.CreateShortcut('{link}');"
        f"$S.TargetPath='{_pythonw()}';"
        f"$S.Arguments='\"{ROOT / 'desktop.pyw'}\"';"
        f"$S.WorkingDirectory='{ROOT}';"
        "$S.Description='Sanitizer — safe docs for AI';"
        + (f"$S.IconLocation='{icon}';" if icon.exists() else "")
        + "$S.Save()"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            creationflags=CREATE_NO_WINDOW, timeout=30, check=True,
            capture_output=True)
        return True
    except Exception:  # noqa: BLE001
        return False


def ensure_shortcuts() -> list[str]:
    """Create missing shortcuts; returns the paths it created."""
    if os.name != "nt":
        return []
    if IS_PACKAGED:
        # Installed (MSIX / Program Files) builds get Start-Menu entries from
        # the installer/package manifest — never write pythonw shortcuts, and
        # clean up the portable era's ones so there's a single icon.
        remove_legacy_shortcuts()
        return []
    made: list[str] = []

    start_menu = Path(os.environ.get("APPDATA", "")) / \
        "Microsoft" / "Windows" / "Start Menu" / "Programs"
    if start_menu.is_dir():
        link = start_menu / "Sanitizer.lnk"
        if not link.exists() and _make_link(link):
            made.append(str(link))
        if link.exists():
            _set_link_appid(link)   # keep the taskbar identity stamped

    desktop = Path(os.environ.get("USERPROFILE", "")) / "Desktop"
    if desktop.is_dir():
        link = desktop / "Sanitizer.lnk"
        if not link.exists() and not _DESKTOP_MARKER.exists():
            if _make_link(link):
                made.append(str(link))
                try:
                    _DESKTOP_MARKER.parent.mkdir(parents=True, exist_ok=True)
                    _DESKTOP_MARKER.write_text("created", encoding="utf-8")
                except Exception:  # noqa: BLE001
                    pass
        if link.exists():
            _set_link_appid(link)
    return made


def remove_legacy_shortcuts() -> list[str]:
    """Delete portable-era pythonw shortcuts. The packaged app brings its own
    Start-Menu entry; keeping both shows two identical 'Sanitizer' icons."""
    removed: list[str] = []
    if os.name != "nt":
        return removed
    candidates = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows"
        / "Start Menu" / "Programs" / "Sanitizer.lnk",
        Path(os.environ.get("USERPROFILE", "")) / "Desktop" / "Sanitizer.lnk",
    ]
    onedrive = os.environ.get("OneDrive")
    if onedrive:
        candidates.append(Path(onedrive) / "Desktop" / "Sanitizer.lnk")
    for lnk in candidates:
        try:
            if lnk.exists():
                lnk.unlink()
                removed.append(str(lnk))
        except Exception:  # noqa: BLE001
            pass
    return removed
