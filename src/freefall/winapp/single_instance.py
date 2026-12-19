"""Single-instance mutex and popover wakeup for Freefall Windows app."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Protocol

MUTEX_NAME = "Local\\OpenSkieeWinAppSingleInstance"
TRAY_WINDOW_CLASS = "OpenSkieeTrayWindow"
WM_USER = 0x0400
WM_WAKE_POPOVER = WM_USER + 21
ERROR_ALREADY_EXISTS = 183


class MutexBackend(Protocol):
    def create_mutex(self, name: str) -> tuple[int, bool]: ...
    def close_mutex(self, handle: int) -> None: ...
    def wake_existing(self) -> bool: ...


class _Win32MutexBackend:
    def create_mutex(self, name: str) -> tuple[int, bool]:
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.SetLastError(0)
        handle = k32.CreateMutexW(None, False, name)
        err = k32.GetLastError()
        if not handle:
            raise ctypes.WinError(err)
        return int(handle or 0), err == ERROR_ALREADY_EXISTS

    def close_mutex(self, handle: int) -> None:
        if handle:
            ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))

    def wake_existing(self) -> bool:
        u32 = ctypes.windll.user32
        hwnd = u32.FindWindowW(TRAY_WINDOW_CLASS, None)
        if not hwnd:
            return False
        return bool(u32.PostMessageW(hwnd, WM_WAKE_POPOVER, 0, 0))


class SingleInstanceGuard:
    """Ensures only one Freefall tray/pill process runs per user session."""

    def __init__(self, name: str = MUTEX_NAME, backend: MutexBackend | None = None):
        self.name = name
        self._backend = backend
        self._handle: int = 0

    def _get_backend(self) -> MutexBackend | None:
        if self._backend is not None:
            return self._backend
        if sys.platform != "win32":
            return None
        return _Win32MutexBackend()

    def acquire(self) -> bool:
        """Acquire mutex; returns False if another instance is already running."""
        b = self._get_backend()
        if b is None:
            return True
        handle, exists = b.create_mutex(self.name)
        if exists:
            if handle:
                b.close_mutex(handle)
            return False
        self._handle = handle
        return True

    def signal_existing(self) -> bool:
        b = self._get_backend()
        return b.wake_existing() if b is not None else False

    def release(self) -> None:
        b = self._get_backend()
        if b is not None and self._handle:
            b.close_mutex(self._handle)
            self._handle = 0
