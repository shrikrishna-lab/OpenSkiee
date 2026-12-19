"""Persistent Windows app state (~/.freefall/winapp-state.json)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_STATE_PATH = Path.home() / ".opskiee" / "winapp-state.json"
LEGACY_STATE_PATH = Path.home() / ".freefall" / "winapp-state.json"


@dataclass
class WinAppState:
    onboarded: bool = False
    theme_mode: str = "dark"  # dark (default) | light | system
    show_tray_icon: bool = True
    reduce_motion: bool = False
    window_geometry: str = ""
    pill_position: list[int] | None = None
    hotkey: str = "Ctrl+Alt+Space"
    language: str = "auto"
    stt: str = ""
    provider: str = ""


def load_app_state(path: Path = DEFAULT_STATE_PATH) -> WinAppState:
    src = path
    if not src.is_file() and path == DEFAULT_STATE_PATH and LEGACY_STATE_PATH.is_file():
        src = LEGACY_STATE_PATH
    if not src.is_file():
        return WinAppState()
    try:
        raw = json.loads(src.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return WinAppState()
        theme = str(raw.get("theme_mode", "dark"))
        if theme not in ("dark", "light", "system"):
            theme = "dark"
        pill_pos = raw.get("pill_position")
        if not (isinstance(pill_pos, list) and len(pill_pos) == 2 and all(isinstance(v, int) for v in pill_pos)):
            pill_pos = None
        state = WinAppState(
            onboarded=bool(raw.get("onboarded", False)),
            theme_mode=theme,
            show_tray_icon=bool(raw.get("show_tray_icon", True)),
            reduce_motion=bool(raw.get("reduce_motion", False)),
            window_geometry=str(raw.get("window_geometry", "")),
            pill_position=pill_pos,
            hotkey=str(raw.get("hotkey", "Ctrl+Alt+Space")),
            stt=str(raw.get("stt", "")),
            provider=str(raw.get("provider", "")),
            language=str(raw.get("language", "auto")),
        )
        if src == LEGACY_STATE_PATH and not path.exists():
            save_app_state(state, path)
        return state
    except Exception:
        return WinAppState()


def save_app_state(state: WinAppState, path: Path = DEFAULT_STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(state), indent=2), encoding="utf-8")
    tmp.replace(path)
