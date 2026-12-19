"""OpenSkiee tray and relaunch regressions."""

import queue
import sys
import threading
from unittest.mock import Mock
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop")


def test_wake_and_shutdown(monkeypatch):
    from freefall.winapp import single_instance, tray

    name = "OpenSkieeTest" + uuid4().hex
    for module in (single_instance, tray):
        monkeypatch.setattr(module, "TRAY_WINDOW_CLASS", name)
    primary = single_instance.SingleInstanceGuard(name)
    secondary = single_instance.SingleInstanceGuard(name)
    opened = threading.Event()
    icon = tray.TrayIcon(on_open=opened.set, on_listen=Mock(), on_stop=Mock(), on_quit=Mock(), visible=False)
    try:
        assert primary.acquire()
        icon.start()
        assert not secondary.acquire()
        assert secondary.signal_existing()
        assert opened.wait(2)
        assert not icon.prepare_hide()
    finally:
        icon.stop()
        primary.release()
    assert not icon._thread.is_alive()
    try:
        assert secondary.acquire()
    finally:
        secondary.release()


def test_tray_hint_once_and_fallback(monkeypatch):
    from freefall.winapp import tray, ui

    notify = Mock(return_value=1)
    flags = []
    monkeypatch.setattr(tray.ctypes.windll.shell32, "Shell_NotifyIconW", notify)
    monkeypatch.setattr(ui, "save_app_state", Mock())
    app = Mock()
    icon = app._tray = tray.TrayIcon(on_open=Mock(), on_listen=Mock(), on_stop=Mock(), on_quit=Mock())
    icon._hwnd = 1
    icon._nid = tray._NotifyIconDataW()
    for _ in range(2):
        ui.FreefallDesktopApp._hide(app)
        flags.append(bool(icon._nid.uFlags & tray.NIF_INFO))
    assert flags == [True, False]
    assert app.root.withdraw.call_count == 2
    notify.return_value = 0
    ui.FreefallDesktopApp._hide(app)
    app.root.iconify.assert_called_once()


def test_pump_ends_on_queued_quit():
    from freefall.winapp import ui

    app = Mock(_quit_flag=False, _ui_q=queue.Queue())
    app._ui_q.put(lambda: setattr(app, "_quit_flag", True))
    ui.FreefallDesktopApp._pump(app)
    app.root.state.assert_not_called()


def test_failed_audio_cleanup_does_not_strand_brain():
    from freefall.winapp import ui

    app = Mock(_quit_flag=False)
    app.mic.stop.side_effect = RuntimeError("audio device removed")
    ui.FreefallDesktopApp.quit(app)
    ui.FreefallDesktopApp.quit(app)
    app._tray.stop.assert_called_once()
    app.client.stop.assert_called_once()
    app.root.destroy.assert_called_once()
