"""Freefall Windows UI: two surfaces only — The Pill (Skydive) and The App (OpenCode/Wispr)."""

from __future__ import annotations

import ctypes
import math
import queue
import sys
import time
import tkinter as tk
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

from PIL import Image, ImageTk

from .. import __version__
from ..audio import local_speech
from ..audio.stt import normalize_language
from .._win32 import ensure_dpi_aware
from .audio_win import MicRecorder, SpeechSpeaker, hotkey_down
from .autostart import is_autostart_enabled, set_autostart_enabled
from .cloud_mascot import CloudPose, CloudSpriteCache, cloud_motion_offsets
from .onboarding import WinAppState, load_app_state, save_app_state
from .overlay import DrawOverlayWindow, OverlayModel
from .secrets import KeyStore
from . import app_glass
from .studio import (
    GlassCard,
    Studio,
    _PillButton,
    _Toggle,
    _choice_bar,
    _glass_input,
    _keycap,
    _remove_trace,
)
from .session_client import AppCallbacks, BrainSessionClient, WinAppConfig
from .single_instance import SingleInstanceGuard
from .theme import (
    DARK_PALETTE,
    FONT_BODY,
    FONT_CALLOUT,
    FONT_CAPTION,
    FONT_HEADLINE,
    FONT_LABEL,
    FONT_MONO,
    FONT_MONO_STRONG,
    KEY_FIELDS,
    MODE_META,
    Palette,
    VoiceBarState,
    blend_hex,
    buddy_state_from_task,
    countdown_arc_extent,
    parse_answer_blocks,
    pcm_level,
    resolve_palette,
    rounded_rect_points,
)
from .dot_scope import (
    create_dot_scope,
    demo_loudness,
    dot_palette,
    RECORDING,
    PROCESSING,
    DONE,
    FAILED,
)
from .pill_chrome import button_image, card_image, chip_image, paste_centered
from .pill_hud import KEY_COLOR, KEY_RGB, HudUniforms, render_hud, render_scope_hud
from .tray import TrayIcon, resolve_icon_path


def set_app_user_model_id(app_id: str = "OpenSkiee.App") -> bool:
    if sys.platform != "win32":
        return False
    try:
        return ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id) == 0
    except Exception:
        return False


def _apply_noactivate(win: tk.Misc) -> None:
    if sys.platform != "win32":
        return
    try:
        win.update_idletasks()
        hwnd = win.winfo_id()
        target = ctypes.windll.user32.GetParent(hwnd) or hwnd
        gwl_exstyle = -20
        cur = ctypes.windll.user32.GetWindowLongW(target, gwl_exstyle)
        ctypes.windll.user32.SetWindowLongW(target, gwl_exstyle, cur | 0x00000080 | 0x08000000)
    except Exception:
        pass


def _style_win11(win: tk.Misc, pal: Palette) -> None:
    if sys.platform != "win32":
        return
    try:
        win.update_idletasks()
        hwnd = win.winfo_id()
        target = ctypes.windll.user32.GetParent(hwnd) or hwnd
        dwm = ctypes.windll.dwmapi
        c_int = ctypes.c_int

        def set_attr(attr: int, val: int) -> None:
            v = c_int(val)
            dwm.DwmSetWindowAttribute(target, attr, ctypes.byref(v), ctypes.sizeof(v))

        bg = pal.surface
        r, g, b = int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)
        dark = 1 if (r + g + b) < 380 else 0
        set_attr(20, dark)
        set_attr(33, 2)
        set_attr(35, (b << 16) | (g << 8) | r)
    except Exception:
        pass


def _bind_hover(widget: tk.Widget, normal_bg: str, hover_bg: str) -> None:
    widget.bind("<Enter>", lambda _e: widget.configure(bg=hover_bg), add="+")
    widget.bind("<Leave>", lambda _e: widget.configure(bg=normal_bg), add="+")


def _rounded_button(
    parent: tk.Misc,
    text: str,
    command: Callable[[], None],
    *,
    parent_bg: str,
    bg: str,
    hover_bg: str,
    fg: str,
    outline: str = "",
    radius: int = 8,
    padx: int = 14,
    height: int = 32,
    font: tuple[Any, ...] = FONT_LABEL,
) -> tk.Canvas:
    width = max(72, len(text) * 8 + padx * 2)
    cv = tk.Canvas(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
    state = {"hover": False, "pressed": False}

    def draw() -> None:
        cv.delete("all")
        fill = hover_bg if (state["hover"] or state["pressed"]) else bg
        inset = 2 if state["pressed"] else 1
        pts = rounded_rect_points(
            inset, inset, width - inset, height - inset, max(4, radius - (1 if state["pressed"] else 0))
        )
        cv.create_polygon(pts, fill=fill, outline=outline or fill, width=1, smooth=True)
        cv.create_text(width // 2, height // 2, text=text, fill=fg, font=font)

    def on_enter(_e) -> None:
        state["hover"] = True
        draw()

    def on_leave(_e) -> None:
        state["hover"] = False
        state["pressed"] = False
        draw()

    def on_press(_e) -> None:
        state["pressed"] = True
        draw()

    def on_release(e) -> None:
        was_pressed = state["pressed"]
        state["pressed"] = False
        draw()
        if was_pressed and 0 <= e.x <= width and 0 <= e.y <= height:
            command()

    cv.bind("<Enter>", on_enter)
    cv.bind("<Leave>", on_leave)
    cv.bind("<ButtonPress-1>", on_press)
    cv.bind("<ButtonRelease-1>", on_release)
    draw()
    return cv


class _SettingsRailItem(tk.Canvas):
    """Category row in the Settings rail: colored icon tile + label, glass selection."""

    def __init__(
        self,
        parent: tk.Misc,
        label: str,
        icon_kind: str,
        accent_top: str,
        accent_bottom: str,
        command: Callable[[], None],
        pal: Palette,
        *,
        selected: bool = False,
    ):
        super().__init__(
            parent,
            width=196,
            height=40,
            bg=pal.surface_sunken,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._label = label
        self._command = command
        self._pal = pal
        self._selected = bool(selected)
        self._hover = False
        self._cw = 196
        self._bg_photo: Any = None
        self._icon = app_glass.icon_tile(icon_kind, 26, accent_top, accent_bottom)
        self._icon_photo = ImageTk.PhotoImage(self._icon, master=self)
        self.pack(fill="x", pady=1)
        self.bind("<Configure>", self._on_cfg)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda _e: self._command())
        self._draw()

    def _on_cfg(self, evt: Any) -> None:
        self._cw = max(60, int(evt.width))
        self._draw()

    def _set_hover(self, on: bool) -> None:
        if self._hover != on:
            self._hover = on
            self._draw()

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        p = self._pal
        w, h = self._cw, 40
        if self._selected:
            fill, rim = p.rail_selected, p.rail_selected_rim
            self._paint_bg(w, h, fill, rim)
        elif self._hover:
            fill = blend_hex(p.surface_sunken, p.ink, 0.035)
            self._paint_bg(w, h, fill, fill)
        self.create_image(12, h / 2.0, image=self._icon_photo, anchor="w")
        col = p.ink if (self._selected or self._hover) else p.ink2
        font = ("Segoe UI Semibold", 10) if self._selected else ("Segoe UI", 10)
        self.create_text(47, h / 2.0, text=self._label, fill=col, font=font, anchor="w")

    def _paint_bg(self, w: int, h: int, fill: str, rim: str) -> None:
        img = app_glass.card_image(w, h, 10, fill, fill, rim, rim)
        self._bg_photo = ImageTk.PhotoImage(img, master=self)
        self.create_image(0, 0, image=self._bg_photo, anchor="nw")


def _make_rounded_container(
    parent: tk.Misc,
    *,
    outer_bg: str,
    fill_bg: str,
    border_col: str,
    radius: int = 14,
    padx: int = 20,
    pady: int = 16,
    width: int | None = None,
) -> tuple[tk.Canvas, tk.Frame]:
    kw: dict[str, Any] = {"bg": outer_bg, "highlightthickness": 0, "bd": 0}
    if width is not None:
        kw["width"] = width
    cv = tk.Canvas(parent, **kw)
    inner = tk.Frame(cv, bg=fill_bg)
    win_id = cv.create_window(padx, pady, window=inner, anchor="nw")

    def on_cfg(evt) -> None:
        w, h = max(40, evt.width), max(40, evt.height)
        cv.delete("bg_card")
        pts = rounded_rect_points(1, 1, w - 1, h - 1, radius)
        cv.create_polygon(pts, fill=fill_bg, outline=border_col, width=1, smooth=True, tags="bg_card")
        cv.tag_lower("bg_card")
        cv.itemconfigure(win_id, width=max(20, w - padx * 2), height=max(20, h - pady * 2))

    cv.bind("<Configure>", on_cfg)
    return cv, inner


def _draw_cloud_sprite(
    cv: tk.Canvas,
    cache: CloudSpriteCache,
    cx: float,
    cy: float,
    size: int,
    pose: CloudPose,
    accent: str = "#60A5FA",
) -> None:
    cv.delete("all")
    x = cx + pose.dx
    y = cy + pose.dy
    if pose.glow_radius > 0:
        r = size * 0.5 + pose.glow_radius * 0.45
        cv.create_oval(x - r, y - r, x + r, y + r, outline=accent, width=1.6)
    if pose.ripple_phase > 0:
        rr = size * 0.55 + pose.ripple_phase * 10.0
        cv.create_oval(x - rr, y - rr, x + rr, y + rr, outline="#93C5FD", width=1)
    sw = max(8, int(round(size * pose.scale_x)))
    sh = max(8, int(round(size * pose.scale_y)))
    sp = cache.get(sw, sh)
    if sp is not None:
        cv.create_image(int(round(x)), int(round(y)), image=sp, anchor="center")
    else:
        cv.create_oval(x - sw * 0.45, y - sh * 0.35, x + sw * 0.45, y + sh * 0.35, fill="#93C5FD", outline="")
    if pose.blink_amt >= 0.45:
        ew = max(2, int(sw * 0.12))
        ey = y + sh * 0.03
        for ex in (x - sw * 0.13, x + sw * 0.13):
            cv.create_line(ex - ew, ey, ex + ew, ey, fill="#1E3A5F", width=1.6, capstyle="round")
    if pose.sparkle:
        cv.create_text(x + sw * 0.44, y - sh * 0.36, text="✦", fill="#93C5FD", font=("Segoe UI", max(7, size // 4)))
    if pose.sleeping:
        cv.create_text(x + sw * 0.45, y - sh * 0.38, text="Zzz", fill="#9898A3", font=FONT_CAPTION)


@dataclass
class SessionRecord:
    started_at: str
    command: str
    result: str
    duration_s: float
    transcript: str = ""
    steps: list[str] = field(default_factory=list)


class ConfirmationPill:
    """Floating bottom-center capsule confirmation card with circular countdown ring."""

    def __init__(self, root: tk.Tk, pal: Palette = DARK_PALETTE):
        self.root = root
        self._pal = pal
        self.win: tk.Toplevel | None = None
        self._reply: Callable[[bool], None] | None = None
        self._timer_id: str | None = None
        self._deadline = 0.0
        self._total = 1.0
        self._ring_cv: tk.Canvas | None = None
        self._arc_id: int | None = None
        self._sec_id: int | None = None
        self._cd_lbl: tk.Label | None = None

    def set_palette(self, pal: Palette) -> None:
        self._pal = pal

    def show(
        self, summary: str, countdown_s: float, reply: Callable[[bool], None], *, anchor: tuple[int, int] | None = None
    ) -> None:
        self.dismiss(notify=False)
        pal = self._pal
        self._reply = reply
        self._total = max(1.0, float(countdown_s))
        self._deadline = time.monotonic() + self._total

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=pal.hairline_strong, padx=1, pady=1)

        pill = tk.Frame(win, bg=pal.surface_sunken, padx=12, pady=8)
        pill.pack(fill="both", expand=True)

        ring_cv = tk.Canvas(pill, width=24, height=24, bg=pal.surface_sunken, highlightthickness=0, bd=0)
        ring_cv.create_oval(2, 2, 22, 22, outline=pal.hairline_strong, width=2.2)
        self._arc_id = ring_cv.create_arc(
            2, 2, 22, 22, start=90, extent=359.9, style="arc", outline=pal.hold, width=2.2
        )
        self._sec_id = ring_cv.create_text(12, 12, text="", fill=pal.ink, font=FONT_MONO_STRONG)
        ring_cv.pack(side="left", padx=(0, 8))
        self._ring_cv = ring_cv

        tk.Label(
            pill, text=summary, bg=pal.surface_sunken, fg=pal.ink, font=FONT_LABEL, wraplength=280, anchor="w"
        ).pack(side="left")
        self._cd_lbl = tk.Label(pill, text="", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_CALLOUT)
        self._cd_lbl.pack(side="left", padx=8)

        tk.Frame(pill, bg=pal.hairline_strong, width=1, height=18).pack(side="left", padx=(0, 6))
        cancel_btn = tk.Button(
            pill,
            text="Cancel",
            command=lambda: self._respond(False),
            bg=pal.surface_hover,
            fg=pal.ink,
            relief="flat",
            padx=10,
            pady=3,
            font=FONT_LABEL,
            cursor="hand2",
        )
        cancel_btn.pack(side="left", padx=(0, 4))
        now_btn = tk.Button(
            pill,
            text="Now",
            command=lambda: self._respond(True),
            bg=pal.canopy,
            fg="#FFFFFF",
            relief="flat",
            padx=10,
            pady=3,
            font=FONT_LABEL,
            cursor="hand2",
        )
        now_btn.pack(side="left")

        win.bind("<Escape>", lambda _e: self._respond(False))
        win.bind("<Return>", lambda _e: self._respond(True))
        win.update_idletasks()
        w, h = min(560, max(300, win.winfo_reqwidth())), win.winfo_reqheight()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        px = max(12, min(anchor[0] - w // 2, sw - w - 12)) if anchor else (sw - w) // 2
        py = max(24, min(anchor[1] - h - 8, sh - h - 24)) if anchor else max(24, sh - h - 88)
        win.geometry(f"{w}x{h}+{px}+{py}")
        _style_win11(win, pal)
        _apply_noactivate(win)
        self.win = win
        self._tick()

    def _tick(self) -> None:
        if self.win is None or not self.win.winfo_exists():
            return
        rem = max(0.0, self._deadline - time.monotonic())
        secs = int(math.ceil(rem))
        if self._ring_cv is not None and self._arc_id is not None and self._sec_id is not None:
            self._ring_cv.itemconfigure(self._arc_id, extent=countdown_arc_extent(rem, self._total))
            self._ring_cv.itemconfigure(self._sec_id, text=str(secs))
        if self._cd_lbl is not None:
            self._cd_lbl.configure(text=f"in {secs} s")
        if rem <= 0:
            self._respond(False)
            return
        self._timer_id = self.root.after(100, self._tick)

    def _respond(self, allow: bool) -> None:
        cb = self._reply
        self.dismiss(notify=False)
        if cb is not None:
            cb(allow)

    def dismiss(self, notify: bool = False) -> None:
        if self._timer_id is not None:
            try:
                self.root.after_cancel(self._timer_id)
            except Exception:
                pass
            self._timer_id = None
        cb = self._reply
        self._reply = None
        self._ring_cv = None
        self._arc_id = None
        self._sec_id = None
        self._cd_lbl = None
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None
        if notify and cb is not None:
            cb(False)


class AnswerCardWindow:
    """Floating bottom-right AnswerCard for Guide / `answer` output."""

    def __init__(self, root: tk.Tk, pal: Palette = DARK_PALETTE):
        self.root = root
        self._pal = pal
        self.win: tk.Toplevel | None = None
        self._text = ""

    def set_palette(self, pal: Palette) -> None:
        self._pal = pal

    def show(self, text: str) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            self.dismiss()
            return
        self._text = cleaned
        self.dismiss()
        pal = self._pal
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=pal.hairline_strong, padx=1, pady=1)

        card = tk.Frame(win, bg=pal.surface_sunken, padx=14, pady=12)
        card.pack(fill="both", expand=True)
        hdr = tk.Frame(card, bg=pal.surface_sunken)
        hdr.pack(fill="x", pady=(0, 6))
        mark = tk.Canvas(hdr, width=18, height=18, bg=pal.surface_sunken, highlightthickness=0, bd=0)
        _draw_cloud_sprite(mark, CloudSpriteCache(), 9, 9, 16, CloudPose())
        mark.pack(side="left", padx=(0, 6))
        tk.Label(hdr, text="OpenSkiee", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_CAPTION).pack(side="left")
        tk.Button(
            hdr,
            text="✕",
            command=self.dismiss,
            bg=pal.surface_sunken,
            fg=pal.ink2,
            relief="flat",
            font=FONT_CALLOUT,
            cursor="hand2",
        ).pack(side="right")
        copy_btn = tk.Button(
            hdr,
            text="Copy",
            bg=pal.surface_hover,
            fg=pal.ink2,
            relief="flat",
            padx=8,
            pady=2,
            font=FONT_CAPTION,
            cursor="hand2",
        )
        copy_btn.configure(command=lambda: self._copy(copy_btn))
        copy_btn.pack(side="right", padx=(0, 6))

        body = tk.Text(
            card,
            bg=pal.surface_sunken,
            fg=pal.ink,
            font=FONT_BODY,
            wrap="word",
            bd=0,
            highlightthickness=0,
            width=44,
            height=min(14, max(3, cleaned.count("\n") + len(cleaned) // 46 + 1)),
        )
        body.tag_configure("heading", font=FONT_HEADLINE, foreground=pal.ink)
        body.tag_configure("bullet", font=FONT_BODY, foreground=pal.ink, lmargin1=10, lmargin2=20)
        body.tag_configure("code", font=FONT_MONO, foreground=pal.sky, background=pal.surface)
        body.tag_configure("para", font=FONT_BODY, foreground=pal.ink)
        blocks = parse_answer_blocks(cleaned)
        for idx, blk in enumerate(blocks or []):
            pfx = "\n" if idx > 0 else ""
            body.insert(
                "end",
                pfx + ("• " + blk.text if blk.kind == "bullet" else blk.text),
                blk.kind if blk.kind != "paragraph" else "para",
            )
        if not blocks:
            body.insert("1.0", cleaned, "para")
        body.configure(state="disabled")
        body.pack(fill="both", expand=True)

        win.update_idletasks()
        w, h = min(420, max(320, win.winfo_reqwidth())), win.winfo_reqheight()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        win.geometry(f"{w}x{h}+{max(16, sw - w - 24)}+{max(24, sh - h - 88)}")
        _style_win11(win, pal)
        _apply_noactivate(win)
        self.win = win

    def _copy(self, btn: tk.Button) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self._text)
            btn.configure(text="Copied")
            self.root.after(1200, lambda: btn.winfo_exists() and btn.configure(text="Copy"))
        except Exception:
            pass

    def dismiss(self) -> None:
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None


class FloatingPillWindow:
    """Surface 1: Hex Dot Scope HUD — dark rounded plate with braided oscilloscope trace."""

    def __init__(
        self,
        root: tk.Tk,
        *,
        on_stop: Callable[[], None],
        on_resume: Callable[[], None],
        on_position_save: Callable[[tuple[int, int]], None],
        on_submit: Callable[[str], None] | None = None,
        on_dismiss: Callable[[], None] | None = None,
        initial_pos: list[int] | None = None,
    ):
        self.root = root
        self._on_stop = on_stop
        self._on_resume = on_resume
        self._on_position_save = on_position_save
        self._on_submit = on_submit
        self._on_dismiss = on_dismiss
        self.mode = "dry-run"
        self.preview = ""
        self.bar = VoiceBarState(position=(initial_pos[0], initial_pos[1]) if initial_pos else None)
        self._scope = create_dot_scope()
        self._scope_ready = False
        self.reduce_motion = False
        self._win: tk.Toplevel | None = None
        self._cv: tk.Canvas | None = None
        self._entry: tk.Entry | None = None
        self._typing = False
        self._close_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._input_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._stop_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._resume_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._hover_btn: str | None = None
        self._pressed_btn: str | None = None
        self._drag_origin: tuple[int, int, int, int] | None = None
        self._pulse = 0
        self._last_tick = time.monotonic()
        self._hud_image = None
        self._frame_image = None
        self._hud_photo = None
        self._sub_font = None
        self._chip_font = None

    def set_level(self, level: float) -> None:
        self.bar.on_level(level)

    def pill_anchor(self) -> tuple[int, int] | None:
        if self._win is not None and self._win.winfo_exists():
            return (self._win.winfo_x() + self._win.winfo_width() // 2, self._win.winfo_y())
        if self.bar.position is not None:
            return (self.bar.position[0] + 100, self.bar.position[1])
        return None

    def set_state(self, state: str, *, step_text: str | None = None) -> None:
        if state == "idle":
            self.bar.on_task_state("idle")
        elif state == "done":
            self.bar.on_task_state("done", step_text or "")
        elif state == "listening":
            self.bar.on_speech_start()
        else:
            self.bar.state = state
            if step_text is not None:
                self.bar.step_text = step_text
        self.redraw()

    def set_transcript(self, text: str) -> None:
        self.bar.on_transcript(text)
        self.redraw()

    def set_takeover_paused(self) -> None:
        self.bar.on_takeover()
        self.redraw()

    def clear_takeover(self) -> None:
        self.bar.resume()
        self.redraw()

    def pulse_demo(self, message: str = "Hold Ctrl+Alt+Space") -> None:
        self.bar.pulse_demo(message)
        self.redraw()

    def reset_position(self) -> None:
        self.bar.position = None
        self.redraw()

    def tick(self) -> None:
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now

        # Advance dot scope simulation
        stage = self._pill_state_to_stage()
        if self.bar.paused_by_user:
            # Paused rests as a calm, quiet recording at full pill width; the
            # processing stage would collapse to 76pt and hide the trace.
            loudness = -44.0
        else:
            loudness = self.bar.level if self.bar.level > 0 else demo_loudness(now)
        visible = self.bar.visible
        reduce_motion = self.reduce_motion
        self._scope.advance(dt, stage=stage, loudness=loudness, visible=visible, reduce_motion=reduce_motion)
        self._scope_ready = True

        # VoiceBarState tick for alpha, width easing, etc.
        changed = self.bar.tick()
        if (
            changed
            or self.bar.step_animation(self._pulse)
            or self.bar.state in ("listening", "thinking", "working", "confirming", "waiting", "paused")
        ):
            self._pulse = (self._pulse + 1) % 24
            self.redraw()

    def _pill_state_to_stage(self) -> str:
        """Map VoiceBarState to Hex Dot Scope stage."""
        state = self.bar.state
        if self.bar.paused_by_user:
            return RECORDING  # calm resting trace at full width while paused
        if state == "listening":
            return RECORDING
        if state in ("thinking", "working", "confirming", "waiting"):
            return PROCESSING
        if state == "error":
            return FAILED
        if state == "done":
            return DONE
        return RECORDING  # idle -> resting (shows as recording but quiet)

    def _ensure_window(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            return
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=KEY_COLOR)
        if sys.platform == "win32":
            try:
                # Colour-key transparency only: no window-level -alpha, which
                # would override the colour key and paint an opaque black box.
                win.wm_attributes("-transparentcolor", KEY_COLOR)
            except tk.TclError:
                pass
        cv = tk.Canvas(win, bg=KEY_COLOR, highlightthickness=0, bd=0, cursor="arrow")
        cv.pack(fill="both", expand=True)
        cv.bind("<Motion>", self._on_motion)
        cv.bind("<ButtonPress-1>", self._on_press)
        cv.bind("<B1-Motion>", self._on_drag)
        cv.bind("<ButtonRelease-1>", self._on_release)
        cv.bind("<Enter>", lambda _e: self._set_hovered(True))
        cv.bind("<Leave>", lambda _e: self._set_hovered(False))
        self._win = win
        self._cv = cv
        _apply_noactivate(win)

    def _set_hovered(self, on: bool) -> None:
        changed = self.bar.hovered != on
        self.bar.hovered = on
        if not on:
            if self._hover_btn is not None:
                changed = True
            self._hover_btn = None
            self._pressed_btn = None
        if changed:
            self.redraw()

    def _hit_target(self, x: int, y: int) -> str | None:
        for name, rect in (
            ("close", self._close_rect),
            ("resume", self._resume_rect),
            ("stop", self._stop_rect),
        ):
            x1, y1, x2, y2 = rect
            if x1 <= x <= x2 and y1 <= y <= y2:
                return name
        ix1, iy1, ix2, iy2 = self._input_rect
        if ix1 <= x <= ix2 and iy1 <= y <= iy2 and self.bar.state in ("idle", "listening", "done"):
            return "input"
        return None

    def _on_motion(self, evt) -> None:
        hit = self._hit_target(evt.x, evt.y)
        if self._cv is not None:
            cur = "hand2" if hit in ("close", "stop", "resume") else ("xterm" if hit == "input" else "fleur")
            self._cv.configure(cursor=cur)
        if hit != self._hover_btn:
            self._hover_btn = hit
            self.redraw()

    def _open_inline_type(self) -> None:
        if self._cv is None or self._win is None or self._on_submit is None:
            return
        if self._entry is not None and self._entry.winfo_exists():
            self._entry.focus_force()
            return
        self._typing = True
        ent = tk.Entry(
            self._cv,
            bg="#18181D",
            fg="#F4F4F6",
            insertbackground="#F4F4F6",
            relief="flat",
            highlightthickness=0,
            bd=0,
            font=FONT_LABEL,
        )
        x1, y1, x2, y2 = self._input_rect
        ent.place(x=x1 + 4, y=(y1 + y2) // 2 - 10, width=max(80, x2 - x1 - 8), height=20)
        ent.focus_force()

        def submit(_e=None) -> None:
            txt = ent.get().strip()
            self._close_inline_type()
            if txt and self._on_submit is not None:
                self._on_submit(txt)

        ent.bind("<Return>", submit)
        ent.bind("<Escape>", lambda _e: self._close_inline_type())
        ent.bind("<FocusOut>", lambda _e: self._close_inline_type())
        self._entry = ent

    def _close_inline_type(self) -> None:
        self._typing = False
        if self._entry is not None:
            try:
                self._entry.destroy()
            except Exception:
                pass
            self._entry = None

    def _on_press(self, evt) -> None:
        hit = self._hit_target(evt.x, evt.y)
        if hit in ("close", "resume", "stop", "input"):
            self._drag_origin = None
            self._pressed_btn = hit
            self.redraw()
            return
        self._pressed_btn = None
        if self._win is not None:
            self._drag_origin = (evt.x_root, evt.y_root, self._win.winfo_x(), self._win.winfo_y())

    def _on_drag(self, evt) -> None:
        if self._drag_origin is None or self._win is None:
            return
        ox, oy, wx, wy = self._drag_origin
        pos = self.bar.remember_position(
            wx + (evt.x_root - ox),
            wy + (evt.y_root - oy),
            self._win.winfo_width(),
            self._win.winfo_height(),
            self.root.winfo_screenwidth(),
            self.root.winfo_screenheight(),
        )
        self._win.geometry(f"+{pos[0]}+{pos[1]}")

    def _on_release(self, evt) -> None:
        pressed = self._pressed_btn
        self._pressed_btn = None
        self._drag_origin = None
        if pressed is not None:
            hit = self._hit_target(evt.x, evt.y)
            if hit == pressed:
                if pressed == "close":
                    self._close_inline_type()
                    if self._on_dismiss is not None:
                        self._on_dismiss()
                    else:
                        self.bar.on_task_state("idle")
                        self.hide()
                    return
                if pressed == "resume":
                    self._on_resume()
                    return
                if pressed == "stop":
                    self._close_inline_type()
                    self._on_stop()
                    return
                if pressed == "input":
                    self._open_inline_type()
            self.redraw()
            return
        if self.bar.position is not None:
            self._on_position_save(self.bar.position)

    def redraw(self) -> None:
        if not self.bar.visible or not self._scope_ready:
            self.hide()
            return
        self._ensure_window()
        assert self._win is not None and self._cv is not None
        cv = self._cv
        cv.delete("all")

        bar = self.bar
        state = bar.state or "idle"
        paused = bool(bar.paused_by_user)
        if paused:
            state = "paused"
        prefix = "DRY-RUN" if self.mode == "dry-run" else self.mode.upper()

        # Secondary line under the capsule: live transcript, safety step, error, result
        sub_text = ""
        if paused:
            sub_text = "Paused — you have control"
        elif state == "listening":
            sub_text = bar.transcript.strip() or "Listening — speak now"
        elif state in ("thinking", "working", "confirming", "waiting"):
            sub_text = bar.step_text or (
                "Checking this action for safety…" if state in ("confirming", "waiting") else "Working…"
            )
        elif state == "error":
            sub_text = bar.error_text or "Something went wrong"
        elif state == "done":
            sub_text = self.preview or bar.transcript or "Done"
        elif state == "idle":
            sub_text = bar.transcript.strip()
        if sub_text:
            sub_text = sub_text.strip()
            # Keep the message readable but bounded; the card measures real pixels below.
            limit = 180
            if len(sub_text) > limit:
                sub_text = sub_text[: limit - 1].rstrip() + "…"

        # --- Render Hex Dot Scope HUD (native keyed renderer, ~few ms) ---
        pose = self._scope.pose()
        ss = 3
        fade = max(0.15, min(0.96, bar.alpha or 0.94))
        hud_img = render_scope_hud(self._scope, ss=ss, opacity=fade, key_rgb=KEY_RGB)
        if hud_img is None:
            # Pure-Python fallback: evaluate the shader at 1x, then key it out.
            pal = dot_palette(pose, dark=True)
            dots_attr = self._scope.dots
            dots = dots_attr() if callable(dots_attr) else dots_attr
            import numpy as np

            dots_arr = np.array(dots, dtype=np.float32)
            u = HudUniforms(pose, pal, self._scope.tuning)
            u.shadow = [0.0, 0.0, 0.0, 0.0]
            rgba = render_hud(u, dots_arr, ss=1)
            bg = Image.new("RGBA", rgba.size, (1, 2, 3, 255))
            bg.alpha_composite(rgba)
            hud_img = bg.convert("RGB")
        display_w, display_h = hud_img.size
        plate_w = float(pose.width)
        plate_h = float(pose.height)
        cy = display_h / 2.0

        # --- Typography: Apple-style system text + tinted state capsule ---
        sub_font_spec = ("Segoe UI", 10)
        chip_font_spec = ("Segoe UI Semibold", 8)
        if self._sub_font is None:
            from tkinter import font as tkfont

            try:
                families = set(tkfont.families(self.root))
            except tk.TclError:
                families = set()
            if "Segoe UI Semibold" not in families:
                chip_font_spec = ("Segoe UI", 8, "bold")
            self._sub_font = tkfont.Font(root=self.root, font=sub_font_spec)
            self._chip_font = tkfont.Font(root=self.root, font=chip_font_spec)

        if state == "error":
            accent, text_fill = "#FF6B6B", "#FFD4D4"
        elif paused:
            accent, text_fill = "#FFB454", "#F5F5F7"
        elif state == "done":
            accent, text_fill = "#4ADE80", "#F5F5F7"
        elif state == "listening":
            accent, text_fill = "#FF7A4D", "#F5F5F7"
        else:
            accent, text_fill = "#B8B8C2", "#F5F5F7"

        # --- Message card + chip geometry (measured before composing the frame) ---
        pad_x, pad_y = 14.0, 9.0
        chip_h = 20.0
        chip_pad_x = 9.0
        gap = 10.0
        card_w_i = card_h_i = 0
        chip_w_i = chip_h_i = 0
        card_left_i = card_top_i = chip_x = chip_y = text_x = text_y = text_wrap = 0
        if sub_text:
            wrap_max = 244.0
            natural = float(self._sub_font.measure(sub_text))
            text_w = min(wrap_max, max(40.0, natural))
            chip_w = float(self._chip_font.measure(prefix)) + 2.0 * chip_pad_x
            card_w = max(plate_w, chip_w + gap + text_w + 2.0 * pad_x)
            probe = cv.create_text(0, 0, text=sub_text, font=self._sub_font, width=int(text_w), anchor="nw")
            b = cv.bbox(probe) or (0, 0, 0, int(self._sub_font.metrics("linespace")))
            cv.delete(probe)
            text_h = float(b[3] - b[1])
            card_h = max(38.0, text_h + 2.0 * pad_y)
            card_w_i, card_h_i = int(round(card_w)), int(round(card_h))
            chip_w_i, chip_h_i = int(round(chip_w)), int(round(chip_h))
            card_top_i = int(round(cy + plate_h / 2.0 + 7.0))
            total_w = int(math.ceil(max(float(display_w), card_w + 2.0)))
            total_h = int(math.ceil(max(float(display_h), card_top_i + card_h_i + 6.0)))
            card_left_i = int(round(total_w / 2.0 - card_w_i / 2.0))
            chip_x = card_left_i + int(round(pad_x))
            chip_y = card_top_i + (card_h_i - chip_h_i) // 2
            text_x = chip_x + chip_w_i + int(round(gap))
            text_wrap = int(round(text_w))
            text_y = card_top_i + card_h_i / 2.0
        else:
            total_w = display_w
            total_h = display_h

        # Plate and control geometry in frame coordinates.
        hud_px = total_w // 2 - display_w // 2
        plate_left = hud_px + display_w / 2.0 - plate_w / 2.0
        plate_right = plate_left + plate_w
        close_cx = plate_left + 14.0
        close_cy = cy
        self._close_rect = (
            int(round(close_cx - 14)),
            int(round(close_cy - 14)),
            int(round(close_cx + 14)),
            int(round(close_cy + 14)),
        )

        btn_size = 22.0
        inset = 3.0
        ctrl_cx = plate_right - inset - btn_size / 2.0
        show_stop = bool(bar.show_stop) and not paused
        hit_r = btn_size / 2.0 + 2.0
        if show_stop:
            self._stop_rect = (
                int(round(ctrl_cx - hit_r)),
                int(round(cy - hit_r)),
                int(round(ctrl_cx + hit_r)),
                int(round(cy + hit_r)),
            )
        else:
            self._stop_rect = (0, 0, 0, 0)
        if paused:
            self._resume_rect = (
                int(round(ctrl_cx - hit_r)),
                int(round(cy - hit_r)),
                int(round(ctrl_cx + hit_r)),
                int(round(cy + hit_r)),
            )
        else:
            self._resume_rect = (0, 0, 0, 0)

        # Input rect for inline typing (between close and stop/resume)
        input_left = close_cx + 14.0 + 4.0
        if show_stop or paused:
            input_right = ctrl_cx - btn_size / 2.0 - 4.0
        else:
            input_right = plate_right - 14.0
        input_right = max(input_left + 60.0, input_right)
        self._input_rect = (
            int(round(input_left)),
            int(round(cy - 12)),
            int(round(input_right)),
            int(round(cy + 12)),
        )

        # --- Compose the frame: keyed HUD + Apple-style glass chrome + controls ---
        frame = Image.new("RGB", (total_w, total_h), (1, 2, 3))
        frame.paste(hud_img, (hud_px, 0))
        paste_centered(
            frame,
            button_image("close", self._hover_btn == "close", self._pressed_btn == "close"),
            close_cx,
            close_cy,
        )
        if show_stop:
            paste_centered(
                frame,
                button_image("stop", self._hover_btn == "stop", self._pressed_btn == "stop"),
                ctrl_cx,
                cy,
            )
        elif paused:
            paste_centered(
                frame,
                button_image("resume", self._hover_btn == "resume", self._pressed_btn == "resume"),
                ctrl_cx,
                cy,
            )
        if sub_text:
            card = card_image(card_w_i, card_h_i)
            frame.paste(card, (card_left_i, card_top_i), card.getchannel("A"))
            chip = chip_image(chip_w_i, chip_h_i, accent)
            frame.paste(chip, (chip_x, chip_y), chip.getchannel("A"))

        self._hud_image = hud_img
        self._frame_image = frame
        self._hud_photo = ImageTk.PhotoImage(frame, master=self.root)
        cv.create_image(0, 0, image=self._hud_photo, anchor="nw")

        if self._typing:
            ix1, iy1, ix2, iy2 = self._input_rect
            cv.create_polygon(
                rounded_rect_points(ix1 - 4, iy1 - 3, ix2 + 4, iy2 + 3, 10),
                fill="#1C1C21",
                outline="#3A3A42",
                width=1,
                smooth=True,
            )

        # Text on top of the composited glass (Tk shapes complex scripts well).
        if sub_text:
            cv.create_text(
                chip_x + chip_w_i / 2.0,
                chip_y + chip_h_i / 2.0,
                text=prefix,
                fill=accent,
                font=self._chip_font,
            )
            cv.create_text(
                text_x,
                text_y,
                text=sub_text,
                fill=text_fill,
                font=self._sub_font,
                width=text_wrap,
                anchor="w",
                justify="left",
            )

        sw_scr, sh_scr = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if self.bar.position is not None:
            gx, gy = self.bar.remember_position(
                self.bar.position[0], self.bar.position[1], total_w, total_h, sw_scr, sh_scr
            )
        else:
            gx, gy = max(12, (sw_scr - total_w) // 2), max(24, sh_scr - total_h - 28)
        self._win.geometry(f"{int(total_w)}x{int(total_h)}+{int(gx)}+{int(gy)}")
        self._win.deiconify()

    def hide(self) -> None:
        self._close_inline_type()
        self._close_rect = (0, 0, 0, 0)
        self._input_rect = (0, 0, 0, 0)
        self._stop_rect = (0, 0, 0, 0)
        self._resume_rect = (0, 0, 0, 0)
        if self._win is not None and self._win.winfo_exists():
            self._win.withdraw()

    def destroy(self) -> None:
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
            self._win = None
            self._cv = None


class FreefallDesktopApp(Studio):
    """Surface 2: Full OpenCode / Wispr Flow-style Desktop App (1100x720) + Onboarding."""

    def __init__(self, cfg: WinAppConfig | None = None, minimized: bool = False):
        self.cfg = cfg or WinAppConfig()
        self.minimized = minimized
        self.app_state: WinAppState = load_app_state()
        self.cfg.provider = self.cfg.provider or self.app_state.provider
        self.cfg.stt = self.cfg.stt or self.app_state.stt
        if not self.cfg.stt and local_speech.problem("whisper:small") is None:
            self.cfg.stt = "whisper:small"
        try:
            self.cfg.stt_language = self.cfg.stt_language or normalize_language(self.app_state.language)
        except ValueError:
            self.app_state.language = "auto"
        self.palette: Palette = resolve_palette(self.app_state.theme_mode)
        self.keystore = KeyStore()
        try:
            self.keys = self.keystore.load()
        except Exception:
            self.keys = {}

        try:
            ensure_dpi_aware()
        except RuntimeError:
            pass
        set_app_user_model_id("OpenSkiee.App")

        self.root = tk.Tk()
        self.root.title("OpenSkiee")
        icon_path = resolve_icon_path()
        if icon_path is not None:
            try:
                self.root.iconbitmap(default=str(icon_path))
            except tk.TclError:
                pass
        self.root.configure(bg=self.palette.surface)
        self.root.minsize(900, 600)
        self.root.protocol("WM_DELETE_WINDOW", self._hide)

        self._ui_q: queue.Queue[Callable[[], None]] = queue.Queue()
        self._sessions: deque[SessionRecord] = deque(maxlen=50)
        self._logs: deque[str] = deque(maxlen=160)
        self._active_page = "home"
        self._settings_tab = "General"
        self._live_on = False
        self._hotkey_held = False
        self._ptt_active = False
        self._ptt_mouse = False
        self._quit_flag = False
        self._status_text = "Starting..."
        self._provider_label = ""
        self._active_task = ""
        self._active_state = "idle"
        self._active_steps: list[str] = []
        self._task_started_at = 0.0
        self._last_reply = ""
        self._last_error = ""
        self._mic_test_note = ""
        self._search_q = ""
        self._expanded_idx: int | None = None
        self._drive_prompt_open = False
        self._sprites = CloudSpriteCache()
        self._hero_hover = False
        self._onboard_t0 = 0.0
        self._side_mark_cv: tk.Canvas | None = None
        self._hero_mark_cv: tk.Canvas | None = None
        self._onboard_cv: tk.Canvas | None = None

        self.mic = MicRecorder()
        self.speaker = SpeechSpeaker()
        self.overlay_win = DrawOverlayWindow(self.root, OverlayModel())
        self.overlay_win.reduce_motion = self.app_state.reduce_motion
        self.confirm_pill = ConfirmationPill(self.root, self.palette)
        self.answer_card = AnswerCardWindow(self.root, self.palette)
        self.pill = FloatingPillWindow(
            self.root,
            on_stop=self._stop_active,
            on_resume=self._resume_after_takeover,
            on_position_save=self._save_pill_pos,
            on_submit=self._run_text_command,
            on_dismiss=self._dismiss_pill,
            initial_pos=self.app_state.pill_position,
        )
        self.pill.mode = self.cfg.mode
        self.pill.reduce_motion = self.app_state.reduce_motion

        self.client = self._make_client()
        self.overlay_win.model = self.client.overlay

        self._tray = TrayIcon(
            on_open=lambda: self._post(self._show_app),
            on_listen=lambda: self._post(self._trigger_listen_from_ui),
            on_stop=lambda: self._post(self._stop_active),
            on_quit=lambda: self._post(self.quit),
            on_wake=lambda: self._post(self._show_app),
            visible=self.app_state.show_tray_icon,
        )

        self._nav_btns: dict[str, tk.Button] = {}
        self._content: tk.Frame | None = None
        self._side_mic_lbl: tk.Label | None = None
        self._side_model_lbl: tk.Label | None = None

        self._restore_geometry()
        self._build_shell()
        _style_win11(self.root, self.palette)

        if not self.app_state.onboarded:
            self._show_app()
            self._render_onboarding(0)
        elif self.minimized:
            self.root.withdraw()
        else:
            self._show_app()

    def _restore_geometry(self) -> None:
        if self.app_state.window_geometry:
            self.root.geometry(self.app_state.window_geometry)
            return
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = min(1100, sw - 80), min(720, sh - 80)
        self.root.geometry(f"{w}x{h}+{max(20, (sw - w) // 2)}+{max(20, (sh - h) // 2)}")

    def _save_pill_pos(self, pos: tuple[int, int]) -> None:
        self.app_state.pill_position = [pos[0], pos[1]]
        save_app_state(self.app_state)

    def _make_client(self) -> BrainSessionClient:
        cbs = AppCallbacks(
            on_status=lambda s: self._post(lambda s=s: self._on_status(s)),
            on_label=lambda l: self._post(lambda l=l: self._on_label(l)),
            on_log=lambda m: self._post(lambda m=m: self._on_log(m)),
            on_say=lambda t: self._post(lambda t=t: self._on_say(t)),
            on_draw_update=lambda: self._post(self.overlay_win.redraw),
            on_answer=lambda t: self._post(lambda t=t: self.answer_card.show(t)),
            on_confirm=lambda cid, sm, cd, r: self._post(
                lambda cid=cid, sm=sm, cd=cd, r=r: self._on_confirm(sm, cd, r)
            ),
            on_live_state=lambda d: self._post(lambda d=d: self._on_live_state(d)),
            on_live_transcript=lambda role, text, final: self._post(
                lambda r=role, t=text, f=final: self._on_transcript(r, t, f)
            ),
            on_task=lambda d: self._post(lambda d=d: self._on_task(d)),
            on_error=lambda code, msg: self._post(lambda c=code, m=msg: self._on_error(c, m)),
            on_takeover=lambda kind: self._post(lambda k=kind: self._on_takeover(k)),
        )
        return BrainSessionClient(self.cfg, cbs, keys=self.keys)

    def _post(self, fn: Callable[[], None]) -> None:
        self._ui_q.put(fn)

    def _test_mic(self) -> None:
        if self._ptt_active:
            return
        ok = self.mic.start()
        if ok:
            backend = getattr(self.mic, "backend", "winmm")
            self.mic.stop()
            self._last_error = ""
            self._mic_test_note = f"Mic ready ({backend})"
        else:
            self._mic_test_note = "No microphone detected"
        if self._active_page == "home" and self.root.state() != "withdrawn":
            self._render_home()

    def _dismiss_error(self) -> None:
        self._last_error = ""
        if self._active_page == "home" and self.root.state() != "withdrawn":
            self._render_home()

    def _render_settings(self) -> None:
        root = self._clear_content()
        pal = self.palette
        try:
            self._viewport.yview_moveto(0)
        except Exception:
            pass

        page = tk.Frame(root, bg=pal.surface_sunken)
        page.pack(fill="both", expand=True)
        page.grid_columnconfigure(1, weight=1)

        def _label(parent: tk.Misc, text: str, *, bg: str, fg: str, font: Any, **kw: Any) -> tk.Label:
            return tk.Label(
                parent,
                text=text,
                bg=bg,
                fg=fg,
                font=font,
                bd=0,
                padx=0,
                pady=0,
                highlightthickness=0,
                **kw,
            )

        # ===== SETTINGS CATEGORY RAIL (macOS System Settings style) =====
        rail = tk.Frame(page, bg=pal.surface_sunken)
        rail.grid(row=0, column=0, sticky="nw", padx=(0, 26))
        tab_defs = (
            ("General", "gear", "#A3A3AC", "#6E6E77"),
            ("Voice", "mic", "#4AA8FF", "#0A6FE0"),
            ("Models", "models", "#D084FF", "#9B3BE0"),
            ("Safety", "safety", "#FFBC4D", "#F08A00"),
            ("About", "about", "#55E082", "#1FAE4C"),
        )
        self._settings_tab_buttons = {}

        def pick_tab(t: str) -> None:
            self._settings_tab = t
            self._render_settings()

        _label(
            rail,
            text="CATEGORIES",
            bg=pal.surface_sunken,
            fg=pal.ink3,
            font=("Segoe UI Semibold", 8),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(6, 8))
        for tname, icon_kind, c_top, c_bot in tab_defs:
            item = _SettingsRailItem(
                rail,
                tname,
                icon_kind,
                c_top,
                c_bot,
                lambda t=tname: pick_tab(t),
                pal,
                selected=(self._settings_tab == tname),
            )
            self._settings_tab_buttons[tname] = item
        _label(
            rail,
            text=f"OpenSkiee v{__version__}",
            bg=pal.surface_sunken,
            fg=pal.ink3,
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x", padx=12, pady=(18, 0))

        # ===== RIGHT PANE =====
        main = tk.Frame(page, bg=pal.surface_sunken)
        main.grid(row=0, column=1, sticky="nsew")

        tab = self._settings_tab
        tab_subtitles = {
            "General": "Hotkey, startup, appearance and workspace actions.",
            "Voice": "Language, spoken replies and microphone check.",
            "Models": "Provider routing and encrypted API keys.",
            "Safety": "Execution mode and confirmation before risky actions.",
            "About": "Version and license information.",
        }
        head = tk.Frame(main, bg=pal.surface_sunken)
        head.pack(fill="x", pady=(0, 10))
        hleft = tk.Frame(head, bg=pal.surface_sunken)
        hleft.pack(side="left", fill="x", expand=True)
        _label(
            hleft,
            text=tab,
            bg=pal.surface_sunken,
            fg=pal.ink,
            font=("Segoe UI", 17, "bold"),
            anchor="w",
        ).pack(fill="x")
        _label(
            hleft,
            text=tab_subtitles.get(tab, ""),
            bg=pal.surface_sunken,
            fg=pal.glass_muted,
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(fill="x", pady=(1, 0))
        if tab != "About":
            _PillButton(
                head,
                "Save Changes",
                lambda: save_all(),
                pal=pal,
                accent=True,
                font=("Segoe UI Semibold", 10),
                height=34,
                padx=18,
                radius=10,
            ).pack(side="right", anchor="n", pady=(3, 0))

        card_bg = pal.glass_card

        def secondary_btn(parent: tk.Misc, text: str, command: Callable[[], None], **kw: Any) -> _PillButton:
            fill = blend_hex(card_bg, pal.ink, 0.065)
            return _PillButton(
                parent,
                text,
                command,
                pal=pal,
                bg=fill,
                hover=blend_hex(card_bg, pal.ink, 0.13),
                fg=pal.ink,
                border=pal.glass_rim_top,
                font=("Segoe UI", 9),
                height=30,
                padx=14,
                radius=9,
                **kw,
            )

        def section(title: str, footer: str = "") -> tk.Frame:
            wrap = tk.Frame(main, bg=pal.surface_sunken)
            wrap.pack(fill="x", pady=(0, 10))
            if title:
                _label(
                    wrap,
                    text=title,
                    bg=pal.surface_sunken,
                    fg=pal.ink2,
                    font=("Segoe UI Semibold", 9),
                    anchor="w",
                ).pack(fill="x", padx=4, pady=(0, 4))
            card = GlassCard(wrap, pal, padx=16, pady=4, radius=15)
            card.pack(fill="x")
            if footer:
                _label(
                    wrap,
                    text=footer,
                    bg=pal.surface_sunken,
                    fg=pal.glass_muted,
                    font=("Segoe UI", 8),
                    anchor="w",
                    justify="left",
                    wraplength=500,
                ).pack(fill="x", padx=6, pady=(4, 0))
            return card.inner

        def row(
            parent: tk.Misc,
            title: str,
            description: str = "",
            *,
            last: bool = False,
            desc_fg: str | None = None,
        ) -> tuple[tk.Frame, tk.Frame, tk.Frame, tk.Label]:
            r = tk.Frame(parent, bg=card_bg)
            r.pack(fill="x")
            # Pack the control column first so it always keeps its natural width;
            # the text column then wraps into whatever space remains.
            right = tk.Frame(r, bg=card_bg)
            right.pack(side="right", padx=(0, 2), pady=(9, 9))
            left = tk.Frame(r, bg=card_bg)
            left.pack(side="left", fill="x", expand=True, padx=(2, 12), pady=(6, 6))
            _label(
                left,
                text=title,
                bg=card_bg,
                fg=pal.ink,
                font=("Segoe UI Semibold", 10),
                anchor="w",
            ).pack(fill="x")
            desc = _label(
                left,
                text=description,
                bg=card_bg,
                fg=desc_fg or pal.glass_muted,
                font=("Segoe UI", 9),
                anchor="w",
                justify="left",
                wraplength=280,
            )
            if description:
                desc.pack(fill="x", pady=(2, 0))

            def _fit_wrap(event: tk.Event, lbl: tk.Label = desc) -> None:
                try:
                    lbl.configure(wraplength=max(140, int(event.width) - 2))
                except tk.TclError:
                    pass

            left.bind("<Configure>", _fit_wrap)
            if not last:
                tk.Frame(parent, bg=pal.glass_divider, height=1).pack(fill="x")
            return r, left, right, desc

        # Variables
        autostart_var = tk.BooleanVar(value=is_autostart_enabled())
        tray_var = tk.BooleanVar(value=self.app_state.show_tray_icon)
        reduce_var = tk.BooleanVar(value=self.app_state.reduce_motion)
        theme_var = tk.StringVar(value=self.app_state.theme_mode)
        speak_var = tk.BooleanVar(value=self.cfg.speak_replies)
        hotkey_var = tk.StringVar(value=self.app_state.hotkey)
        lang_var = tk.StringVar(value=self.app_state.language)
        prov_var = tk.StringVar(value=self.cfg.provider)
        stt_var = tk.StringVar(value=self.cfg.stt)
        dec_var = tk.StringVar(value=self.cfg.decider)
        conf_var = tk.BooleanVar(value=self.cfg.confirmations)
        mode_var = tk.StringVar(value=self.cfg.mode)
        new_key_vars = {env: tk.StringVar(value="") for env, _ in KEY_FIELDS}

        if tab == "General":
            # ---- Hold to Talk ----
            inner = section("Hold to Talk")
            _r, _l, right, _d = row(
                inner,
                "Global hotkey",
                "Hold the shortcut anywhere to summon the floating pill and speak.",
                last=True,
            )
            _choice_bar(
                right,
                hotkey_var,
                ("Ctrl+Alt+Space", "Ctrl+Shift+F8", "Ctrl+Alt+V"),
                pal,
                font=FONT_CALLOUT,
                height=30,
                padx=13,
            ).pack()

            # ---- Startup & Motion ----
            inner = section("Startup & Motion")
            _r, _l, right, _d = row(inner, "Launch at Windows startup", "Start quietly with Windows")
            _Toggle(right, autostart_var, pal=pal, blue_accent=True).pack()
            _r, _l, right, _d = row(inner, "Show system tray icon", "Quick access to open, listen, stop or quit")
            _Toggle(right, tray_var, pal=pal, blue_accent=True).pack()
            _r, _l, right, _d = row(
                inner,
                "Reduce motion",
                "Disable floating pill and cloud animations",
                last=True,
            )
            _Toggle(right, reduce_var, pal=pal, blue_accent=True).pack()

            # ---- Appearance ----
            inner = section("Appearance")
            _r, _l, right, _d = row(
                inner,
                "Color scheme",
                "Choose Dark, Light, or match Windows.",
                last=True,
            )
            _choice_bar(
                right,
                theme_var,
                (("dark", "Dark"), ("light", "Light"), ("system", "System")),
                pal,
                font=FONT_CALLOUT,
                height=30,
                padx=13,
            ).pack()

            # ---- Actions ----
            inner = section("Actions")
            _r, _l, right, _d = row(
                inner,
                "Workspace actions",
                "Reset pill position or replay onboarding.",
                last=True,
            )
            secondary_btn(
                right,
                "Reset Pill Position",
                lambda: (self.pill.reset_position(), self._save_pill_pos((0, 0))),
            ).pack(side="left", padx=(0, 8))
            secondary_btn(right, "Run Onboarding", lambda: self._render_onboarding(0)).pack(side="left")

        elif tab == "Voice":
            # ---- Recognition ----
            inner = section("Recognition")
            _r, _l, right, _d = row(
                inner,
                "Language",
                "Use auto, hi (Hindi) or en (English).",
            )
            _glass_input(right, pal, lang_var, width=168, placeholder="auto").pack()
            _r, _l, right, _d = row(
                inner,
                "Speak replies aloud",
                "Read assistant replies with Windows speech",
                last=True,
            )
            _Toggle(right, speak_var, pal=pal, blue_accent=True).pack()

            # ---- Microphone ----
            note_txt = self._mic_test_note or "Check that Windows can open your microphone."
            note_col = (
                pal.landed
                if "ready" in note_txt.lower()
                else (pal.cutaway if "no microphone" in note_txt.lower() else pal.glass_muted)
            )
            inner = section(
                "Microphone",
                footer="OpenSkiee uses your default Windows input device. If no microphone is found, check Windows Settings › Privacy & security › Microphone.",
            )
            _r, _l, right, note = row(
                inner,
                "Test your microphone",
                note_txt,
                last=True,
                desc_fg=note_col,
            )

            def test_mic() -> None:
                if self._ptt_active:
                    return
                ok = self.mic.start()
                if ok:
                    backend = getattr(self.mic, "backend", "winmm")
                    self.mic.stop()
                    self._last_error = ""
                    self._mic_test_note = f"Microphone ready ({backend})"
                    new_txt, new_col = self._mic_test_note, pal.landed
                else:
                    self._mic_test_note = "No microphone detected"
                    new_txt, new_col = self._mic_test_note, pal.cutaway
                try:
                    note.configure(text=new_txt, fg=new_col)
                except Exception:
                    pass

            secondary_btn(right, "Test Microphone", test_mic).pack()

        elif tab == "Models":
            # ---- Routing ----
            inner = section(
                "Routing",
                footer="Applied after Save Changes; OpenSkiee reconnects to the brain automatically.",
            )
            for i, (field_label, var, desc) in enumerate(
                (
                    ("Provider", prov_var, "Model gateway used for replies."),
                    ("Speech-to-text", stt_var, "Engine that transcribes your voice."),
                    ("Task decider", dec_var, "Planner that chooses what to do next."),
                )
            ):
                _r, _l, right, _d = row(inner, field_label, desc, last=(i == 2))
                _glass_input(right, pal, var, width=214, font=FONT_CALLOUT, placeholder="auto").pack()

            # ---- API Keys ----
            keys_wrap = tk.Frame(main, bg=pal.surface_sunken)
            keys_wrap.pack(fill="x", pady=(0, 10))
            khead = tk.Frame(keys_wrap, bg=pal.surface_sunken)
            khead.pack(fill="x", padx=4, pady=(0, 4))
            _label(
                khead,
                text="API Keys",
                bg=pal.surface_sunken,
                fg=pal.ink2,
                font=("Segoe UI Semibold", 9),
            ).pack(side="left")
            _label(
                khead,
                text="DPAPI encrypted  ·  never displayed",
                bg=pal.surface_sunken,
                fg=pal.glass_muted,
                font=("Segoe UI", 8),
            ).pack(side="right")
            keys_card = GlassCard(keys_wrap, pal, padx=16, pady=4, radius=15)
            keys_card.pack(fill="x")
            keys_inner = keys_card.inner
            for idx, (env_name, label) in enumerate(KEY_FIELDS):
                if "(" in label and label.endswith(")"):
                    short, usage = label.split("(", 1)
                    short, usage = short.strip(), usage[:-1].strip()
                else:
                    short, usage = label.strip(), "Stored locally and encrypted on this PC."
                _r, _l, right, _d = row(
                    keys_inner,
                    short,
                    usage,
                    last=(idx == len(KEY_FIELDS) - 1),
                )
                saved = bool(self.keys.get(env_name))
                _PillButton(
                    right,
                    "Saved" if saved else "Not set",
                    None,
                    pal=pal,
                    bg=pal.landed_soft if saved else blend_hex(card_bg, pal.ink, 0.06),
                    border=blend_hex(pal.landed_soft, pal.landed, 0.25) if saved else pal.glass_rim_top,
                    fg=pal.landed if saved else pal.glass_muted,
                    font=FONT_CAPTION,
                    height=24,
                    padx=9,
                    radius=7,
                ).pack(side="left", padx=(0, 8))
                _glass_input(
                    right,
                    pal,
                    new_key_vars[env_name],
                    width=170,
                    font=FONT_MONO,
                    show="•",
                    placeholder="Add key…",
                ).pack(side="left")

        elif tab == "Safety":
            # ---- Execution Mode ----
            mode_desc = {k: d for k, _t, d in MODE_META}
            inner = section("Execution Mode")
            _r, _l, right, _d = row(inner, "Mode", "How OpenSkiee acts inside your apps.")
            _choice_bar(
                right,
                mode_var,
                [("dry-run", "Dry-run"), ("drive", "Drive"), ("guide", "Guide")],
                pal,
                font=FONT_CALLOUT,
                height=30,
                padx=13,
            ).pack()
            mode_note = _label(
                inner,
                text=mode_desc.get(mode_var.get(), ""),
                bg=card_bg,
                fg=pal.glass_muted,
                font=("Segoe UI", 9),
                anchor="w",
                justify="left",
                wraplength=470,
            )
            mode_note.pack(fill="x", padx=2, pady=(0, 10))

            def paint_desc(*_a: Any) -> None:
                try:
                    mv = mode_var.get()
                except Exception:
                    return
                for k, _t, dsc in MODE_META:
                    if k == mv:
                        try:
                            mode_note.configure(text=dsc)
                        except Exception:
                            pass
                        return

            trace_id = mode_var.trace_add("write", paint_desc)
            mode_note.bind(
                "<Destroy>",
                lambda e, tid=trace_id: _remove_trace(mode_var, tid) if e.widget is mode_note else None,
            )

            # ---- Confirmation ----
            inner = section("Confirmation")
            _r, _l, right, _d = row(
                inner,
                "Confirm risky actions",
                "Ask before sending, deleting, purchasing or entering passwords.",
            )
            _Toggle(right, conf_var, pal=pal, blue_accent=True).pack()
            _r, _l, right, _d = row(
                inner,
                "Emergency Stop",
                "Press Esc twice anytime to halt and release held keys.",
                last=True,
            )
            keys = tk.Frame(right, bg=card_bg)
            keys.pack()
            _keycap(keys, "Esc", pal).pack(side="left")
            _label(
                keys,
                text="×2",
                bg=card_bg,
                fg=pal.glass_muted,
                font=("Segoe UI", 9),
            ).pack(side="left", padx=(4, 0))

        elif tab == "About":
            about = GlassCard(main, pal, padx=28, pady=24, radius=17)
            about.pack(fill="x")
            inner = about.inner
            mark = self._load_brand_mark(inner, 68, bg=card_bg)
            mark.pack(anchor="center", pady=(0, 10))
            _label(
                inner,
                text="OpenSkiee",
                bg=card_bg,
                fg=pal.ink,
                font=("Segoe UI", 24, "bold"),
            ).pack(anchor="center")
            _PillButton(
                inner,
                f"Version {__version__}",
                None,
                pal=pal,
                bg=blend_hex(card_bg, pal.ink, 0.07),
                border=pal.glass_rim_top,
                fg=pal.ink2,
                font=FONT_CAPTION,
                height=24,
                padx=11,
                radius=12,
            ).pack(anchor="center", pady=(8, 14))
            _label(
                inner,
                text="Windows-first, Hindi-first voice desktop agent.",
                bg=card_bg,
                fg=pal.ink,
                font=("Segoe UI", 11, "bold"),
            ).pack(anchor="center")
            _label(
                inner,
                text="Speak naturally in Hindi or English. OpenSkiee listens, plans and acts — or shows you exactly what it would do before anything happens.",
                bg=card_bg,
                fg=pal.glass_muted,
                font=("Segoe UI", 9),
                justify="center",
                wraplength=430,
            ).pack(anchor="center", pady=(5, 0))
            tk.Frame(inner, bg=pal.glass_divider, height=1).pack(fill="x", pady=(20, 8))
            for label, value in (
                ("License", "MIT License"),
                ("Based on", "Freefall (MIT License)"),
                ("Platform", "Windows 10 / 11"),
            ):
                meta = tk.Frame(inner, bg=card_bg)
                meta.pack(fill="x", pady=5)
                _label(
                    meta,
                    text=label,
                    bg=card_bg,
                    fg=pal.glass_muted,
                    font=("Segoe UI", 9),
                ).pack(side="left")
                _label(
                    meta,
                    text=value,
                    bg=card_bg,
                    fg=pal.ink,
                    font=("Segoe UI Semibold", 9),
                ).pack(side="right")

        # ===== SAVE =====
        def save_all() -> None:
            try:
                self.cfg.stt_language = normalize_language(lang_var.get())
            except ValueError as exc:
                self._on_error("language", str(exc))
                return
            for env, var in new_key_vars.items():
                val = var.get().strip()
                if val:
                    self.keys = self.keystore.set_key(env, val)
            self.cfg.provider = prov_var.get().strip()
            self.cfg.stt = stt_var.get().strip()
            self.app_state.stt = self.cfg.stt
            self.app_state.provider = self.cfg.provider
            self.cfg.decider = dec_var.get().strip()
            self.cfg.speak_replies = bool(speak_var.get())
            self.cfg.confirmations = True
            set_autostart_enabled(bool(autostart_var.get()))
            self.app_state.show_tray_icon = bool(tray_var.get())
            self.app_state.reduce_motion = bool(reduce_var.get())
            self.app_state.theme_mode = theme_var.get()
            self.app_state.hotkey = hotkey_var.get()
            self.app_state.language = lang_var.get().strip() or "auto"
            save_app_state(self.app_state)
            self.pill.reduce_motion = self.app_state.reduce_motion
            self.overlay_win.reduce_motion = self.app_state.reduce_motion
            self._tray.set_visible(self.app_state.show_tray_icon)
            self.palette = resolve_palette(self.app_state.theme_mode)
            self.confirm_pill.set_palette(self.palette)
            self.answer_card.set_palette(self.palette)
            if mode_var.get() != self.cfg.mode:
                if mode_var.get() == "drive" and not self.cfg.drive_consent:
                    self.cfg.drive_consent = True
                self.cfg.mode = mode_var.get()
            self.pill.mode = self.cfg.mode
            self._status_text = "Reconnecting…"
            self.client.reconnect(self.cfg, self.keys)
            self._active_page = "home"
            self.overlay_win.model = self.client.overlay
            self._build_shell()

    def _render_onboarding(self, idx: int) -> None:
        root = self._clear_content()
        pal = self.palette
        card_bg = pal.glass_card
        idx = max(0, min(5, int(idx)))
        self._active_page = "onboarding"
        self._hero_mark_cv = None
        self._onboard_cv = None
        try:
            self._viewport.yview_moveto(0)
        except Exception:
            pass
        for row in self._nav_btns.values():
            try:
                row.set_selected(False)
            except Exception:
                pass
        dock = getattr(self, "_dock", None)
        if dock is not None and dock.winfo_exists():
            dock.pack_forget()
        if getattr(self, "_page_title_lbl", None) is not None and self._page_title_lbl.winfo_exists():
            try:
                self._page_title_lbl.configure(text="Getting started")
                self._page_sub_lbl.configure(text=f"Step {idx + 1} of 6")
                self._refresh_header_chips()
            except Exception:
                pass

        titles = (
            "Welcome to OpenSkiee",
            "Check your microphone",
            "Your global hotkey",
            "Connect a model (optional)",
            "Try your first command",
            "You're ready",
        )
        head = tk.Frame(root, bg=pal.surface_sunken)
        head.pack(fill="x", pady=(8, 6))
        dots = tk.Canvas(head, width=102, height=14, bg=pal.surface_sunken, highlightthickness=0, bd=0)
        dots.pack(side="left", padx=(0, 2))
        for i in range(6):
            cx = 7 + i * 17
            fill = pal.canopy if i == idx else (pal.ink2 if i < idx else pal.hairline_strong)
            r = 3.6 if i == idx else 2.7
            dots.create_oval(cx - r, 7 - r, cx + r, 7 + r, fill=fill, outline="")
        tk.Label(
            root,
            text=titles[idx],
            bg=pal.surface_sunken,
            fg=pal.ink,
            font=("Segoe UI Semibold", 20),
            anchor="w",
        ).pack(fill="x", pady=(0, 14))

        glass = GlassCard(root, pal, padx=26, pady=22, radius=17)
        glass.pack(fill="x", pady=(0, 16))
        card = glass.inner
        key_var = tk.StringVar(value="")

        if idx == 0:
            self._onboard_t0 = time.monotonic()
            ocv = tk.Canvas(card, width=160, height=118, bg=card_bg, highlightthickness=0, bd=0)
            _draw_cloud_sprite(ocv, self._sprites, 80, 60, 90, CloudPose())
            ocv.pack(pady=(0, 14))
            self._onboard_cv = ocv
            tk.Label(
                card,
                text="OpenSkiee runs silently in the background with a minimal floating pill.\nIt starts in Dry-run mode by default — nothing is clicked without your permission.",
                bg=card_bg,
                fg=pal.ink2,
                font=FONT_BODY,
                justify="center",
            ).pack(anchor="center")
        elif idx == 1:
            st = tk.Label(
                card,
                text="Test that Windows can open your microphone.",
                bg=card_bg,
                fg=pal.ink2,
                font=FONT_BODY,
                anchor="w",
            )
            st.pack(fill="x", pady=(0, 14))

            def test_step_mic() -> None:
                ok = bool(self.mic.start() and (self.mic.stop() or True))
                st.configure(
                    text="✓ Microphone ready." if ok else "Mic unavailable.",
                    fg=pal.landed if ok else pal.cutaway,
                )

            _PillButton(
                card,
                "Test Microphone",
                test_step_mic,
                pal=pal,
                bg=blend_hex(card_bg, pal.ink, 0.07),
                hover=blend_hex(card_bg, pal.ink, 0.13),
                border=pal.glass_rim_top,
                fg=pal.ink,
                font=("Segoe UI Semibold", 9),
                height=34,
                padx=15,
                radius=9,
            ).pack(anchor="w")
        elif idx == 2:
            row = tk.Frame(card, bg=card_bg)
            row.pack(fill="x", pady=(0, 10))
            tk.Label(row, text="Hold", bg=card_bg, fg=pal.ink, font=FONT_BODY).pack(side="left", padx=(0, 8))
            for part in str(self.app_state.hotkey).split("+"):
                _keycap(row, part.strip(), pal).pack(side="left", padx=(0, 5))
            tk.Label(
                row,
                text="anywhere to summon the pill and speak.",
                bg=card_bg,
                fg=pal.ink,
                font=FONT_BODY,
            ).pack(side="left", padx=(6, 0))
            tk.Label(
                card,
                text="Press Esc twice anytime for Emergency Stop.",
                bg=card_bg,
                fg=pal.ink2,
                font=FONT_BODY,
                anchor="w",
            ).pack(fill="x")
        elif idx == 3:
            tk.Label(
                card,
                text="Optional: paste an OpenAI or OpenRouter key (stored via Windows DPAPI, never shown again).",
                bg=card_bg,
                fg=pal.ink2,
                font=FONT_BODY,
                anchor="w",
                justify="left",
            ).pack(fill="x", pady=(0, 10))
            _glass_input(
                card,
                pal,
                key_var,
                width=340,
                font=FONT_MONO,
                show="•",
                placeholder="Paste key…",
            ).pack(anchor="w")
        elif idx == 4:
            demo = tk.Label(
                card,
                text="Click below to preview the floating pill in Dry-run mode:",
                bg=card_bg,
                fg=pal.ink2,
                font=FONT_BODY,
                anchor="w",
            )
            demo.pack(fill="x", pady=(0, 14))
            _PillButton(
                card,
                "Run Pill Demo",
                lambda: (
                    self.pill.pulse_demo("scroll down (dry-run)"),
                    demo.configure(text="✓ Pill demo triggered at bottom-center.", fg=pal.landed),
                ),
                pal=pal,
                bg=blend_hex(card_bg, pal.ink, 0.07),
                hover=blend_hex(card_bg, pal.ink, 0.13),
                border=pal.glass_rim_top,
                fg=pal.ink,
                font=("Segoe UI Semibold", 9),
                height=34,
                padx=15,
                radius=9,
            ).pack(anchor="w")
        else:
            tk.Label(
                card,
                text="Setup complete. Closing this window keeps OpenSkiee running quietly in the background.",
                bg=card_bg,
                fg=pal.ink2,
                font=FONT_BODY,
                anchor="w",
                justify="left",
            ).pack(fill="x")

        nav = tk.Frame(root, bg=pal.surface_sunken)
        nav.pack(fill="x")

        def finish() -> None:
            if key_var.get().strip():
                v = key_var.get().strip()
                self.keys = self.keystore.set_key(
                    "OPENROUTER_API_KEY" if v.startswith("sk-or-") else "OPENAI_API_KEY", v
                )
                self.client.reconnect(self.cfg, self.keys)
            self.app_state.onboarded = True
            save_app_state(self.app_state)
            self._switch_page("home")

        _PillButton(
            nav,
            "Skip",
            finish,
            pal=pal,
            bg=pal.surface_sunken,
            hover=blend_hex(pal.surface_sunken, pal.ink, 0.06),
            border=pal.surface_sunken,
            fg=pal.glass_muted,
            font=FONT_CALLOUT,
            height=36,
            padx=12,
            radius=9,
        ).pack(side="left")
        if idx > 0:
            _PillButton(
                nav,
                "Back",
                lambda: self._render_onboarding(idx - 1),
                pal=pal,
                bg=blend_hex(pal.surface_sunken, pal.ink, 0.07),
                hover=blend_hex(pal.surface_sunken, pal.ink, 0.13),
                border=pal.hairline,
                fg=pal.ink,
                font=("Segoe UI Semibold", 9),
                height=36,
                padx=16,
                radius=10,
            ).pack(side="right", padx=(8, 0))
        _PillButton(
            nav,
            "Finish" if idx == 5 else "Continue →",
            finish if idx == 5 else (lambda: self._render_onboarding(idx + 1)),
            pal=pal,
            accent=True,
            font=("Segoe UI Semibold", 9),
            height=36,
            padx=20,
            radius=10,
        ).pack(side="right")

    def _show_app(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        if self._active_page == "home" and self.app_state.onboarded:
            self._render_home()
        _style_win11(self.root, self.palette)

    def _hide(self) -> None:
        try:
            self.app_state.window_geometry = self.root.geometry()
            save_app_state(self.app_state)
        except Exception:
            pass
        if self._tray.prepare_hide():
            self.root.withdraw()
        else:
            self.root.iconify()

    def _run_text_command(self, text: str) -> None:
        if not self.client.connected:
            self._on_error("connection", "Not connected. Wait for Connected on Home.")
            return
        self._last_error = ""
        self.pill.preview = ""
        self.pill.clear_takeover()
        self._active_task = text
        self._active_state = "running"
        self._active_steps = [text]
        self._task_started_at = time.monotonic()
        self._sync_pill()
        self.client.send_text(text)

    def _trigger_listen_from_ui(self) -> None:
        if self._ptt_active:
            self._end_talk(from_mouse=True)
        else:
            self._start_talk(from_mouse=True)
        if self._active_page == "home" and self.root.state() != "withdrawn":
            self._render_home()

    def _stop_active(self) -> None:
        self.speaker.stop()
        if self._ptt_active:
            self._ptt_active = self._ptt_mouse = False
            self.mic.stop()
        self.confirm_pill.dismiss(notify=True)
        if self._live_on:
            self.client.set_live(False)
        self.client.stop_task()
        self._active_state = "stopped"
        self.pill.set_state("idle")

    def _dismiss_pill(self) -> None:
        self._stop_active()
        self.pill.hide()

    def _sync_pill(self, confirming: bool = False) -> None:
        if self.pill.bar.paused_by_user and not confirming:
            bstate = "paused"
        else:
            bstate = buddy_state_from_task(
                listening=self._ptt_active, task_state=self._active_state, confirming=confirming, live_on=self._live_on
            )
        step_txt = self._active_task if self._active_state == "running" else ""
        self.pill.set_state(bstate, step_text=step_txt)

    def _on_takeover(self, kind: str) -> None:
        self._active_state = "paused"
        self.pill.set_takeover_paused()
        self._logs.append(f"[takeover] Paused on user {kind}")

    def _resume_after_takeover(self) -> None:
        self.pill.clear_takeover()
        self._active_state = "running"
        self._sync_pill()
        self.client.send_text("continue")

    def _start_talk(self, from_mouse: bool = False) -> None:
        if self._ptt_active:
            return
        if not self.client.connected:
            self._on_error("connection", "Not connected. Wait for Connected on Home.")
            return
        self.pill.preview = ""
        self.pill.bar.transcript = ""
        self.pill.bar.paused_by_user = False
        self._last_error = ""
        self._ptt_active = True
        self._ptt_mouse = from_mouse
        if self.mic.start():
            self._sync_pill()
        else:
            self._ptt_active = False
            self._ptt_mouse = False
            self._on_error("mic", "Microphone unavailable. Check Windows input device and desktop mic access.")

    def _end_talk(self, from_mouse: bool = False) -> None:
        if (from_mouse and not self._ptt_mouse) or not self._ptt_active:
            return
        self._ptt_active = False
        self._ptt_mouse = False
        for chunk in self.mic.drain():
            self.client.send_audio_chunk(chunk)
        self.mic.stop()
        if not self.client.connected:
            self._on_error("connection", "Disconnected while recording. Please retry.")
        elif not self.client.end_audio():
            self._on_error("mic", "No audio. Hold the shortcut while speaking.")
        else:
            self.pill.set_state("thinking", step_text="Transcribing…")

    def _on_log(self, message: str) -> None:
        self._logs.append(message)
        if message.startswith("[dry-run] "):
            self.pill.preview = "Plan only · " + message[10:]
            self.pill.set_state("working", step_text=self.pill.preview)

    def _on_status(self, status: str) -> None:
        self._status_text = status
        if status == "Connected":
            self._last_error = ""
        self._tray.set_tooltip(f"OpenSkiee ({self.cfg.mode}) — {status}")
        if self._active_page == "home" and self.root.state() != "withdrawn":
            self._render_home()

    def _on_label(self, label: str) -> None:
        self._provider_label = label

    def _on_say(self, text: str) -> None:
        self._last_reply = text
        if self.cfg.speak_replies:
            self.speaker.speak(text)

    def _on_confirm(self, summary: str, cd: float, reply: Callable[[bool], None]) -> None:
        self._sync_pill(confirming=True)

        def wrapped(ok: bool) -> None:
            self._sync_pill(confirming=False)
            reply(ok)

        self.confirm_pill.show(summary, cd, wrapped, anchor=self.pill.pill_anchor())

    def _on_live_state(self, data: dict[str, Any]) -> None:
        self._live_on = bool(data.get("on"))
        self._sync_pill()

    def _on_transcript(self, role: str, text: str, final: bool) -> None:
        if text.strip():
            self.pill.set_transcript(text.strip())
            if final and role == "assistant":
                self._last_reply = text.strip()

    def _on_task(self, data: dict[str, Any]) -> None:
        state = str(data.get("state", "running"))
        title = str(data.get("title") or self._active_task or "Task")
        if state == "active":
            state = "running"
            self.pill.set_transcript(title)
        if state == "stopped" and self._active_state == "error":
            return
        if state == "running" and self._active_state != "running":
            self._task_started_at = time.monotonic()
        self._active_task = title
        self._active_state = state
        if state in ("done", "error", "cancelled"):
            dur = max(0.0, time.monotonic() - self._task_started_at) if self._task_started_at else 0.0
            self._sessions.appendleft(
                SessionRecord(
                    started_at=time.strftime("%H:%M"),
                    command=title,
                    result=state,
                    duration_s=dur,
                    transcript=self.pill.bar.transcript or title,
                    steps=list(self._active_steps),
                )
            )
            if self._active_page == "home" and self.root.state() != "withdrawn":
                self._render_home()
        self._sync_pill()

    def _on_error(self, code: str, message: str) -> None:
        if code == "stop" and self._ptt_active:
            self._ptt_active = self._ptt_mouse = False
            self.mic.stop()
        self._logs.append(f"[error:{code}] {message}")
        self._last_error = message
        self._active_state = "error"
        self.pill.bar.on_task_state("error")
        self.pill.bar.error_text = message
        self.pill.set_state("error", step_text="")
        if self._active_page == "home" and self.root.state() != "withdrawn":
            self._render_home()

    def _pump(self) -> None:
        if self._quit_flag:
            return
        while True:
            try:
                fn = self._ui_q.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as exc:
                self._logs.append(f"[ui] {exc}")
            if self._quit_flag:
                return

        held = hotkey_down(self.app_state.hotkey)
        pressed = held and not self._hotkey_held
        self._hotkey_held = held
        if pressed and not self._ptt_active:
            self._start_talk(from_mouse=False)
        elif self._ptt_active and not self._ptt_mouse and not held:
            self._end_talk(from_mouse=False)

        if self._ptt_active:
            for chunk in self.mic.drain():
                self.pill.set_level(pcm_level(chunk))
                self.client.send_audio_chunk(chunk)

        if self.overlay_win.model.prune_expired() or self.overlay_win._glide.active:
            self.overlay_win.redraw()

        # Animate in-app cloud logos only when the App window is visible
        if self.root.state() != "withdrawn":
            now_s = time.monotonic()
            rm = self.app_state.reduce_motion
            if self._onboard_cv is not None and self._onboard_cv.winfo_exists():
                dt = now_s - self._onboard_t0
                if not rm and dt < 0.9:
                    k = min(1.0, dt / 0.9)
                    drop_y = -48.0 * (1.0 - k) ** 2
                    sway_x = math.sin(k * math.pi * 2.0) * 10.0 * (1.0 - k)
                    squash = 1.0 + (0.08 if k > 0.85 else 0.0)
                    opose = CloudPose(dx=sway_x, dy=drop_y, scale_x=squash, scale_y=1.0 / squash)
                else:
                    opose = cloud_motion_offsets("idle", now_s, reduce_motion=rm)
                _draw_cloud_sprite(self._onboard_cv, self._sprites, 80, 60, 90, opose)

        self.pill.tick()
        self.root.after(
            28 if self._ptt_active or self.pill.bar.visible or self.overlay_win._glide.active else 55, self._pump
        )

    def run(self) -> int:
        try:
            self._tray.start()
            if self.root.state() == "withdrawn" and not self._tray.available:
                self._show_app()
            self.client.start()
            self.root.after(40, self._pump)
            self.root.mainloop()
        finally:
            self.quit()
        return 0

    def quit(self) -> None:
        if self._quit_flag:
            return
        self._quit_flag = True
        # A failed audio or Tk cleanup must not strand the brain or tray.
        for cleanup in (
            self.mic.stop,
            self.speaker.stop,
            self.confirm_pill.dismiss,
            self.answer_card.dismiss,
            self.pill.destroy,
            self._tray.stop,
            self.client.stop,
            self.root.quit,
            self.root.destroy,
        ):
            try:
                cleanup()
            except Exception as exc:
                self._logs.append(f"[shutdown] {exc}")


def main(brain_url: str | None = None, auto_serve: bool = True, minimized: bool = False) -> int:
    """Launch the Windows Freefall desktop app (single-instance)."""
    guard = SingleInstanceGuard()
    deadline = time.monotonic() + 3
    while not guard.acquire():
        if guard.signal_existing():
            return 0
        if time.monotonic() >= deadline:
            from tkinter import messagebox

            messagebox.showerror(
                "OpenSkiee", "Could not reach the running app. Try Quit OpenSkiee from the tray, then reopen."
            )
            return 1
        time.sleep(0.1)  # The first process may still be creating its tray window.
    try:
        cfg = WinAppConfig(
            brain_url=brain_url or WinAppConfig.brain_url,
            auto_serve=auto_serve,
        )
        return FreefallDesktopApp(cfg, minimized=minimized).run()
    finally:
        guard.release()
