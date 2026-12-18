"""Freefall Windows UI design tokens and pure state helpers.

Mirrors the macOS ``Theme.Palette``, ``BuddyState``, and ``AnswerBlock``
conventions (solid ``#1D1F26`` dark surfaces for reliable Tkinter rendering).
"""

from __future__ import annotations

import math
import re
import struct
import time
from dataclasses import dataclass, field
from typing import Callable

# Exact macOS light-mode Palette tokens (Theme.swift)
CANOPY = "#FF6233"
CANOPY_HI = "#FF8F61"
CANOPY_DEEP = "#E34A1C"
CANOPY_SOFT = "#FCEAE3"
SKY = "#5E9BFF"
HOLD = "#F2A600"
HOLD_DEEP = "#D48A00"
HOLD_SOFT = "#FEF6E0"
CUTAWAY = "#E3365A"
CUTAWAY_SOFT = "#FCE8EC"
LANDED = "#1FA971"
LANDED_SOFT = "#E4F7EE"

INK = "#15171C"
INK2 = "#5A606C"
INK3 = "#8C919C"

HAIRLINE = "#E5E7EB"
HAIRLINE_STRONG = "#D1D5DB"

SURFACE = "#FFFFFF"
SURFACE_SUNKEN = "#F2F3F5"
SURFACE_HOVER = "#E8EAEE"
TRANSPARENT_KEY = "#010203"


@dataclass(frozen=True)
class Palette:
    surface: str
    surface_sunken: str
    surface_hover: str
    canopy: str
    canopy_hi: str
    canopy_deep: str
    canopy_soft: str
    sky: str
    hold: str
    hold_deep: str
    hold_soft: str
    cutaway: str
    cutaway_soft: str
    landed: str
    landed_soft: str
    ink: str
    ink2: str
    ink3: str
    hairline: str
    hairline_strong: str


LIGHT_PALETTE = Palette(
    surface="#FFFFFF",
    surface_sunken="#F7F5F0",
    surface_hover="#EFECE6",
    canopy="#FF6233",
    canopy_hi="#FF8F61",
    canopy_deep="#E34A1C",
    canopy_soft="#FCEAE3",
    sky="#5E9BFF",
    hold="#F2A600",
    hold_deep="#D48A00",
    hold_soft="#FEF6E0",
    cutaway="#E3365A",
    cutaway_soft="#FCE8EC",
    landed="#1FA971",
    landed_soft="#E4F7EE",
    ink="#15171C",
    ink2="#5A606C",
    ink3="#8C919C",
    hairline="#E6E2DA",
    hairline_strong="#D6D1C7",
)

DARK_PALETTE = Palette(
    surface="#09090B",
    surface_sunken="#141418",
    surface_hover="#1C1C22",
    canopy="#FF6233",
    canopy_hi="#FF8F61",
    canopy_deep="#E34A1C",
    canopy_soft="#2D1B16",
    sky="#7EAFFF",
    hold="#FFBB2E",
    hold_deep="#E8A010",
    hold_soft="#2C2312",
    cutaway="#FF5577",
    cutaway_soft="#2F161D",
    landed="#38C98B",
    landed_soft="#142B22",
    ink="#F4F4F6",
    ink2="#8E8E98",
    ink3="#6B7280",
    hairline="#23232A",
    hairline_strong="#2E2E38",
)


def windows_prefers_light() -> bool:
    """Read Windows AppsUseLightTheme from HKCU; defaults to True."""
    import sys

    if sys.platform != "win32":
        return True
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return bool(val)
    except OSError:
        return True


def resolve_palette(theme_mode: str = "dark", system_light: Callable[[], bool] | None = None) -> Palette:
    """Resolve dark/light/system theme_mode into a Palette (dark first)."""
    mode = (theme_mode or "dark").strip().lower()
    if mode == "dark":
        return DARK_PALETTE
    if mode == "light":
        return LIGHT_PALETTE
    is_light = (system_light or windows_prefers_light)()
    return LIGHT_PALETTE if is_light else DARK_PALETTE


INSTANT_COMMAND_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "Scroll",
        [
            ("Scroll down / up", "scroll down · neeche scroll karo · नीचे स्क्रॉल करो"),
            ("Page down / up", "next page · ek page neeche · एक पेज नीचे"),
            ("Small / repeat scroll", "thoda neeche · dobara · थोड़ा और"),
        ],
    ),
    (
        "Tabs & Zoom",
        [
            ("Next / previous tab", "next tab · agla tab · पिछला टैब"),
            ("Zoom in / out", "zoom in · zoom badhao · ज़ूम कम करो"),
        ],
    ),
    (
        "Browser",
        [
            ("Find on page", "find · is page par dhundho · इस पेज पर ढूंढो"),
            ("Back / forward", "go back · wapas jao · आगे जाओ"),
            ("Reload / new tab", "reload · page refresh karo · naya tab kholo"),
        ],
    ),
    (
        "Click & Undo",
        [
            ("Click / double / right", "click · click karo · double click karo · क्लिक करो"),
            ("Undo", "undo · undo karo · पूर्ववत करो"),
        ],
    ),
    (
        "Open & Type",
        [
            ("Open app or link", "open Chrome · chrome kholo · chrome खोलो"),
            ("Type text", 'type "hello" · likho hello · लिखो hello'),
        ],
    ),
]

# Typography (Windows Segoe UI / Consolas equivalents of Theme.Typography)
FONT_TITLE = ("Segoe UI", 11, "bold")
FONT_HEADLINE = ("Segoe UI", 10, "bold")
FONT_BODY = ("Segoe UI", 10)
FONT_BUBBLE = ("Segoe UI", 10, "bold")
FONT_LABEL = ("Segoe UI", 9, "bold")
FONT_CALLOUT = ("Segoe UI", 9)
FONT_CAPTION = ("Segoe UI", 8)
FONT_MONO = ("Consolas", 9)
FONT_MONO_STRONG = ("Consolas", 9, "bold")

POPOVER_WIDTH = 360

MODE_META: list[tuple[str, str, str]] = [
    ("dry-run", "Dry-run", "Shows what it would do. Nothing is clicked."),
    ("background", "Background", "Acts in your apps while you keep working. Your pointer stays put."),
    ("drive", "Drive", "Uses your real mouse and keyboard. Move to take over."),
    ("guide", "Guide", "Explains, points and draws. You do the clicking; it never acts."),
]

KEY_FIELDS: list[tuple[str, str]] = [
    ("OPENAI_API_KEY", "OpenAI API Key (Voice STT & GPT models)"),
    ("OPENROUTER_API_KEY", "OpenRouter API Key (Gemini / Claude / GPT routing)"),
    ("ANTHROPIC_API_KEY", "Anthropic API Key"),
    ("GEMINI_API_KEY", "Google Gemini API Key (Planner & Live)"),
    ("DEEPGRAM_API_KEY", "Deepgram API Key (Streaming STT)"),
]

BUDDY_WORDS: dict[str, str] = {
    "idle": "",
    "listening": "Listening",
    "thinking": "Thinking",
    "working": "Working",
    "waiting": "Waiting for you",
    "paused": "Paused",
    "error": "Error",
    "done": "Done",
}


def buddy_state_from_task(
    *,
    listening: bool = False,
    task_state: str = "idle",
    confirming: bool = False,
    live_on: bool = False,
) -> str:
    """Map current app/task flags into a macOS BuddyState name."""
    if confirming:
        return "waiting"
    if listening:
        return "listening"
    low = (task_state or "idle").lower()
    if low == "error":
        return "error"
    if low in ("stopped", "cancelled", "paused"):
        return "paused"
    if low == "done":
        return "done"
    if low in ("thinking", "planning"):
        return "thinking"
    if low in ("running", "working", "acting"):
        return "working"
    if live_on:
        return "listening"
    return "idle"


def buddy_colors(state: str) -> tuple[str, str]:
    """Return (fill_color, dot_color) for a BuddyState."""
    if state in ("waiting", "paused"):
        return HOLD, HOLD
    if state == "error":
        return CUTAWAY, CUTAWAY
    if state == "done":
        return CANOPY, LANDED
    return CANOPY, CANOPY


def status_display(status_text: str, buddy_state: str) -> tuple[str, str]:
    """Return (label, dot_color) for the popover header status indicator."""
    low = (status_text or "").lower()
    if "error" in low or "closed" in low or "unreachable" in low:
        return ("Not reachable" if "unreachable" in low else "Error"), CUTAWAY
    if "starting" in low or "connecting" in low or "reconnect" in low:
        return "Connecting", HOLD
    if "connected" in low or "ready" in low:
        word = BUDDY_WORDS.get(buddy_state, "")
        if word and buddy_state != "done":
            return word, buddy_colors(buddy_state)[1]
        return "Ready", LANDED
    return "Not connected", INK3


def drop_polygon_points(size: float = 28.0, steps: int = 20) -> list[float]:
    """Return flattened [x0, y0, ...] polygon points for the Drop teardrop."""
    k = size / 28.0
    pts: list[float] = [3.0 * k, 3.0 * k]
    cx, cy, r = 16.0 * k, 16.0 * k, 9.0 * k
    a0 = math.atan2(7.34 - 16.0, 18.43 - 16.0)
    a1 = math.atan2(18.43 - 16.0, 7.34 - 16.0)
    # Sweep clockwise around the bottom-right arc (in screen y-down coords)
    if a1 < a0:
        a1 += 2.0 * math.pi
    for i in range(steps + 1):
        ang = a0 + (a1 - a0) * (i / steps)
        pts.extend([cx + r * math.cos(ang), cy + r * math.sin(ang)])
    return pts


def rounded_rect_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    """Return smoothed polygon points for ``Canvas.create_polygon(..., smooth=True)``."""
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    return [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]


def countdown_arc_extent(remaining: float, total: float) -> float:
    """Return arc extent in degrees (-360..0) for the confirmation ring."""
    if total <= 0:
        return 0.0
    frac = max(0.0, min(1.0, remaining / total))
    return 359.9 * frac


def pcm_level(pcm: bytes) -> float:
    """Return normalized [0.0, 1.0] RMS audio level from 16-bit PCM bytes."""
    n = len(pcm) // 2
    if n <= 0:
        return 0.0
    samples = struct.unpack(f"<{n}h", pcm[: n * 2])
    rms = math.sqrt(sum(s * s for s in samples) / n)
    return max(0.0, min(1.0, rms / 6500.0))


@dataclass(frozen=True)
class AnswerBlock:
    """Parsed block for AnswerCard rendering (links stripped for safety)."""

    kind: str  # "heading" | "bullet" | "code" | "paragraph"
    text: str


_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def strip_markdown_links(text: str) -> str:
    """Replace ``[label](url)`` with ``label`` so cards never render live links."""
    return _MD_LINK_RE.sub(r"\1", text)


def parse_answer_blocks(text: str) -> list[AnswerBlock]:
    """Parse answer text into headings, bullets, code, and paragraphs."""
    blocks: list[AnswerBlock] = []
    in_code = False
    code_lines: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if in_code:
                blocks.append(AnswerBlock("code", "\n".join(code_lines)))
                code_lines.clear()
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_lines.append(line)
            continue
        stripped = strip_markdown_links(line.strip())
        if not stripped:
            continue
        if stripped.startswith("#"):
            blocks.append(AnswerBlock("heading", stripped.lstrip("#").strip()))
        elif stripped.startswith(("- ", "* ", "• ")):
            blocks.append(AnswerBlock("bullet", stripped[2:].strip()))
        else:
            blocks.append(AnswerBlock("paragraph", stripped))
    if code_lines:
        blocks.append(AnswerBlock("code", "\n".join(code_lines)))
    return blocks


@dataclass
class VoiceBarState:
    """Offline state machine for the Wispr-style floating pill."""

    state: str = "idle"
    transcript: str = ""
    step_text: str = ""
    paused_by_user: bool = False
    hovered: bool = False
    position: tuple[int, int] | None = None
    level: float = 0.0
    bar_levels: list[float] = field(default_factory=lambda: [0.15, 0.15, 0.15, 0.15, 0.15])
    current_w: float = 112.0
    target_w: float = 112.0
    alpha: float = 0.0
    done_at: float | None = None
    auto_hide_s: float = 1.6
    now: Callable[[], float] = time.monotonic

    @property
    def visible(self) -> bool:
        return self.paused_by_user or self.state != "idle" or bool(self.transcript)

    @property
    def show_stop(self) -> bool:
        return self.hovered or self.paused_by_user or self.state in ("working", "thinking")

    def step_animation(self, phase: int = 0) -> bool:
        """Ease pill width, opacity, and 5 waveform bar levels."""
        changed = False
        target_alpha = 0.94 if self.visible else 0.0
        if abs(target_alpha - self.alpha) > 0.03:
            self.alpha += (target_alpha - self.alpha) * 0.35
            changed = True
        elif self.alpha != target_alpha:
            self.alpha = target_alpha
            changed = True

        if abs(self.target_w - self.current_w) > 0.8:
            self.current_w += (self.target_w - self.current_w) * 0.35
            changed = True
        elif self.current_w != self.target_w:
            self.current_w = self.target_w
            changed = True

        if self.state == "listening":
            base = max(0.16, self.level)
            for i in range(5):
                target = max(0.12, min(1.0, base * (0.45 + 0.55 * abs(math.sin(phase * 0.42 + i * 0.9)))))
                self.bar_levels[i] += (target - self.bar_levels[i]) * 0.38
            changed = True
        return changed

    def display_text(self) -> str:
        if self.paused_by_user:
            return "Paused — you took over"
        if self.state == "listening" and self.transcript:
            return self.transcript
        if self.step_text:
            return self.step_text
        if self.transcript:
            return self.transcript
        return BUDDY_WORDS.get(self.state, "")

    def on_speech_start(self) -> None:
        self.paused_by_user = False
        self.done_at = None
        self.level = 0.0
        self.state = "listening"

    def on_level(self, level: float) -> None:
        self.level = max(0.0, min(1.0, float(level)))

    def on_transcript(self, text: str) -> None:
        cleaned = (text or "").strip()
        if cleaned:
            self.transcript = cleaned

    def on_task_state(self, task_state: str, step_text: str = "") -> None:
        if step_text.strip():
            self.step_text = step_text.strip()
        low = (task_state or "idle").lower()
        if low in ("stopped", "cancelled", "idle"):
            self.paused_by_user = False
            self.done_at = None
            self.transcript = ""
            self.step_text = ""
            self.level = 0.0
            self.state = "idle"
            return
        if low == "done":
            self.paused_by_user = False
            self.done_at = self.now()
            self.level = 0.0
            self.state = "done"
            return
        if low == "error":
            self.paused_by_user = False
            self.done_at = None
            self.state = "error"
            return
        self.done_at = None
        self.state = buddy_state_from_task(
            task_state=low,
            confirming=(self.state == "waiting"),
        )

    def tick(self) -> bool:
        """Advance auto-hide timer; returns True if visibility/state changed."""
        if self.state == "done" and self.done_at is not None:
            if self.now() - self.done_at >= self.auto_hide_s:
                self.state = "idle"
                self.done_at = None
                self.transcript = ""
                self.step_text = ""
                return True
        return False

    def on_takeover(self) -> None:
        self.paused_by_user = True
        self.done_at = None
        self.state = "paused"

    def resume(self) -> None:
        self.paused_by_user = False
        if self.state == "paused":
            self.state = "working"

    def pulse_demo(self, message: str = "Hold Ctrl+Alt+Space") -> None:
        """Show a one-shot pill demo pulse that auto-hides after auto_hide_s."""
        self.paused_by_user = False
        self.transcript = ""
        self.step_text = message
        self.done_at = self.now()
        self.state = "done"

    def remember_position(self, x: int, y: int, bar_w: int, bar_h: int, screen_w: int, screen_h: int) -> tuple[int, int]:
        cx = max(8, min(x, max(8, screen_w - bar_w - 8)))
        cy = max(8, min(y, max(8, screen_h - bar_h - 8)))
        self.position = (cx, cy)
        return self.position

