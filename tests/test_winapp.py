"""Offline tests for the Windows Desktop App (`freefall.winapp`)."""

from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager

import pytest
from websockets.asyncio.server import serve

from freefall.cli import build_parser
from freefall.config import Config
from freefall.decide.fake import FakeDecider
from freefall.live.fake import FakeLiveBackend
from freefall.providers.fake import FakeProvider
from freefall.server import Hub
from freefall.winapp.overlay import MAX_ACTIVE_DRAWINGS, MAX_KEPT_DRAWINGS, OverlayModel
from freefall.winapp.secrets import DPAPI_MAGIC, KeyStore, dpapi_protect, dpapi_unprotect
from freefall.winapp.session_client import AppCallbacks, BrainSessionClient, WinAppConfig


def test_cli_app_subcommand_parses():
    args = build_parser().parse_args(["app", "--no-serve", "--minimized", "--brain", "ws://127.0.0.1:9999/v1/session"])
    assert args.cmd == "app" and args.no_serve and args.minimized and "9999" in args.brain


def test_keystore_encrypts_and_never_writes_plaintext(tmp_path):
    path = tmp_path / "keys.dpapi"
    ks = KeyStore(path, protect=lambda b: b[::-1], unprotect=lambda b: b[::-1])
    ks.save({"OPENAI_API_KEY": "sk-secret-123", "EMPTY": "   "})
    raw = path.read_bytes()
    assert raw.startswith(DPAPI_MAGIC)
    assert b"sk-secret-123" not in raw
    assert ks.load() == {"OPENAI_API_KEY": "sk-secret-123"}
    ks.set_key("GEMINI_API_KEY", "AIza-test")
    assert ks.key_names() == ["GEMINI_API_KEY", "OPENAI_API_KEY"]
    ks.set_key("OPENAI_API_KEY", "")
    assert ks.load() == {"GEMINI_API_KEY": "AIza-test"}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI only")
def test_windows_dpapi_roundtrip(tmp_path):
    ks = KeyStore(tmp_path / "real.dpapi", protect=dpapi_protect, unprotect=dpapi_unprotect)
    ks.save({"OPENAI_API_KEY": "sk-win-dpapi-test"})
    assert b"sk-win-dpapi-test" not in (tmp_path / "real.dpapi").read_bytes()
    assert ks.load() == {"OPENAI_API_KEY": "sk-win-dpapi-test"}


def test_overlay_model_draw_limits_ttl_and_secure_fields():
    clock = [100.0]
    m = OverlayModel(now=lambda: clock[0])

    # Password field protection
    m.set_secure_rects([(50, 50, 120, 30)])
    assert m.apply_line("box 60 55 40 20", 800, 600) == "draw_secure_field"
    assert m.apply_line('box 10 10 20 20 "Safe" @s', 800, 600) is None
    assert len(m.items) == 1

    # TTL expiry for non-kept items
    clock[0] = 107.0
    assert m.prune_expired() and m.items == []

    # Kept items survive TTL and respect MAX_KEPT_DRAWINGS
    for i in range(MAX_KEPT_DRAWINGS):
        assert m.apply_line(f"box 1 1 10 10 @k{i} keep", 800, 600) is None
    assert m.apply_line("box 1 1 10 10 @overflow keep", 800, 600) == "draw_limit"

    # Evicts oldest non-kept beyond MAX_ACTIVE_DRAWINGS
    for i in range(MAX_ACTIVE_DRAWINGS):
        assert m.apply_line(f"circle 10 10 5 @c{i}", 800, 600) is None
    assert len(m.items) == MAX_ACTIVE_DRAWINGS

    # Pause, ink.draw, answer, erase, clear
    m.paused = True
    assert m.apply_ink({"shape": "rect", "params": {"x": 1, "y": 1, "w": 5, "h": 5}}) == "draw_paused"
    m.paused = False
    assert m.apply_line('answer "## Guide\\nStep 1"', 800, 600) is None
    assert m.answer.visible and "Step 1" in m.answer.text
    ids = m.clear()
    assert ids and m.items == [] and not m.answer.visible


@asynccontextmanager
async def _hub_ws(cfg: Config):
    hub = Hub(cfg)
    async with serve(hub.websocket, "127.0.0.1", 0, origins=[None], max_size=8 << 20) as srv:
        port = srv.sockets[0].getsockname()[1]
        yield hub, f"ws://127.0.0.1:{port}/v1/session"


def test_winapp_client_confirmations_draw_voice_and_live(monkeypatch):
    del_cmd = "press shift+delete" if sys.platform == "win32" else "press cmd+delete"
    planner = FakeProvider(
        script=[
            'say "Heard you"\ndone "voice ok"\n',
            f"{del_cmd}\n",
            'done "deleted"\n',
            'answer "## Help\\nClick here"\nbox 10 10 40 20 "Here"\nclick 20 20\nsay "Look at the box"\n',
        ]
    )
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)
    monkeypatch.setattr("freefall.server.session.get_decider", lambda *_: FakeDecider({"step_done": 1, "risk": 0}))
    monkeypatch.setattr("freefall.live.make_backend", lambda *_a, **_k: FakeLiveBackend())

    async def run():
        loop = asyncio.get_running_loop()
        cfg = Config(provider="openrouter:test", decider="fake", stt="fake:hello world", live_provider="fake:live")
        async with _hub_ws(cfg) as (hub, url):
            seen = {"said": [], "answers": [], "confirms": [], "live": [], "tasks": []}
            voice_done = asyncio.Event()
            confirm_done = asyncio.Event()
            draw_done = asyncio.Event()
            live_on = asyncio.Event()
            live_off = asyncio.Event()

            def fire(ev: asyncio.Event) -> None:
                loop.call_soon_threadsafe(ev.set)

            def on_confirm(_cid, summary, _cd, reply):
                seen["confirms"].append(summary)
                reply(True)

            def on_answer(text):
                seen["answers"].append(text)

            def on_say(text):
                seen["said"].append(text)
                if "Look" in text:
                    fire(draw_done)

            def on_task(d):
                seen["tasks"].append(d)
                if d.get("state") == "done" and d.get("title") == "hello world":
                    fire(voice_done)
                if d.get("state") == "done" and d.get("title") == "delete it":
                    fire(confirm_done)

            def on_live_state(d):
                seen["live"].append(d)
                if d.get("on"):
                    fire(live_on)
                elif len(seen["live"]) >= 2:
                    fire(live_off)

            app_cfg = WinAppConfig(
                brain_url=url,
                auto_serve=False,
                mode="dry-run",
                drive_consent=True,
                fps=5.0,
            )
            client = BrainSessionClient(
                app_cfg,
                AppCallbacks(
                    on_confirm=on_confirm,
                    on_answer=on_answer,
                    on_say=on_say,
                    on_task=on_task,
                    on_live_state=on_live_state,
                ),
            )
            # Bypass real MSS capture and OS input monitor for deterministic offline test.
            monkeypatch.setattr(client, "_start_monitor", lambda: None)

            async def fake_cap():
                client._last_frame = type("F", (), {"width": 640, "height": 480, "display": None})()
                from io import BytesIO
                from PIL import Image

                buf = BytesIO()
                Image.new("RGB", (640, 480), "white").save(buf, "JPEG")
                await client._send_media(1, buf.getvalue())
                await client._send_json("media.frame.meta", seq=1, width=640, height=480, display=1, scale=1.0)

            monkeypatch.setattr(client, "_capture_loop", fake_cap)
            client.start()
            try:
                for _ in range(100):
                    if client.connected and hub.sessions:
                        break
                    await asyncio.sleep(0.02)
                assert client.connected
                sess = next(iter(hub.sessions))
                assert sess.platform == "windows"
                assert {"draw", "draw.visible"} <= sess.capabilities

                # 1. Push-to-talk audio (loud PCM16 tone so VAD hears speech) + `say`
                import array
                import math

                samples = (int(8000 * math.sin(2 * math.pi * 220 * i / 24000)) for i in range(24000))
                tone = array.array("h", samples).tobytes()
                client.send_audio_chunk(tone)
                client.end_audio()
                await asyncio.wait_for(voice_done.wait(), 5)
                assert "Heard you" in seen["said"]

                # 2. Confirmations (Send/Delete/Pay)
                sess.mode = "drive"
                client.cfg.mode = "drive"
                client.send_text("delete it")
                await asyncio.wait_for(confirm_done.wait(), 5)
                assert seen["confirms"], "confirm.request must reach Confirmation UI"

                # 3. Guide + Draw + Answer Card + Spoken reply (`say`)
                sess.mode = "guide"
                client.cfg.mode = "guide"
                client.send_text("where is it")
                await asyncio.wait_for(draw_done.wait(), 5)
                assert any("Step" in a or "Click here" in a for a in seen["answers"])
                assert client.overlay.items, "draw command must populate OverlayModel"
                assert any("Look at the box" in s for s in seen["said"])

                # 4. Live mode toggle
                client.set_live(True)
                await asyncio.wait_for(live_on.wait(), 5)
                client.set_live(False)
                await asyncio.wait_for(live_off.wait(), 5)
                assert any(ev.get("on") is True for ev in seen["live"])
            finally:
                client.stop()

    asyncio.run(run())


def test_winmm_64bit_argtypes_and_empty_audio_guard(monkeypatch):
    from ctypes import wintypes

    from freefall.winapp.audio_win import _configure_winmm

    class _Fn:
        argtypes = None
        restype = None

    class _FakeWinMM:
        def __init__(self):
            for name in (
                "waveInOpen",
                "waveInPrepareHeader",
                "waveInAddBuffer",
                "waveInUnprepareHeader",
                "waveInStart",
                "waveInReset",
                "waveInClose",
            ):
                setattr(self, name, _Fn())

    fake = _FakeWinMM()
    _configure_winmm(fake)
    assert fake.waveInAddBuffer.argtypes[0] is wintypes.HANDLE
    assert fake.waveInAddBuffer.restype is wintypes.UINT
    assert fake.waveInOpen.restype is wintypes.UINT

    sent_calls: list[object] = []
    client = BrainSessionClient(WinAppConfig(auto_serve=False))
    monkeypatch.setattr(client, "_post_coro", lambda coro: (sent_calls.append(coro), coro.close()))
    assert client.end_audio() is False
    assert sent_calls == []

    # Real UserInputMonitor signature check on Windows (no unexpected keyword 'on_user')
    logs: list[str] = []
    mon_client = BrainSessionClient(WinAppConfig(auto_serve=False), AppCallbacks(on_log=logs.append))
    if sys.platform == "win32":
        import freefall.act.interrupt as intr

        captured: dict[str, object] = {}

        class _StubMonitor:
            def __init__(self, ks, on_user_input=None, on_kill=None):
                captured["on_user_input"] = on_user_input
                captured["on_kill"] = on_kill

            def start(self):
                captured["started"] = True

            def stop(self):
                pass

        monkeypatch.setattr(intr, "UserInputMonitor", _StubMonitor)
        mon_client._start_monitor()
        assert captured.get("started") is True
        assert callable(captured.get("on_user_input"))
        assert not any("unexpected keyword" in m for m in logs)


def test_winmm_capture_picks_the_louder_channel_and_downmixes_to_24k_mono():
    import array

    from freefall.winapp.audio_win import MicRecorder

    mic = MicRecorder(rate=24000, channels=1)
    mic._cap_rate, mic._cap_channels = 48000, 2
    # 48 kHz stereo where the two capsules are wired out of phase: the sum
    # cancels, but either channel alone carries the speech.
    left = [400, 400, -400, -400, 400, 400, -400, -400]
    stereo = array.array("h")
    for v in left:
        stereo.extend((v, -v))
    out = array.array("h")
    out.frombytes(mic._to_target(stereo.tobytes()))
    assert list(out) == [400, -400, 400, -400]  # 24 kHz, one channel, not cancelled

    # An odd trailing sample is carried into the next buffer, not dropped.
    mic2 = MicRecorder(rate=24000, channels=1)
    mic2._cap_rate, mic2._cap_channels = 48000, 1
    first = array.array("h", [1000, 1000, 1000]).tobytes()
    second = array.array("h", [1000, 1000, 1000]).tobytes()
    pcm = array.array("h")
    pcm.frombytes(mic2._to_target(first) + mic2._to_target(second))
    assert list(pcm) == [1000, 1000, 1000]

    # Same rate / channel layout: passed through untouched.
    mic3 = MicRecorder(rate=24000, channels=1)
    raw = array.array("h", [7, -7, 7]).tobytes()
    assert mic3._to_target(raw) == raw


# ---- review findings on the first revision (pointer in Drive, push to talk, Esc twice, failed batch)
def _drive_client(monkeypatch, errors):
    from freefall.act.mapping import Mapping
    from freefall.types import DisplayGeometry

    client = BrainSessionClient(WinAppConfig(auto_serve=False, mode="drive"))
    client._last_frame = type(
        "F", (), {"width": 100, "height": 50, "t": 0.0, "display": DisplayGeometry(1, 0.0, 0.0, 200.0, 100.0, 1.0)}
    )()
    seen, sent = [], []

    class Exec:
        async def execute(self, cmd, frame):
            seen.append((cmd.verb, None if frame is None else Mapping.for_frame(frame).to_global(10, 10)))
            return type("R", (), {"error": errors.pop(0) if errors else None})()

    async def send(kind, **data):
        sent.append((kind, data))

    client._executor = Exec()
    monkeypatch.setattr(client, "_send_json", send)
    return client, seen, sent


def test_drive_pointer_commands_get_the_frame_mapping(monkeypatch):
    client, seen, sent = _drive_client(monkeypatch, [])
    asyncio.run(client._run_commands([{"cmd_id": "1", "line": "click 10 10", "mode": "drive"}]))
    assert seen == [("click", (21.0, 21.0))]  # the frame's geometry reached the executor
    assert sent[-1][1]["results"][0]["ok"] is True


def test_a_failed_command_stops_the_rest_of_the_batch(monkeypatch):
    client, seen, sent = _drive_client(monkeypatch, ["pointer command without a frame mapping"])
    cmds = [
        {"cmd_id": "1", "line": "click 10 10", "mode": "drive"},
        {"cmd_id": "2", "line": 'type "x"', "mode": "drive"},
    ]
    asyncio.run(client._run_commands(cmds))
    assert [v for v, _ in seen] == ["click"]  # the typing never ran
    results = sent[-1][1]["results"]
    assert results[0]["ok"] is False and results[1]["ok"] is False and "skipped" in results[1]["error"]


def test_push_to_talk_sends_the_release_point_with_the_end_event(monkeypatch):
    import freefall.winapp.session_client as sc

    client = BrainSessionClient(WinAppConfig(auto_serve=False))
    sent = []

    async def send(kind, **data):
        sent.append((kind, data))

    monkeypatch.setattr(client, "_send_json", send)
    monkeypatch.setattr(client, "_post_coro", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(sc, "_cursor_point", lambda: {"x": -300, "y": 40})  # a monitor left of the main one
    client._talk_bytes = 100
    assert client.end_audio() is True
    end = [d for k, d in sent if k == "input.audio.end"][0]
    assert end == {"pointer": {"x": -300, "y": 40}}


def test_double_escape_uses_a_kill_switch_method_that_exists():
    from freefall.safety.killswitch import KillSwitch

    ks = KillSwitch()
    assert not hasattr(ks, "stop") and callable(ks.trigger)  # the app calls trigger(), never stop()
    ks.trigger("Esc twice")
    assert ks.stopped


def test_bad_command_in_drive_stops_later_typing_in_batch(monkeypatch):
    client, seen, sent = _drive_client(monkeypatch, [])
    cmds = [
        {"cmd_id": "1", "line": "click 150 10", "mode": "drive"},
        {"cmd_id": "2", "line": 'type "x"', "mode": "drive"},
    ]
    asyncio.run(client._run_commands(cmds))
    assert seen == []
    results = sent[-1][1]["results"]
    assert results[0]["ok"] is False and results[0]["error"] == "bad_command"
    assert results[1]["ok"] is False and "skipped" in results[1]["error"]


def test_rejected_guide_command_stops_later_commands_in_batch(monkeypatch):
    client, seen, sent = _drive_client(monkeypatch, [])
    client.cfg.mode = "guide"
    cmds = [
        {"cmd_id": "1", "line": 'type "x"', "mode": "guide"},
        {"cmd_id": "2", "line": "box 10 10 20 20", "mode": "guide"},
    ]
    asyncio.run(client._run_commands(cmds))
    assert seen == []
    assert client.overlay.items == []
    results = sent[-1][1]["results"]
    assert results[0]["ok"] is False and results[0]["error"] == "bad_command"
    assert results[1]["ok"] is False and "skipped" in results[1]["error"]


def test_theme_tokens_and_buddy_state_mapping():
    from freefall.winapp import theme

    assert theme.SURFACE == "#FFFFFF"
    assert theme.SURFACE_SUNKEN == "#F2F3F5"
    assert theme.CANOPY == "#FF6233"
    assert theme.POPOVER_WIDTH == 360

    assert theme.buddy_state_from_task(confirming=True, listening=True) == "waiting"
    assert theme.buddy_state_from_task(listening=True, task_state="running") == "listening"
    assert theme.buddy_state_from_task(task_state="error") == "error"
    assert theme.buddy_state_from_task(task_state="stopped") == "paused"
    assert theme.buddy_state_from_task(task_state="done") == "done"
    assert theme.buddy_state_from_task(task_state="running") == "working"
    assert theme.buddy_state_from_task(live_on=True) == "listening"
    assert theme.buddy_state_from_task() == "idle"

    assert theme.buddy_colors("waiting") == (theme.HOLD, theme.HOLD)
    assert theme.buddy_colors("error") == (theme.CUTAWAY, theme.CUTAWAY)
    assert theme.buddy_colors("done") == (theme.CANOPY, theme.LANDED)

    assert theme.status_display("Connected", "idle") == ("Ready", theme.LANDED)
    assert theme.status_display("Connected", "working") == ("Working", theme.CANOPY)
    assert theme.status_display("Connecting...", "idle") == ("Connecting", theme.HOLD)
    assert theme.status_display("Brain unreachable", "idle") == ("Not reachable", theme.CUTAWAY)


def test_geometry_countdown_and_answer_blocks():
    from freefall.winapp import theme

    pts = theme.drop_polygon_points(28.0, steps=10)
    assert len(pts) == (1 + 11) * 2
    assert pts[0] == pytest.approx(3.0) and pts[1] == pytest.approx(3.0)

    rpts = theme.rounded_rect_points(0, 0, 100, 40, 10)
    assert len(rpts) == 24

    assert theme.countdown_arc_extent(10, 10) == pytest.approx(359.9)
    assert theme.countdown_arc_extent(5, 10) == pytest.approx(179.95)
    assert theme.countdown_arc_extent(0, 10) == 0.0
    assert theme.countdown_arc_extent(5, 0) == 0.0

    md = "## Summary\n- Open [Docs](https://example.com)\n```py\nx = 1\n```\nDone!"
    blocks = theme.parse_answer_blocks(md)
    assert [(b.kind, b.text) for b in blocks] == [
        ("heading", "Summary"),
        ("bullet", "Open Docs"),
        ("code", "x = 1"),
        ("paragraph", "Done!"),
    ]


def test_winapp_icon_asset_and_tray_resolver(monkeypatch, tmp_path):
    from PIL import Image

    from freefall.winapp import tray

    icon_path = tray.resolve_icon_path()
    assert icon_path is not None and icon_path.is_file()
    assert icon_path.name == "opskiee.ico"

    im = Image.open(icon_path)
    sizes = set(im.info.get("sizes", []))
    assert {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}.issubset(sizes)

    monkeypatch.setattr(tray, "_ICON_PATH", tmp_path / "missing.ico")
    assert tray.resolve_icon_path() is None


def test_voice_bar_state_machine_and_drag_position():
    from freefall.winapp.theme import VoiceBarState

    bar = VoiceBarState()
    assert not bar.visible and bar.display_text() == ""

    bar.on_speech_start()
    assert bar.visible and bar.state == "listening"
    bar.on_transcript("scroll down")
    assert bar.display_text() == "scroll down"

    bar.on_task_state("running", "Click Send")
    assert bar.state == "working" and bar.display_text() == "Click Send"

    bar.on_takeover()
    assert bar.paused_by_user and bar.state == "paused"
    assert "Paused" in bar.display_text()

    bar.resume()
    assert not bar.paused_by_user and bar.state == "working"

    pos = bar.remember_position(-50, 5000, 200, 80, 1920, 1080)
    assert pos == (8, 992)
    assert bar.position == (8, 992)


def test_takeover_releases_keys_and_notifies_and_pre_action_point_at(monkeypatch):
    takeovers: list[str] = []
    draws: list[int] = []
    released = {"n": 0}

    client, _seen, sent = _drive_client(monkeypatch, [])
    client.callbacks.on_takeover = lambda k: takeovers.append(k)
    client.callbacks.on_draw_update = lambda: draws.append(1)

    # Dry-run without live: takeover is ignored
    client.cfg.mode = "dry-run"
    assert client.handle_takeover("mouse") is False
    assert takeovers == []

    # Drive mode: takeover releases held keys, sends nack, and fires callback
    client.cfg.mode = "drive"
    monkeypatch.setattr(
        client._executor, "release_all", lambda: released.__setitem__("n", released["n"] + 1), raising=False
    )
    monkeypatch.setattr(client, "_post_coro", lambda coro: coro.close())
    assert client.handle_takeover("mouse") is True
    assert released["n"] == 1 and takeovers == ["mouse"]

    # Pre-action point_at highlight before click in _run_commands
    client.cfg.mode = "dry-run"
    asyncio.run(client._run_commands([{"cmd_id": "c1", "line": "click 40 25", "mode": "dry-run"}]))
    # 100x50 frame on a 200x100 display, including pixel-centre offset.
    assert any(it.kind == "point_at" and it.args["x"] == 81 and it.args["y"] == 51 for it in client.overlay.items)
    assert draws and sent[-1][0] == "computer.command.results"


def test_pill_lifecycle_autohide_and_pcm_level():
    import struct

    from freefall.winapp.theme import VoiceBarState, pcm_level

    clock = [100.0]
    bar = VoiceBarState(now=lambda: clock[0], auto_hide_s=1.6)
    assert not bar.visible and bar.state == "idle"

    # listening -> thinking -> working -> waiting -> done -> auto-hidden
    bar.on_speech_start()
    assert bar.visible and bar.state == "listening"
    bar.on_level(0.75)
    assert bar.level == 0.75

    bar.on_task_state("thinking", "Planning...")
    assert bar.state == "thinking" and bar.visible
    bar.on_task_state("running", "Click Send")
    assert bar.state == "working" and bar.visible
    bar.state = "waiting"
    assert bar.state == "waiting" and bar.visible

    bar.on_task_state("done")
    assert bar.state == "done" and bar.visible
    clock[0] = 101.0
    assert bar.tick() is False and bar.visible
    clock[0] = 101.7
    assert bar.tick() is True and bar.state == "idle" and not bar.visible

    # stopped / cancelled hides immediately
    bar.on_speech_start()
    bar.on_task_state("stopped")
    assert bar.state == "idle" and not bar.visible

    # pcm_level: silence vs loud PCM16
    assert pcm_level(b"\x00\x00" * 16) == 0.0
    loud = struct.pack("<16h", *([4000] * 16))
    assert 0.5 < pcm_level(loud) < 0.8


def test_autostart_hkcu_toggle_offline():
    from freefall.winapp.autostart import (
        APP_VALUE_NAME,
        RUN_KEY_PATH,
        is_autostart_enabled,
        set_autostart_enabled,
    )

    class MemReg:
        def __init__(self):
            self.store: dict[tuple[str, str], str] = {}

        def get_value(self, key_path: str, name: str) -> str | None:
            return self.store.get((key_path, name))

        def set_value(self, key_path: str, name: str, value: str) -> None:
            self.store[(key_path, name)] = value

        def delete_value(self, key_path: str, name: str) -> None:
            self.store.pop((key_path, name), None)

    reg = MemReg()
    assert is_autostart_enabled(reg) is False
    assert set_autostart_enabled(True, command='"C:\\OpenSkiee\\pythonw.exe" -m freefall.cli app', backend=reg) is True
    assert is_autostart_enabled(reg) is True
    assert reg.store[(RUN_KEY_PATH, APP_VALUE_NAME)] == '"C:\\OpenSkiee\\pythonw.exe" -m freefall.cli app'
    assert set_autostart_enabled(False, backend=reg) is False
    assert is_autostart_enabled(reg) is False


def test_single_instance_guard_and_wake_offline():
    from freefall.winapp.single_instance import SingleInstanceGuard

    class FakeMutex:
        def __init__(self):
            self.held: set[str] = set()
            self.closed: list[int] = []
            self.woken = 0
            self.next_h = 100

        def create_mutex(self, name: str) -> tuple[int, bool]:
            self.next_h += 1
            if name in self.held:
                return self.next_h, True
            self.held.add(name)
            return self.next_h, False

        def close_mutex(self, handle: int) -> None:
            self.closed.append(handle)

        def wake_existing(self) -> bool:
            self.woken += 1
            return True

    backend = FakeMutex()
    g1 = SingleInstanceGuard(backend=backend)
    g2 = SingleInstanceGuard(backend=backend)
    assert g1.acquire() is True
    assert g2.acquire() is False
    assert g2.signal_existing() is True and backend.woken == 1
    g1.release()
    assert len(backend.closed) == 2


def test_onboarding_state_and_wxs_installer_config(tmp_path):
    from pathlib import Path

    from freefall.winapp.onboarding import WinAppState, load_app_state, save_app_state

    p = tmp_path / "winapp-state.json"
    s0 = load_app_state(p)
    assert s0.onboarded is False and s0.theme_mode == "dark" and s0.show_tray_icon is True
    save_app_state(
        WinAppState(onboarded=True, theme_mode="light", show_tray_icon=False, window_geometry="1100x720+10+10"), p
    )
    s1 = load_app_state(p)
    assert s1.onboarded is True and s1.theme_mode == "light" and s1.show_tray_icon is False
    assert s1.window_geometry == "1100x720+10+10"

    wxs = Path(__file__).resolve().parents[1] / "clients" / "windows" / "packaging" / "Freefall.wxs"
    text = wxs.read_text(encoding="utf-8")
    for token in (
        'Name="OpenSkiee"',
        'Scope="perUser"',
        "LocalAppDataFolder",
        'System="no"',
        'Icon Id="OpenSkieeIcon"',
        'Property Id="ARPPRODUCTICON" Value="OpenSkieeIcon"',
        "OpenSkieeStartMenuShortcut",
        "OpenSkieeDesktopShortcut",
        "RemoveAutostartOnUninstall",
    ):
        assert token in text, token


def test_cloud_mascot_animations_glide_and_fallback(monkeypatch, tmp_path):
    from freefall.winapp import onboarding, secrets
    from freefall.winapp.cloud_mascot import GlideState, cloud_motion_offsets, cloud_png_path

    assert cloud_png_path() is not None and cloud_png_path().is_file()

    p_listen = cloud_motion_offsets("listening", 1.0, level=0.8)
    assert p_listen.glow_radius > 6.0 and p_listen.scale_x > 1.0
    p_sleep = cloud_motion_offsets("sleeping", 0.0)
    assert p_sleep.sleeping and p_sleep.blink_amt == 1.0
    p_rm = cloud_motion_offsets("listening", 1.0, level=0.8, reduce_motion=True)
    assert p_rm.dx == 0.0 and p_rm.dy == 0.0 and p_rm.glow_radius == 0.0

    g = GlideState(glide_s=0.2, hold_s=0.4)
    g.trigger((100.0, 500.0), (400.0, 200.0), 10.0)
    mid = g.position(10.1)
    assert mid is not None and 100.0 < mid[0] < 400.0
    assert g.position(10.3) == (400.0, 200.0)
    assert g.position(11.0) is None and not g.active

    # Legacy ~/.freefall/ fallback read for state + DPAPI keys
    legacy_s = tmp_path / "legacy_state.json"
    new_s = tmp_path / "opskiee_state.json"
    onboarding.save_app_state(onboarding.WinAppState(onboarded=True, theme_mode="light"), legacy_s)
    monkeypatch.setattr(onboarding, "DEFAULT_STATE_PATH", new_s)
    monkeypatch.setattr(onboarding, "LEGACY_STATE_PATH", legacy_s)
    loaded = onboarding.load_app_state(new_s)
    assert loaded.onboarded is True and loaded.theme_mode == "light"

    legacy_k = tmp_path / "legacy.dpapi"
    new_k = tmp_path / "opskiee.dpapi"
    ks_leg = secrets.KeyStore(legacy_k, protect=lambda b: b, unprotect=lambda b: b)
    ks_leg.save({"OPENAI_API_KEY": "sk-legacy"})
    monkeypatch.setattr(secrets, "DEFAULT_KEYS_PATH", new_k)
    monkeypatch.setattr(secrets, "LEGACY_KEYS_PATH", legacy_k)
    ks_new = secrets.KeyStore(new_k, protect=lambda b: b, unprotect=lambda b: b)
    assert ks_new.load() == {"OPENAI_API_KEY": "sk-legacy"}


def test_theme_palette_resolution_and_pill_easing():
    from freefall.winapp.theme import DARK_PALETTE, LIGHT_PALETTE, VoiceBarState, resolve_palette

    assert resolve_palette("light") == LIGHT_PALETTE
    assert resolve_palette("dark") == DARK_PALETTE
    assert resolve_palette("system", system_light=lambda: True) == LIGHT_PALETTE
    assert resolve_palette("system", system_light=lambda: False) == DARK_PALETTE

    bar = VoiceBarState()
    assert bar.show_stop is False
    bar.hovered = True
    assert bar.show_stop is True
    bar.hovered = False
    bar.on_takeover()
    assert bar.show_stop is True

    bar.on_speech_start()
    bar.on_level(0.9)
    bar.target_w = 220.0
    before_w = bar.current_w
    before_a = bar.alpha
    before_bars = list(bar.bar_levels)
    assert bar.step_animation(phase=2) is True
    assert before_w < bar.current_w < 220.0
    assert bar.alpha > before_a
    assert bar.bar_levels != before_bars

    from freefall.winapp.theme import INSTANT_COMMAND_GROUPS

    all_phrases = " ".join(p for _g, rows in INSTANT_COMMAND_GROUPS for _n, p in rows)
    assert "neeche scroll karo" in all_phrases and "chrome kholo" in all_phrases

    # pulse_demo shows hint and auto-hides after ~1.6s
    clock = [200.0]
    pbar = VoiceBarState(now=lambda: clock[0], auto_hide_s=1.6)
    pbar.pulse_demo("Hold Ctrl+Alt+Space")
    assert pbar.visible and pbar.state == "done" and pbar.display_text() == "Hold Ctrl+Alt+Space"
    clock[0] = 201.0
    assert pbar.tick() is False and pbar.visible
    clock[0] = 201.7
    assert pbar.tick() is True and not pbar.visible and pbar.state == "idle"


def test_parse_hotkey_vks():
    from freefall.winapp.audio_win import VK_CONTROL, VK_MENU, VK_SPACE, parse_hotkey_vks

    assert parse_hotkey_vks("Ctrl+Alt+Space") == (VK_CONTROL, VK_MENU, VK_SPACE)
    assert parse_hotkey_vks("Ctrl+Shift+K") == (VK_CONTROL, 0x10, ord("K"))
    assert parse_hotkey_vks("") == (VK_CONTROL, VK_MENU, VK_SPACE)


def test_hindi_scroll_matches_only_complete_requests():
    from freefall.instant import match

    for phrase in ("neeche scroll karo", "Niche scroll karo!", "नीचे स्क्रॉल करो।", "नीचे scroll करो"):
        assert match(phrase) == match("scroll down")
    assert match("neeche scroll karo and send email") is None
    assert match('type "neeche scroll karo"').text == "neeche scroll karo"


def test_pill_ignores_previous_task_replays():
    seen = []
    client = BrainSessionClient(WinAppConfig(), AppCallbacks(on_task=seen.append))
    for task_id, state in [(1, "active"), (1, "done"), (1, "done"), (2, "active"), (1, "done"), (2, "done")]:
        asyncio.run(client._handle_event({"type": "task.updated", "data": {"task_id": task_id, "state": state}}))
    assert [d["task_id"] for d in seen] == [1, 1, 2, 2]


def test_stop_during_highlight_skips_click(monkeypatch):
    client, seen, sent = _drive_client(monkeypatch, [])
    client.callbacks.on_draw_update = client._interrupted.set
    asyncio.run(client._run_commands([{"cmd_id": "1", "line": "click 20 10", "mode": "drive"}]))
    assert not seen
    assert sent[-1][1]["results"][0]["error"] == "Interrupted"


def test_whisper_language_hint():
    from freefall.audio.stt import make_stt

    assert make_stt("whisper:small", Config(stt_language="hi")).language_code == "hi"
    assert make_stt("whisper:small", Config(stt_language="auto")).language_code == ""
