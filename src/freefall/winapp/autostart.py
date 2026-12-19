"""Windows per-user autostart via HKCU Run registry key (no admin required)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Protocol

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "OpenSkiee"
LEGACY_VALUE_NAME = "Freefall"


class RegBackend(Protocol):
    def get_value(self, key_path: str, name: str) -> str | None: ...
    def set_value(self, key_path: str, name: str, value: str) -> None: ...
    def delete_value(self, key_path: str, name: str) -> None: ...


class _WinRegBackend:
    def get_value(self, key_path: str, name: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, name)
                return str(val)
        except OSError:
            return None

    def set_value(self, key_path: str, name: str, value: str) -> None:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete_value(self, key_path: str, name: str) -> None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except OSError:
            pass


def default_launch_command() -> str:
    """Command registered in HKCU Run when autostart is enabled."""
    exe = Path(sys.executable)
    scripts_exe = exe.parent / "freefall.exe"
    if scripts_exe.is_file():
        return f'"{scripts_exe}" app'
    return f'"{exe}" -m freefall.cli app'


def is_autostart_enabled(backend: RegBackend | None = None) -> bool:
    if backend is None:
        if sys.platform != "win32":
            return False
        backend = _WinRegBackend()
    return bool(backend.get_value(RUN_KEY_PATH, APP_VALUE_NAME))


def set_autostart_enabled(enabled: bool, *, command: str | None = None, backend: RegBackend | None = None) -> bool:
    """Enable or disable HKCU Run autostart; returns the resulting state."""
    if backend is None:
        if sys.platform != "win32":
            return False
        backend = _WinRegBackend()
    # Remove legacy Freefall Run entry only if it points to this app
    legacy = backend.get_value(RUN_KEY_PATH, LEGACY_VALUE_NAME)
    if legacy and ("freefall.cli app" in legacy.lower() or "opskiee" in legacy.lower()):
        backend.delete_value(RUN_KEY_PATH, LEGACY_VALUE_NAME)
    if enabled:
        backend.set_value(RUN_KEY_PATH, APP_VALUE_NAME, command or default_launch_command())
        return True
    backend.delete_value(RUN_KEY_PATH, APP_VALUE_NAME)
    return False
