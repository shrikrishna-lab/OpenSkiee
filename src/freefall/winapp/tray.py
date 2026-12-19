"""Win32 system tray icon and context menu via ctypes (no external dependencies)."""

from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Callable

from .single_instance import TRAY_WINDOW_CLASS, WM_WAKE_POPOVER

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_USER = 0x0400
WM_TRAY = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

IDI_APPLICATION = 32512
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
SM_CXSMICON = 49
SM_CYSMICON = 50
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080

CMD_OPEN = 1001
CMD_LISTEN = 1002
CMD_STOP = 1006
CMD_QUIT = 1007

LRESULT = ctypes.c_ssize_t
_WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

_ICON_PATH = Path(__file__).resolve().parent / "assets" / "opskiee.ico"


def resolve_icon_path() -> Path | None:
    """Return the bundled ``opskiee.ico`` path when present, else ``None``."""
    return _ICON_PATH if _ICON_PATH.is_file() else None


class _WndClassW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", _WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class _NotifyIconDataW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


class TrayIcon:
    """Minimal Windows tray launcher/quit icon (no popover UI)."""

    def __init__(
        self,
        *,
        on_open: Callable[[], None],
        on_listen: Callable[[], None],
        on_stop: Callable[[], None],
        on_quit: Callable[[], None],
        on_wake: Callable[[], None] | None = None,
        tooltip: str = "OpenSkiee",
        visible: bool = True,
    ):
        self._on_open = on_open
        self._on_listen = on_listen
        self._on_stop = on_stop
        self._on_quit = on_quit
        self._on_wake = on_wake or on_open
        self._tooltip = tooltip[:127]
        self._visible = visible
        self._icon_added = False
        self._hwnd: int | None = None
        self._hicon: int | None = None
        self._owns_icon = False
        self._thread: threading.Thread | None = None
        self._nid: _NotifyIconDataW | None = None
        self._ready = threading.Event()
        self._hint_sent = False

    def start(self) -> None:
        if sys.platform != "win32" or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="freefall-tray", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)

    def set_visible(self, visible: bool) -> None:
        self._visible = visible
        if sys.platform != "win32" or self._nid is None or not self._hwnd:
            return
        try:
            if visible and not self._icon_added:
                self._nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
                self._icon_added = bool(ctypes.windll.shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid)))
            elif not visible and self._icon_added:
                ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
                self._icon_added = False
        except Exception:
            pass

    @property
    def available(self) -> bool:
        return self._visible and self._icon_added

    def prepare_hide(self) -> bool:
        """Check that Explorer still has our icon and request one balloon per session."""
        if not self._visible or not self._hwnd or self._nid is None:
            return False
        nid = self._nid
        nid.uFlags = NIF_TIP
        if not self._hint_sent:
            nid.uFlags |= NIF_INFO
            nid.szInfoTitle = "OpenSkiee is still running"
            nid.szInfo = "Click the tray icon to reopen. Right-click and choose Quit OpenSkiee to exit."
        if ctypes.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid)):
            self._hint_sent = True
            return True
        self._icon_added = False
        self.set_visible(True)
        return self._icon_added

    def set_tooltip(self, text: str) -> None:
        self._tooltip = text[:127]
        if sys.platform != "win32" or self._nid is None or not self._hwnd or not self._icon_added:
            return
        self._nid.szTip = self._tooltip
        self._nid.uFlags = NIF_TIP
        try:
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid))
        except Exception:
            pass

    def stop(self) -> None:
        if sys.platform != "win32" or not self._hwnd:
            return
        try:
            if self._nid is not None:
                ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            ctypes.windll.user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            if self._thread:
                self._thread.join(timeout=1.0)
            if self._owns_icon and self._hicon:
                ctypes.windll.user32.DestroyIcon(self._hicon)
                self._hicon = None
        except Exception:
            pass

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        shell32 = ctypes.windll.shell32

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT

        # ctypes defaults to a 32-bit int, truncating HINSTANCE on Win64.
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        hinst = wintypes.HINSTANCE(kernel32.GetModuleHandleW(None))
        cls_name = TRAY_WINDOW_CLASS
        wndproc_t = _WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAY:
                if lparam == WM_LBUTTONUP:
                    self._on_open()
                elif lparam in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_menu(hwnd)
                return 0
            if msg == WM_WAKE_POPOVER:
                self._on_wake()
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        cb = wndproc_t(wndproc)
        wc = _WndClassW()
        wc.lpfnWndProc = cb
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(0, cls_name, "OpenSkiee Tray", 0, 0, 0, 0, 0, 0, 0, hinst, None)
        self._hwnd = hwnd
        icon = None
        icon_path = resolve_icon_path()
        if icon_path is not None:
            cx = user32.GetSystemMetrics(SM_CXSMICON) or 16
            cy = user32.GetSystemMetrics(SM_CYSMICON) or 16
            icon = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            if icon:
                self._owns_icon = True
        if not icon:
            icon = user32.LoadIconW(None, ctypes.cast(IDI_APPLICATION, wintypes.LPCWSTR))
        self._hicon = icon
        nid = _NotifyIconDataW()
        nid.cbSize = ctypes.sizeof(_NotifyIconDataW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = icon
        nid.szTip = self._tooltip
        self._nid = nid
        if self._visible and hwnd:
            self._icon_added = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        self._ready.set()
        if not hwnd:
            return

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self._hwnd = None
        user32.UnregisterClassW(cls_name, hinst)
        _ = cb  # keep callback alive until loop exits

    def _show_menu(self, hwnd: int) -> None:
        user32 = ctypes.windll.user32
        menu = user32.CreatePopupMenu()
        try:
            user32.AppendMenuW(menu, MF_STRING, CMD_OPEN, "Open OpenSkiee")
            user32.AppendMenuW(menu, MF_STRING, CMD_LISTEN, "Start / finish listening")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, CMD_STOP, "Stop Active Task")
            user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, "Quit OpenSkiee")

            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            cmd = user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0, hwnd, None)
            if cmd == CMD_OPEN:
                self._on_open()
            elif cmd == CMD_LISTEN:
                self._on_listen()
            elif cmd == CMD_STOP:
                self._on_stop()
            elif cmd == CMD_QUIT:
                self._on_quit()
        finally:
            user32.DestroyMenu(menu)
