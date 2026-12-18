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

from .. import __version__
from .._win32 import ensure_dpi_aware
from .audio_win import MicRecorder, SpeechSpeaker, hotkey_down
from .autostart import is_autostart_enabled, set_autostart_enabled
from .cloud_mascot import CloudPose, CloudSpriteCache, cloud_motion_offsets
from .onboarding import WinAppState, load_app_state, save_app_state
from .overlay import DrawOverlayWindow, OverlayModel
from .secrets import KeyStore
from .session_client import AppCallbacks, BrainSessionClient, WinAppConfig
from .single_instance import SingleInstanceGuard
from .theme import (
    BUDDY_WORDS,
    DARK_PALETTE,
    FONT_BODY,
    FONT_CALLOUT,
    FONT_CAPTION,
    FONT_HEADLINE,
    FONT_LABEL,
    FONT_MONO,
    FONT_MONO_STRONG,
    INSTANT_COMMAND_GROUPS,
    KEY_FIELDS,
    MODE_META,
    Palette,
    VoiceBarState,
    buddy_colors,
    buddy_state_from_task,
    countdown_arc_extent,
    parse_answer_blocks,
    pcm_level,
    resolve_palette,
    rounded_rect_points,
    status_display,
)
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
        pts = rounded_rect_points(inset, inset, width - inset, height - inset, max(4, radius - (1 if state["pressed"] else 0)))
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
        self._arc_id = ring_cv.create_arc(2, 2, 22, 22, start=90, extent=359.9, style="arc", outline=pal.hold, width=2.2)
        self._sec_id = ring_cv.create_text(12, 12, text="", fill=pal.ink, font=FONT_MONO_STRONG)
        ring_cv.pack(side="left", padx=(0, 8))
        self._ring_cv = ring_cv

        tk.Label(pill, text=summary, bg=pal.surface_sunken, fg=pal.ink, font=FONT_LABEL, wraplength=280, anchor="w").pack(
            side="left"
        )
        self._cd_lbl = tk.Label(pill, text="", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_CALLOUT)
        self._cd_lbl.pack(side="left", padx=8)

        tk.Frame(pill, bg=pal.hairline_strong, width=1, height=18).pack(side="left", padx=(0, 6))
        cancel_btn = tk.Button(
            pill, text="Cancel", command=lambda: self._respond(False), bg=pal.surface_hover, fg=pal.ink, relief="flat", padx=10, pady=3, font=FONT_LABEL, cursor="hand2"
        )
        cancel_btn.pack(side="left", padx=(0, 4))
        now_btn = tk.Button(
            pill, text="Now", command=lambda: self._respond(True), bg=pal.canopy, fg="#FFFFFF", relief="flat", padx=10, pady=3, font=FONT_LABEL, cursor="hand2"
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
        tk.Button(hdr, text="✕", command=self.dismiss, bg=pal.surface_sunken, fg=pal.ink2, relief="flat", font=FONT_CALLOUT, cursor="hand2").pack(side="right")
        copy_btn = tk.Button(hdr, text="Copy", bg=pal.surface_hover, fg=pal.ink2, relief="flat", padx=8, pady=2, font=FONT_CAPTION, cursor="hand2")
        copy_btn.configure(command=lambda: self._copy(copy_btn))
        copy_btn.pack(side="right", padx=(0, 6))

        body = tk.Text(
            card, bg=pal.surface_sunken, fg=pal.ink, font=FONT_BODY, wrap="word", bd=0, highlightthickness=0, width=44,
            height=min(14, max(3, cleaned.count("\n") + len(cleaned) // 46 + 1)),
        )
        body.tag_configure("heading", font=FONT_HEADLINE, foreground=pal.ink)
        body.tag_configure("bullet", font=FONT_BODY, foreground=pal.ink, lmargin1=10, lmargin2=20)
        body.tag_configure("code", font=FONT_MONO, foreground=pal.sky, background=pal.surface)
        body.tag_configure("para", font=FONT_BODY, foreground=pal.ink)
        blocks = parse_answer_blocks(cleaned)
        for idx, blk in enumerate(blocks or []):
            pfx = "\n" if idx > 0 else ""
            body.insert("end", pfx + ("• " + blk.text if blk.kind == "bullet" else blk.text), blk.kind if blk.kind != "paragraph" else "para")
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
    """Surface 1: Skydive-style dark glass floating pill (always-on-top, draggable, WS_EX_NOACTIVATE)."""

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
        self.bar = VoiceBarState(position=(initial_pos[0], initial_pos[1]) if initial_pos else None)
        self._sprites = CloudSpriteCache()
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
        changed = self.bar.tick()
        if changed or self.bar.step_animation(self._pulse) or self.bar.state in ("listening", "thinking", "working"):
            self._pulse = (self._pulse + 1) % 24
            self.redraw()

    def _ensure_window(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            return
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#010203")
        if sys.platform == "win32":
            try:
                win.wm_attributes("-transparentcolor", "#010203")
                win.wm_attributes("-alpha", 0.94)
            except tk.TclError:
                pass
        cv = tk.Canvas(win, bg="#010203", highlightthickness=0, bd=0, cursor="arrow")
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
            self._cv, bg="#18181D", fg="#F4F4F6", insertbackground="#F4F4F6", relief="flat", font=FONT_LABEL
        )
        x1, y1, x2, y2 = self._input_rect
        ent.place(x=x1, y=(y1 + y2) // 2 - 10, width=max(110, x2 - x1), height=20)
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
                        self.bar.visible = False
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
        if not self.bar.visible:
            self.hide()
            return
        self._ensure_window()
        assert self._win is not None and self._cv is not None
        cv = self._cv
        cv.delete("all")
        try:
            self._win.wm_attributes("-alpha", max(0.15, min(0.96, self.bar.alpha or 0.94)))
        except tk.TclError:
            pass

        # Main compact pill text + optional stacked sub-pill text
        main_word = "Talk or type" if self.bar.state == "listening" else (self.bar.display_text() or BUDDY_WORDS.get(self.bar.state, "Talk or type"))
        shown = main_word[:34] + ("…" if len(main_word) > 34 else "")
        sub_text = ""
        if self.bar.state == "listening" and self.bar.transcript.strip():
            t = self.bar.transcript.strip()
            sub_text = t[:42] + ("…" if len(t) > 42 else "")
        elif self.bar.state in ("thinking", "working", "confirming", "waiting"):
            sub_text = (self.bar.step_text or "Checking this action for safety…")[:42]
        elif self.bar.paused_by_user:
            sub_text = "Paused — you have control"
        elif self.bar.state == "error" and self.bar.error_text:
            sub_text = self.bar.error_text[:44]

        wave_w = 28 if self.bar.state == "listening" else 0
        stop_w = 34 if self.bar.show_stop else 0
        extra_btn = 64 if self.bar.paused_by_user else 0
        text_w = max(124, len(shown) * 7 + 16)
        self.bar.target_w = float(max(248, min(360, 28 + text_w + wave_w + stop_w + extra_btn)))
        pill_w = max(248, int(round(self.bar.current_w)))

        # Reserve top 22px for perched OpenSkiee cloud mascot & bottom 36px if sub-pill is shown
        top_pad = 22
        pill_h = 40
        sub_h = 34 if sub_text else 0
        total_w = pill_w + 18
        total_h = top_pad + pill_h + sub_h + 10

        px1, py1, px2, py2 = 10, top_pad, pill_w + 10, top_pad + pill_h
        cv.create_polygon(rounded_rect_points(px1, py1, px2, py2, 20), fill="#18181D", outline="#32323C", width=1, smooth=True)

        # Top-left circular close (×) button overlapping pill corner
        cx_btn, cy_btn = px1 + 3, py1 + 3
        self._close_rect = (cx_btn - 9, cy_btn - 9, cx_btn + 9, cy_btn + 9)
        cr = 7 if self._pressed_btn == "close" else 8
        c_fill = "#3A3A44" if self._hover_btn == "close" else "#26262C"
        cv.create_oval(cx_btn - cr, cy_btn - cr, cx_btn + cr, cy_btn + cr, fill=c_fill, outline="#4A4A56" if self._hover_btn == "close" else "#3C3C46", width=1)
        cv.create_text(cx_btn, cy_btn, text="×", fill="#FFFFFF" if self._hover_btn == "close" else "#A1A1AA", font=("Segoe UI", 9, "bold"))

        # Animated OpenSkiee cloud mascot perched on top-center of pill
        pose = cloud_motion_offsets(
            self.bar.state, time.monotonic(), level=self.bar.level, hovered=self.bar.hovered, reduce_motion=self.reduce_motion
        )
        mx, my = (px1 + px2) / 2 + pose.dx, py1 - 2 + pose.dy
        if pose.glow_radius > 0:
            r = 14 + pose.glow_radius * 0.45
            cv.create_oval(mx - r, my - r, mx + r, my + r, outline="#60A5FA", width=1.4)
        if pose.ripple_phase > 0:
            rr = 15 + pose.ripple_phase * 8.0
            cv.create_oval(mx - rr, my - rr, mx + rr, my + rr, outline="#93C5FD", width=1)
        sw = max(20, int(round(32 * pose.scale_x)))
        sh = max(20, int(round(32 * pose.scale_y)))
        sp = self._sprites.get(sw, sh)
        if sp is not None:
            cv.create_image(int(round(mx)), int(round(my)), image=sp, anchor="center")
        else:
            fill_col, _ = buddy_colors(self.bar.state)
            cv.create_oval(mx - 12, my - 9, mx + 12, my + 9, fill=fill_col, outline="")
        if pose.blink_amt >= 0.45:
            for ex in (mx - 4.0, mx + 4.0):
                cv.create_line(ex - 2.5, my + 1, ex + 2.5, my + 1, fill="#1E3A5F", width=1.4)
        if pose.sparkle:
            cv.create_text(mx + 14, my - 10, text="✦", fill="#93C5FD", font=("Segoe UI", 8))

        # Main pill text / inline type region
        tx_x = px1 + 18
        right_limit = px2 - (38 if self.bar.show_stop else 14) - (28 if self.bar.state == "listening" else 0) - extra_btn
        self._input_rect = (tx_x, py1 + 6, max(tx_x + 80, right_limit), py2 - 6)
        if not self._typing:
            txt_col = "#9CA3AF" if shown == "Talk or type" else "#F4F4F6"
            cv.create_text(tx_x, (py1 + py2) // 2, text=shown, fill=txt_col, font=FONT_LABEL, anchor="w")

        # 4 compact waveform bars when listening
        if self.bar.state == "listening":
            wx = right_limit + 2
            for bi in range(4):
                bh = max(4, int(4 + 12 * self.bar.bar_levels[bi]))
                bx = wx + bi * 5
                cv.create_line(bx, (py1 + py2) // 2 - bh // 2, bx, (py1 + py2) // 2 + bh // 2, fill="#E4E4E7", width=2, capstyle="round")

        # White circular Stop button with dark inner square
        if self.bar.show_stop:
            sx1, sy1, sx2, sy2 = px2 - 33, py1 + 6, px2 - 5, py1 + 34
            self._stop_rect = (sx1, sy1, sx2, sy2)
            shrink = 2 if self._pressed_btn == "stop" else 0
            s_fill = "#FFFFFF" if self._hover_btn == "stop" else "#F4F4F6"
            cv.create_oval(sx1 + shrink, sy1 + shrink, sx2 - shrink, sy2 - shrink, fill=s_fill, outline="#FF6233" if self._hover_btn == "stop" else "", width=1)
            cv.create_rectangle(sx1 + 9 + shrink, sy1 + 9 + shrink, sx2 - 9 - shrink, sy2 - 9 - shrink, fill="#141418", outline="")
        else:
            self._stop_rect = (0, 0, 0, 0)

        if self.bar.paused_by_user:
            rx1, ry1, rx2, ry2 = px2 - 96, py1 + 8, px2 - 38, py1 + 32
            self._resume_rect = (rx1, ry1, rx2, ry2)
            r_fill = "#FF8F61" if self._hover_btn == "resume" else "#FF6233"
            cv.create_polygon(rounded_rect_points(rx1, ry1, rx2, ry2, 12), fill=r_fill, outline="", smooth=True)
            cv.create_text((rx1 + rx2) // 2, (ry1 + ry2) // 2, text="Resume", fill="#FFFFFF", font=FONT_CAPTION)
        else:
            self._resume_rect = (0, 0, 0, 0)

        # Stacked secondary sub-pill (live transcript / safety check / step)
        if sub_text:
            sy1, sy2 = py2 + 6, py2 + 34
            cv.create_polygon(rounded_rect_points(px1 + 8, sy1, px2 - 8, sy2, 14), fill="#1C1C22", outline="#2E2E38", width=1, smooth=True)
            cv.create_text((px1 + px2) // 2, (sy1 + sy2) // 2, text=sub_text, fill="#E4E4E7", font=FONT_CAPTION)

        sw_scr, sh_scr = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if self.bar.position is not None:
            gx, gy = self.bar.remember_position(self.bar.position[0], self.bar.position[1], total_w, total_h, sw_scr, sh_scr)
        else:
            gx, gy = max(12, (sw_scr - total_w) // 2), max(24, sh_scr - total_h - 28)
        self._win.geometry(f"{total_w}x{total_h}+{gx}+{gy}")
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


class FreefallDesktopApp:
    """Surface 2: Full OpenCode / Wispr Flow-style Desktop App (1100x720) + Onboarding."""

    def __init__(self, cfg: WinAppConfig | None = None, minimized: bool = True):
        self.cfg = cfg or WinAppConfig()
        self.minimized = minimized
        self.app_state: WinAppState = load_app_state()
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
            on_log=lambda m: self._post(lambda m=m: self._logs.append(m)),
            on_say=lambda t: self._post(lambda t=t: self._on_say(t)),
            on_draw_update=lambda: self._post(self.overlay_win.redraw),
            on_answer=lambda t: self._post(lambda t=t: self.answer_card.show(t)),
            on_confirm=lambda cid, sm, cd, r: self._post(lambda cid=cid, sm=sm, cd=cd, r=r: self._on_confirm(sm, cd, r)),
            on_live_state=lambda d: self._post(lambda d=d: self._on_live_state(d)),
            on_live_transcript=lambda role, text, final: self._post(lambda r=role, t=text, f=final: self._on_transcript(r, t, f)),
            on_task=lambda d: self._post(lambda d=d: self._on_task(d)),
            on_error=lambda code, msg: self._post(lambda c=code, m=msg: self._on_error(c, m)),
            on_takeover=lambda kind: self._post(lambda k=kind: self._on_takeover(k)),
        )
        return BrainSessionClient(self.cfg, cbs, keys=self.keys)

    def _post(self, fn: Callable[[], None]) -> None:
        self._ui_q.put(fn)

    def _build_shell(self) -> None:
        for w in self.root.winfo_children():
            w.destroy()
        pal = self.palette
        self.root.configure(bg=pal.surface)

        shell = tk.Frame(self.root, bg=pal.surface)
        shell.pack(fill="both", expand=True)

        # Left sidebar (~216px, OpenCode pitch-black outer frame)
        sidebar = tk.Frame(shell, bg=pal.surface, width=216, padx=12, pady=16)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        brand = tk.Frame(sidebar, bg=pal.surface)
        brand.pack(fill="x", padx=6, pady=(0, 18))
        mark = tk.Canvas(brand, width=30, height=30, bg=pal.surface, highlightthickness=0, bd=0)
        _draw_cloud_sprite(mark, self._sprites, 15, 15, 24, CloudPose())
        mark.pack(side="left", padx=(0, 10))
        self._side_mark_cv = mark
        tk.Label(brand, text="OpenSkiee", bg=pal.surface, fg=pal.ink, font=("Segoe UI", 13, "bold")).pack(side="left")

        self._nav_btns.clear()
        for key, label in (
            ("home", "⊞  Home"),
            ("insights", "◔  Insights"),
            ("history", "◷  History"),
            ("commands", "⌘  Commands"),
            ("settings", "⚙  Settings"),
        ):
            b = tk.Button(
                sidebar, text=label, command=lambda k=key: self._switch_page(k),
                bg=pal.surface, fg=pal.ink2, relief="flat", anchor="w", padx=12, pady=8, font=FONT_LABEL, cursor="hand2",
            )
            b.pack(fill="x", pady=2)
            _bind_hover(b, pal.surface, pal.surface_hover)
            self._nav_btns[key] = b

        # Bottom sidebar status
        bottom = tk.Frame(sidebar, bg=pal.surface)
        bottom.pack(side="bottom", fill="x", padx=4)
        tk.Frame(bottom, bg=pal.hairline, height=1).pack(fill="x", pady=(0, 10))
        self._side_mic_lbl = tk.Label(bottom, text=f"Mic: {self.app_state.hotkey}", bg=pal.surface, fg=pal.ink3, font=FONT_CAPTION, anchor="w")
        self._side_mic_lbl.pack(fill="x", pady=1)
        self._side_model_lbl = tk.Label(bottom, text=f"Mode: {self.cfg.mode}", bg=pal.surface, fg=pal.ink3, font=FONT_CAPTION, anchor="w")
        self._side_model_lbl.pack(fill="x", pady=1)
        tk.Label(bottom, text=f"v{__version__}", bg=pal.surface, fg=pal.ink3, font=FONT_CAPTION, anchor="w").pack(fill="x", pady=(4, 8))
        tk.Button(
            bottom, text="Quit OpenSkiee", command=self.quit, bg=pal.surface_hover, fg=pal.ink2, relief="flat", padx=10, pady=5, font=FONT_CAPTION, cursor="hand2"
        ).pack(fill="x")

        # OpenCode inner rounded workspace container (#141418 inside #09090B outer frame)
        workspace_wrap = tk.Frame(shell, bg=pal.surface, padx=12, pady=12)
        workspace_wrap.pack(side="left", fill="both", expand=True)
        workspace_cv, self._content = _make_rounded_container(
            workspace_wrap, outer_bg=pal.surface, fill_bg=pal.surface_sunken, border_col=pal.hairline, radius=14, padx=26, pady=22
        )
        workspace_cv.pack(fill="both", expand=True)
        self._switch_page(self._active_page)

    def _switch_page(self, page: str) -> None:
        self._active_page = page
        pal = self.palette
        for k, b in self._nav_btns.items():
            sel = k == page
            b.configure(bg=pal.surface_hover if sel else pal.surface, fg=pal.ink if sel else pal.ink2)
        if page == "home":
            self._render_home()
        elif page == "insights":
            self._render_insights()
        elif page == "history":
            self._render_history()
        elif page == "commands":
            self._render_commands()
        elif page == "settings":
            self._render_settings()

    def _clear_content(self) -> tk.Frame:
        assert self._content is not None
        for w in self._content.winfo_children():
            w.destroy()
        return self._content

    def _test_mic(self) -> None:
        ok = self.mic.start()
        if ok:
            backend = getattr(self.mic, "backend", "winmm")
            self.mic.stop()
            self._mic_test_note = f"Mic ready ({backend})"
        else:
            self._mic_test_note = "No microphone detected"
        if self._active_page == "home" and self.root.state() != "withdrawn":
            self._render_home()

    def _dismiss_error(self) -> None:
        self._last_error = ""
        if self._active_page == "home" and self.root.state() != "withdrawn":
            self._render_home()

    def _render_home(self) -> None:
        root = self._clear_content()
        pal = self.palette
        self._onboard_cv = None

        # Top row: animated cloud + greeting with highlighted keycaps
        hero_top = tk.Frame(root, bg=pal.surface_sunken)
        hero_top.pack(fill="x", pady=(0, 14))
        hcv = tk.Canvas(hero_top, width=56, height=48, bg=pal.surface_sunken, highlightthickness=0, bd=0, cursor="hand2")
        _draw_cloud_sprite(hcv, self._sprites, 28, 24, 42, CloudPose())
        hcv.pack(side="left", padx=(0, 12))
        hcv.bind("<Enter>", lambda _e: setattr(self, "_hero_hover", True))
        hcv.bind("<Leave>", lambda _e: setattr(self, "_hero_hover", False))
        self._hero_mark_cv = hcv

        greet = tk.Frame(hero_top, bg=pal.surface_sunken)
        greet.pack(side="left", fill="x", expand=True)
        tk.Label(greet, text="Ready — hold", bg=pal.surface_sunken, fg=pal.ink, font=("Segoe UI", 18, "bold")).pack(side="left")
        for cap in self.app_state.hotkey.split("+"):
            tk.Label(
                greet, text=cap, bg=pal.surface_hover, fg=pal.ink, highlightbackground=pal.hairline_strong, highlightthickness=1,
                font=FONT_MONO_STRONG, padx=7, pady=2,
            ).pack(side="left", padx=(6, 0))
        tk.Label(greet, text="and speak", bg=pal.surface_sunken, fg=pal.ink, font=("Segoe UI", 18, "bold")).pack(side="left", padx=(6, 0))

        if self._last_error:
            err_bar = tk.Frame(root, bg=pal.cutaway_soft, highlightbackground=pal.cutaway, highlightthickness=1, padx=12, pady=8)
            err_bar.pack(fill="x", pady=(0, 12))
            tk.Label(err_bar, text=f"●  {self._last_error}", bg=pal.cutaway_soft, fg=pal.cutaway, font=FONT_CALLOUT, anchor="w", wraplength=640, justify="left").pack(side="left", fill="x", expand=True)
            tk.Button(err_bar, text="Dismiss", command=self._dismiss_error, bg=pal.cutaway_soft, fg=pal.ink, relief="flat", font=FONT_CAPTION, cursor="hand2").pack(side="right")

        # Two-column OpenCode Home body (Main left + Stats card right)
        cols = tk.Frame(root, bg=pal.surface_sunken)
        cols.pack(fill="both", expand=True)
        left_col = tk.Frame(cols, bg=pal.surface_sunken)
        left_col.pack(side="left", fill="both", expand=True, padx=(0, 16))
        right_cv, right_col = _make_rounded_container(
            cols, outer_bg=pal.surface_sunken, fill_bg=pal.surface_hover, border_col=pal.hairline, radius=12, padx=16, pady=16, width=216
        )
        right_cv.pack(side="right", fill="y")

        # Quick command / mode rounded card
        hero_cv, hero = _make_rounded_container(
            left_col, outer_bg=pal.surface_sunken, fill_bg=pal.surface_hover, border_col=pal.hairline, radius=12, padx=18, pady=14
        )
        hero_cv.configure(height=124)
        hero_cv.pack(fill="x", pady=(0, 14))
        st_row = tk.Frame(hero, bg=pal.surface_hover)
        st_row.pack(fill="x", pady=(0, 10))
        word, dot_col = status_display(self._status_text, self.pill.bar.state)
        status_note = f"●  {word} · {self.cfg.mode}"
        if self._mic_test_note:
            status_note = f"{status_note} · {self._mic_test_note}"
        tk.Label(st_row, text=status_note, bg=pal.surface_hover, fg=dot_col, font=FONT_LABEL).pack(side="left")
        listen_lbl = "Stop Listening" if self._ptt_active else "Start Listening"
        _rounded_button(
            st_row, listen_lbl, self._trigger_listen_from_ui,
            parent_bg=pal.surface_hover, bg=pal.canopy, hover_bg=pal.canopy_hi, fg="#FFFFFF", radius=8, padx=14, height=32,
        ).pack(side="right")
        _rounded_button(
            st_row, "Test Mic", self._test_mic,
            parent_bg=pal.surface_hover, bg=pal.surface_sunken, hover_bg=pal.hairline, fg=pal.ink, outline=pal.hairline_strong, radius=8, padx=12, height=32, font=FONT_CAPTION,
        ).pack(side="right", padx=(0, 8))

        inp_cv, inp_box = _make_rounded_container(
            hero, outer_bg=pal.surface_hover, fill_bg=pal.surface_sunken, border_col=pal.hairline_strong, radius=10, padx=12, pady=6
        )
        inp_cv.configure(height=46)
        inp_cv.pack(fill="x")
        ent = tk.Entry(inp_box, bg=pal.surface_sunken, fg=pal.ink, insertbackground=pal.ink, relief="flat", font=FONT_BODY)
        ent.pack(side="left", fill="x", expand=True)

        def send_cmd(_evt=None) -> None:
            txt = ent.get().strip()
            if not txt:
                return
            ent.delete(0, "end")
            self._run_text_command(txt)

        ent.bind("<Return>", send_cmd)
        _rounded_button(
            inp_box, "Run", send_cmd,
            parent_bg=pal.surface_sunken, bg=pal.canopy, hover_bg=pal.canopy_hi, fg="#FFFFFF", radius=8, padx=14, height=30,
        ).pack(side="right")

        # Recent activity feed
        tk.Label(left_col, text="RECENT ACTIVITY", bg=pal.surface_sunken, fg=pal.ink3, font=FONT_CAPTION, anchor="w").pack(fill="x", pady=(2, 8))
        rec_cv, rec_card = _make_rounded_container(
            left_col, outer_bg=pal.surface_sunken, fill_bg=pal.surface_hover, border_col=pal.hairline, radius=12, padx=16, pady=12
        )
        rec_cv.pack(fill="both", expand=True)
        if not self._sessions:
            tk.Label(rec_card, text=f"Nothing here yet · Hold {self.app_state.hotkey} or type above.", bg=pal.surface_hover, fg=pal.ink2, font=FONT_BODY).pack(expand=True)
        else:
            for s in list(self._sessions)[:6]:
                row = tk.Frame(rec_card, bg=pal.surface_hover, pady=6)
                row.pack(fill="x")
                col = pal.landed if s.result == "done" else (pal.cutaway if s.result == "error" else pal.hold)
                tk.Label(row, text=s.started_at, bg=pal.surface_hover, fg=pal.ink3, font=FONT_MONO, width=7, anchor="w").pack(side="left")
                tk.Label(row, text=s.command[:48], bg=pal.surface_hover, fg=pal.ink, font=FONT_BODY, anchor="w").pack(side="left", fill="x", expand=True)
                tk.Label(row, text=s.result.upper(), bg=pal.surface_hover, fg=col, font=FONT_CAPTION).pack(side="right")
                tk.Frame(rec_card, bg=pal.hairline, height=1).pack(fill="x")

        # Right column: summary card
        total_cmds = len(self._sessions)
        total_words = sum(len(s.command.split()) for s in self._sessions)
        done_cmds = sum(1 for s in self._sessions if s.result == "done")
        for num, lbl in ((str(total_words), "total words"), (str(total_cmds), "commands run"), (str(done_cmds), "completed")):
            r = tk.Frame(right_col, bg=pal.surface_hover)
            r.pack(fill="x", pady=4)
            tk.Label(r, text=num, bg=pal.surface_hover, fg=pal.ink, font=("Segoe UI", 16, "bold")).pack(side="left")
            tk.Label(r, text=f" {lbl}", bg=pal.surface_hover, fg=pal.ink2, font=FONT_CALLOUT).pack(side="left", pady=(4, 0))
        tk.Frame(right_col, bg=pal.hairline, height=1).pack(fill="x", pady=14)
        tk.Label(right_col, text="OpenSkiee Cloud", bg=pal.surface_hover, fg=pal.ink, font=FONT_LABEL, anchor="w").pack(fill="x")
        tk.Label(right_col, text="Hindi + English instant commands active.", bg=pal.surface_hover, fg=pal.ink2, font=FONT_CAPTION, wraplength=176, justify="left", anchor="w").pack(fill="x", pady=(4, 10))
        tk.Button(
            right_col, text="View Insights →", command=lambda: self._switch_page("insights"),
            bg=pal.surface_hover, fg=pal.ink, relief="flat", padx=10, pady=6, font=FONT_CAPTION, cursor="hand2",
        ).pack(anchor="w")

    def _render_insights(self) -> None:
        root = self._clear_content()
        pal = self.palette
        self._hero_mark_cv = None
        self._onboard_cv = None
        tk.Label(root, text="Insights", bg=pal.surface, fg=pal.ink, font=("Segoe UI", 20, "bold"), anchor="w").pack(fill="x", pady=(0, 14))

        grid = tk.Frame(root, bg=pal.surface)
        grid.pack(fill="both", expand=True)
        for ci in range(3):
            grid.grid_columnconfigure(ci, weight=1, uniform="ins")

        # Card 1: Activity Streak + mini heatmap
        c1 = tk.Frame(grid, bg=pal.surface_sunken, highlightbackground=pal.hairline, highlightthickness=1, padx=18, pady=16)
        c1.grid(row=0, column=0, padx=(0, 10), sticky="nsew")
        tk.Label(c1, text="Streak", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_LABEL, anchor="w").pack(fill="x")
        tk.Label(c1, text="Active today" if self._sessions else "0 days", bg=pal.surface_sunken, fg=pal.ink, font=("Segoe UI", 18, "bold"), anchor="w").pack(fill="x", pady=(4, 12))
        hm = tk.Canvas(c1, width=180, height=76, bg=pal.surface_sunken, highlightthickness=0, bd=0)
        hm.pack(anchor="w")
        for col_i in range(12):
            for row_i in range(5):
                x1, y1 = col_i * 15, row_i * 15
                lit = (col_i == 11 and row_i == 4 and len(self._sessions) > 0) or (col_i + row_i) % 7 == 0
                hm.create_rectangle(x1, y1, x1 + 11, y1 + 11, fill=pal.canopy if lit else pal.hairline, outline="")

        # Card 2: Words & Commands
        c2 = tk.Frame(grid, bg=pal.surface_sunken, highlightbackground=pal.hairline, highlightthickness=1, padx=18, pady=16)
        c2.grid(row=0, column=1, padx=5, sticky="nsew")
        total_words = sum(len(s.command.split()) for s in self._sessions)
        tk.Label(c2, text="Words & commands", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_LABEL, anchor="w").pack(fill="x")
        tk.Label(c2, text=str(total_words), bg=pal.surface_sunken, fg=pal.ink, font=("Segoe UI", 22, "bold"), anchor="w").pack(fill="x", pady=(6, 4))
        tk.Label(c2, text=f"{len(self._sessions)} total runs\nInstant + planner fallback", bg=pal.surface_sunken, fg=pal.ink3, font=FONT_CALLOUT, justify="left", anchor="w").pack(fill="x")

        # Card 3: Deep Teal Speed Gauge Card (matching Wispr Insights reference)
        c3 = tk.Frame(grid, bg="#0A2E28", padx=18, pady=16)
        c3.grid(row=0, column=2, padx=(10, 0), sticky="nsew")
        tk.Label(c3, text="Instant command speed", bg="#0A2E28", fg="#D1FAE5", font=FONT_LABEL, anchor="w").pack(fill="x")
        arc = tk.Canvas(c3, width=160, height=110, bg="#0A2E28", highlightthickness=0, bd=0)
        arc.pack(pady=(10, 0))
        arc.create_arc(16, 14, 144, 142, start=0, extent=180, style="arc", outline="#1B4D44", width=12)
        arc.create_arc(16, 14, 144, 142, start=35, extent=145, style="arc", outline="#6EE7B7", width=12)
        arc.create_text(80, 74, text="< 5 ms", fill="#FFFFFF", font=("Segoe UI", 16, "bold"))
        arc.create_text(80, 96, text="Local instant layer", fill="#A7F3D0", font=FONT_CAPTION)

    def _render_history(self) -> None:
        root = self._clear_content()
        pal = self.palette
        self._hero_mark_cv = None
        self._onboard_cv = None
        tk.Label(root, text="History", bg=pal.surface, fg=pal.ink, font=("Segoe UI", 20, "bold"), anchor="w").pack(fill="x", pady=(0, 12))

        sbox = tk.Frame(root, bg=pal.surface_sunken, highlightbackground=pal.hairline, highlightthickness=1, padx=12, pady=6)
        sbox.pack(fill="x", pady=(0, 14))
        svar = tk.StringVar(value=self._search_q)
        sent = tk.Entry(sbox, textvariable=svar, bg=pal.surface_sunken, fg=pal.ink, insertbackground=pal.ink, relief="flat", font=FONT_BODY)
        sent.pack(fill="x")
        sent.bind("<KeyRelease>", lambda _e: (setattr(self, "_search_q", svar.get()), self._render_history()))

        items = [s for s in self._sessions if not self._search_q or self._search_q.lower() in s.command.lower() or self._search_q.lower() in s.transcript.lower()]
        box = tk.Frame(root, bg=pal.surface_sunken, highlightbackground=pal.hairline, highlightthickness=1, padx=18, pady=14)
        box.pack(fill="both", expand=True)
        if not items:
            emp = tk.Frame(box, bg=pal.surface_sunken)
            emp.pack(expand=True)
            scv = tk.Canvas(emp, width=72, height=58, bg=pal.surface_sunken, highlightthickness=0, bd=0)
            _draw_cloud_sprite(scv, self._sprites, 36, 30, 44, cloud_motion_offsets("sleeping", 0.0))
            scv.pack(pady=(0, 8))
            tk.Label(emp, text="No matching sessions yet.", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_BODY).pack()
            return
        for idx, s in enumerate(items[:10]):
            hdr = tk.Frame(box, bg=pal.surface_sunken, pady=6, cursor="hand2")
            hdr.pack(fill="x")
            tk.Label(hdr, text=f"{s.started_at}  ·  {s.command[:54]}", bg=pal.surface_sunken, fg=pal.ink, font=FONT_LABEL).pack(side="left")
            tk.Label(hdr, text=f"{s.result} · {s.duration_s:.1f}s", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_CAPTION).pack(side="right")
            hdr.bind("<Button-1>", lambda _e, i=idx: (setattr(self, "_expanded_idx", None if self._expanded_idx == i else i), self._render_history()))
            if self._expanded_idx == idx:
                det = tk.Frame(box, bg=pal.surface, padx=12, pady=8)
                det.pack(fill="x", pady=(0, 6))
                tk.Label(det, text=f"Transcript: {s.transcript or s.command}", bg=pal.surface, fg=pal.ink2, font=FONT_CALLOUT, anchor="w").pack(fill="x")
                if s.steps:
                    tk.Label(det, text="Steps: " + " → ".join(s.steps), bg=pal.surface, fg=pal.ink3, font=FONT_CAPTION, anchor="w", wraplength=720).pack(fill="x", pady=(4, 0))
            tk.Frame(box, bg=pal.hairline, height=1).pack(fill="x")

    def _render_commands(self) -> None:
        root = self._clear_content()
        pal = self.palette
        tk.Label(root, text="Instant Commands", bg=pal.surface, fg=pal.ink, font=("Segoe UI", 20, "bold"), anchor="w").pack(fill="x", pady=(0, 4))
        tk.Label(root, text="Matched locally with zero model latency — English, Spanish, and Hindi/Hinglish.", bg=pal.surface, fg=pal.ink2, font=FONT_CALLOUT, anchor="w").pack(fill="x", pady=(0, 14))

        for grp, rows in INSTANT_COMMAND_GROUPS:
            card = tk.Frame(root, bg=pal.surface_sunken, highlightbackground=pal.hairline, highlightthickness=1, padx=16, pady=10)
            card.pack(fill="x", pady=(0, 10))
            tk.Label(card, text=grp.upper(), bg=pal.surface_sunken, fg=pal.canopy, font=FONT_CAPTION, anchor="w").pack(fill="x", pady=(0, 4))
            for name, phrases in rows:
                r = tk.Frame(card, bg=pal.surface_sunken)
                r.pack(fill="x", pady=2)
                tk.Label(r, text=name, bg=pal.surface_sunken, fg=pal.ink, font=FONT_LABEL, width=22, anchor="w").pack(side="left")
                tk.Label(r, text=phrases, bg=pal.surface_sunken, fg=pal.ink2, font=FONT_MONO, anchor="w").pack(side="left", fill="x", expand=True)

    def _render_settings(self) -> None:
        root = self._clear_content()
        pal = self.palette
        tk.Label(root, text="Settings", bg=pal.surface, fg=pal.ink, font=("Segoe UI", 20, "bold"), anchor="w").pack(fill="x", pady=(0, 14))

        tabs = tk.Frame(root, bg=pal.surface)
        tabs.pack(fill="x", pady=(0, 14))
        for tname in ("General", "Voice", "Models", "Safety", "About"):
            sel = self._settings_tab == tname
            tk.Button(
                tabs, text=tname, command=lambda t=tname: (setattr(self, "_settings_tab", t), self._render_settings()),
                bg=pal.canopy if sel else pal.surface_sunken, fg="#FFFFFF" if sel else pal.ink2,
                relief="flat", padx=14, pady=6, font=FONT_LABEL, cursor="hand2",
            ).pack(side="left", padx=(0, 8))

        card = tk.Frame(root, bg=pal.surface_sunken, highlightbackground=pal.hairline, highlightthickness=1, padx=20, pady=18)
        card.pack(fill="both", expand=True)

        autostart_var = tk.BooleanVar(value=is_autostart_enabled())
        tray_var = tk.BooleanVar(value=self.app_state.show_tray_icon)
        reduce_var = tk.BooleanVar(value=self.app_state.reduce_motion)
        theme_var = tk.StringVar(value=self.app_state.theme_mode)
        speak_var = tk.BooleanVar(value=self.cfg.speak_replies)
        lang_var = tk.StringVar(value=self.app_state.language)
        prov_var = tk.StringVar(value=self.cfg.provider)
        stt_var = tk.StringVar(value=self.cfg.stt)
        dec_var = tk.StringVar(value=self.cfg.decider)
        conf_var = tk.BooleanVar(value=self.cfg.confirmations)
        mode_var = tk.StringVar(value=self.cfg.mode)
        new_key_vars = {env: tk.StringVar(value="") for env, _ in KEY_FIELDS}

        tab = self._settings_tab
        if tab == "General":
            tk.Label(card, text=f"Global Hotkey: {self.app_state.hotkey}", bg=pal.surface_sunken, fg=pal.ink, font=FONT_BODY).pack(anchor="w", pady=(0, 10))
            tk.Checkbutton(card, text="Launch OpenSkiee at Windows startup", variable=autostart_var, bg=pal.surface_sunken, fg=pal.ink, selectcolor=pal.surface, font=FONT_BODY).pack(anchor="w", pady=4)
            tk.Checkbutton(card, text="Show system tray icon", variable=tray_var, bg=pal.surface_sunken, fg=pal.ink, selectcolor=pal.surface, font=FONT_BODY).pack(anchor="w", pady=4)
            tk.Checkbutton(card, text="Reduce motion (disable animations)", variable=reduce_var, bg=pal.surface_sunken, fg=pal.ink, selectcolor=pal.surface, font=FONT_BODY).pack(anchor="w", pady=4)
            tk.Label(card, text="THEME", bg=pal.surface_sunken, fg=pal.ink3, font=FONT_CAPTION).pack(anchor="w", pady=(12, 4))
            tr = tk.Frame(card, bg=pal.surface_sunken)
            tr.pack(anchor="w", pady=(0, 12))
            for tm in ("dark", "light", "system"):
                tk.Radiobutton(tr, text=tm.title(), variable=theme_var, value=tm, bg=pal.surface_sunken, fg=pal.ink, selectcolor=pal.surface).pack(side="left", padx=(0, 14))
            ar = tk.Frame(card, bg=pal.surface_sunken)
            ar.pack(anchor="w", pady=(8, 0))
            tk.Button(ar, text="Reset Pill Position", command=lambda: (self.pill.reset_position(), self._save_pill_pos((0, 0))), bg=pal.surface_hover, fg=pal.ink, relief="flat", padx=12, pady=6, font=FONT_CALLOUT, cursor="hand2").pack(side="left", padx=(0, 8))
            tk.Button(ar, text="Run Onboarding", command=lambda: self._render_onboarding(0), bg=pal.surface_hover, fg=pal.ink, relief="flat", padx=12, pady=6, font=FONT_CALLOUT, cursor="hand2").pack(side="left")
        elif tab == "Voice":
            tk.Label(card, text="LANGUAGE", bg=pal.surface_sunken, fg=pal.ink3, font=FONT_CAPTION).pack(anchor="w")
            tk.Entry(card, textvariable=lang_var, bg=pal.surface, fg=pal.ink, relief="flat", bd=6, font=FONT_BODY, width=28).pack(anchor="w", pady=(4, 12))
            tk.Checkbutton(card, text="Speak replies aloud", variable=speak_var, bg=pal.surface_sunken, fg=pal.ink, selectcolor=pal.surface, font=FONT_BODY).pack(anchor="w", pady=4)
        elif tab == "Models":
            for lbl, var in (("Provider", prov_var), ("STT", stt_var), ("Decider", dec_var)):
                r = tk.Frame(card, bg=pal.surface_sunken)
                r.pack(fill="x", pady=3)
                tk.Label(r, text=lbl, bg=pal.surface_sunken, fg=pal.ink2, font=FONT_CAPTION, width=10, anchor="w").pack(side="left")
                tk.Entry(r, textvariable=var, bg=pal.surface, fg=pal.ink, relief="flat", bd=4, font=FONT_CALLOUT).pack(side="left", fill="x", expand=True)
            tk.Label(card, text="API KEYS (DPAPI ENCRYPTED — KEYS ARE NEVER DISPLAYED)", bg=pal.surface_sunken, fg=pal.ink3, font=FONT_CAPTION).pack(anchor="w", pady=(12, 4))
            for env_name, label in KEY_FIELDS:
                r = tk.Frame(card, bg=pal.surface_sunken)
                r.pack(fill="x", pady=2)
                saved = bool(self.keys.get(env_name))
                tk.Label(r, text=label.split("(")[0].strip(), bg=pal.surface_sunken, fg=pal.ink, font=FONT_CAPTION, width=22, anchor="w").pack(side="left")
                tk.Label(r, text="Saved" if saved else "Not set", bg=pal.landed_soft if saved else pal.surface, fg=pal.landed if saved else pal.ink3, font=FONT_CAPTION, padx=6).pack(side="left", padx=(0, 8))
                tk.Entry(r, textvariable=new_key_vars[env_name], show="•", bg=pal.surface, fg=pal.ink, relief="flat", bd=3, font=FONT_MONO).pack(side="left", fill="x", expand=True)
        elif tab == "Safety":
            tk.Label(card, text="EXECUTION MODE", bg=pal.surface_sunken, fg=pal.ink3, font=FONT_CAPTION).pack(anchor="w", pady=(0, 4))
            for mkey, mtitle, mdesc in MODE_META:
                tk.Radiobutton(card, text=f"{mtitle} — {mdesc}", variable=mode_var, value=mkey, bg=pal.surface_sunken, fg=pal.ink, selectcolor=pal.surface, font=FONT_CALLOUT).pack(anchor="w", pady=2)
            tk.Checkbutton(card, text="Confirm before send, delete, purchase, or password", variable=conf_var, bg=pal.surface_sunken, fg=pal.ink, selectcolor=pal.surface, font=FONT_BODY).pack(anchor="w", pady=(12, 4))
            tk.Label(card, text="Emergency Stop: press Esc twice anytime to halt and release held keys.", bg=pal.surface_sunken, fg=pal.ink3, font=FONT_CAPTION).pack(anchor="w")
        elif tab == "About":
            tk.Label(card, text=f"OpenSkiee v{__version__}", bg=pal.surface_sunken, fg=pal.ink, font=("Segoe UI", 16, "bold")).pack(anchor="w")
            tk.Label(
                card,
                text="Windows-first, Hindi-first voice desktop agent.\nMIT License · OpenSkiee is based on the open-source Freefall project (MIT licence).",
                bg=pal.surface_sunken,
                fg=pal.ink2,
                font=FONT_BODY,
                justify="left",
            ).pack(anchor="w", pady=(6, 0))

        def save_all() -> None:
            for env, var in new_key_vars.items():
                val = var.get().strip()
                if val:
                    self.keys = self.keystore.set_key(env, val)
            self.cfg.provider = prov_var.get().strip()
            self.cfg.stt = stt_var.get().strip()
            self.cfg.decider = dec_var.get().strip()
            self.cfg.speak_replies = bool(speak_var.get())
            self.cfg.confirmations = bool(conf_var.get())
            set_autostart_enabled(bool(autostart_var.get()))
            self.app_state.show_tray_icon = bool(tray_var.get())
            self.app_state.reduce_motion = bool(reduce_var.get())
            self.app_state.theme_mode = theme_var.get()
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
            self.client.reconnect(self.cfg, self.keys)
            self.overlay_win.model = self.client.overlay
            self._build_shell()

        tk.Button(root, text="Save Changes", command=save_all, bg=pal.canopy, fg="#FFFFFF", relief="flat", padx=20, pady=8, font=FONT_LABEL, cursor="hand2").pack(anchor="e", pady=(12, 0))

    def _render_onboarding(self, idx: int) -> None:
        root = self._clear_content()
        pal = self.palette
        self._hero_mark_cv = None
        titles = (
            "Welcome to OpenSkiee",
            "Check your microphone",
            "Your global hotkey",
            "Connect a model (optional)",
            "Try your first command",
            "You're ready",
        )
        tk.Label(root, text=f"STEP {idx + 1} OF 6", bg=pal.surface, fg=pal.canopy, font=FONT_CAPTION, anchor="w").pack(fill="x", pady=(8, 4))
        tk.Label(root, text=titles[idx], bg=pal.surface, fg=pal.ink, font=("Segoe UI", 22, "bold"), anchor="w").pack(fill="x", pady=(0, 16))
        card = tk.Frame(root, bg=pal.surface_sunken, highlightbackground=pal.hairline, highlightthickness=1, padx=24, pady=24)
        card.pack(fill="both", expand=True, pady=(0, 16))

        key_var = tk.StringVar(value="")
        if idx == 0:
            self._onboard_t0 = time.monotonic()
            ocv = tk.Canvas(card, width=140, height=110, bg=pal.surface_sunken, highlightthickness=0, bd=0)
            _draw_cloud_sprite(ocv, self._sprites, 70, 56, 84, CloudPose())
            ocv.pack(pady=(4, 12))
            self._onboard_cv = ocv
            tk.Label(card, text="OpenSkiee runs silently in the background with a minimal floating pill.\nIt starts in Dry-run mode by default — nothing is clicked without your permission.", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_BODY, justify="center").pack()
        else:
            self._onboard_cv = None
        if idx == 1:
            st = tk.Label(card, text="Test that Windows can open your microphone.", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_BODY)
            st.pack(anchor="w", pady=(0, 12))
            tk.Button(card, text="Test Microphone", command=lambda: st.configure(text="✓ Microphone ready." if (self.mic.start() and (self.mic.stop() or True)) else "Mic unavailable.", fg=pal.landed), bg=pal.canopy, fg="#FFFFFF", relief="flat", padx=14, pady=7, font=FONT_LABEL).pack(anchor="w")
        elif idx == 2:
            tk.Label(card, text=f"Hold {self.app_state.hotkey} anywhere to summon the pill and speak.\nPress Esc twice anytime for Emergency Stop.", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_BODY, justify="left").pack(anchor="w")
        elif idx == 3:
            tk.Label(card, text="Optional: paste an OpenAI or OpenRouter key (stored via Windows DPAPI, never shown again).", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_BODY).pack(anchor="w", pady=(0, 10))
            tk.Entry(card, textvariable=key_var, show="•", bg=pal.surface, fg=pal.ink, relief="flat", bd=8, font=FONT_MONO, width=44).pack(anchor="w")
        elif idx == 4:
            demo = tk.Label(card, text="Click below to preview the floating pill in Dry-run mode:", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_BODY)
            demo.pack(anchor="w", pady=(0, 12))
            tk.Button(card, text="Run Pill Demo", command=lambda: (self.pill.pulse_demo("scroll down (dry-run)"), demo.configure(text="✓ Pill demo triggered at bottom-center.", fg=pal.landed)), bg=pal.canopy, fg="#FFFFFF", relief="flat", padx=14, pady=7, font=FONT_LABEL).pack(anchor="w")
        else:
            tk.Label(card, text="Setup complete. Closing this window keeps OpenSkiee running quietly in the background.", bg=pal.surface_sunken, fg=pal.ink2, font=FONT_BODY).pack(anchor="w")

        nav = tk.Frame(root, bg=pal.surface)
        nav.pack(fill="x")

        def finish() -> None:
            if key_var.get().strip():
                v = key_var.get().strip()
                self.keys = self.keystore.set_key("OPENROUTER_API_KEY" if v.startswith("sk-or-") else "OPENAI_API_KEY", v)
                self.client.reconnect(self.cfg, self.keys)
            self.app_state.onboarded = True
            save_app_state(self.app_state)
            self._switch_page("home")

        tk.Button(nav, text="Skip", command=finish, bg=pal.surface, fg=pal.ink3, relief="flat", font=FONT_CALLOUT, cursor="hand2").pack(side="left")
        if idx > 0:
            tk.Button(nav, text="Back", command=lambda: self._render_onboarding(idx - 1), bg=pal.surface_hover, fg=pal.ink, relief="flat", padx=16, pady=7, font=FONT_LABEL, cursor="hand2").pack(side="right", padx=(8, 0))
        tk.Button(nav, text="Finish" if idx == 5 else "Continue →", command=finish if idx == 5 else (lambda: self._render_onboarding(idx + 1)), bg=pal.canopy, fg="#FFFFFF", relief="flat", padx=20, pady=7, font=FONT_LABEL, cursor="hand2").pack(side="right")

    def _show_app(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        _style_win11(self.root, self.palette)

    def _hide(self) -> None:
        try:
            self.app_state.window_geometry = self.root.geometry()
            save_app_state(self.app_state)
        except Exception:
            pass
        self.root.withdraw()

    def _run_text_command(self, text: str) -> None:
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

    def _stop_active(self) -> None:
        self.speaker.stop()
        self._end_talk()
        if self._live_on:
            self.client.set_live(False)
        self.client.stop_task()
        self._active_state = "stopped"
        self.pill.set_state("idle")

    def _dismiss_pill(self) -> None:
        self._stop_active()
        self.pill.bar.visible = False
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
        self._ptt_active = True
        self._ptt_mouse = from_mouse
        if self.mic.start():
            self._sync_pill()
        else:
            self._ptt_active = False
            self._ptt_mouse = False

    def _end_talk(self, from_mouse: bool = False) -> None:
        if (from_mouse and not self._ptt_mouse) or not self._ptt_active:
            return
        self._ptt_active = False
        self._ptt_mouse = False
        for chunk in self.mic.drain():
            self.client.send_audio_chunk(chunk)
        self.mic.stop()
        self._sync_pill()
        self.client.end_audio()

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
        self._logs.append(f"[error:{code}] {message}")
        self._last_error = message
        self.pill.bar.error_text = message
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

        if hotkey_down(self.app_state.hotkey) and not self._ptt_active:
            self._start_talk(from_mouse=False)
        elif self._ptt_active and not self._ptt_mouse and not hotkey_down(self.app_state.hotkey):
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
            if self._side_mark_cv is not None and self._side_mark_cv.winfo_exists():
                spose = cloud_motion_offsets("idle", now_s, reduce_motion=rm)
                _draw_cloud_sprite(self._side_mark_cv, self._sprites, 15, 15, 24, CloudPose(dy=spose.dy * 0.5, blink_amt=spose.blink_amt))
            if self._hero_mark_cv is not None and self._hero_mark_cv.winfo_exists():
                hpose = cloud_motion_offsets("idle", now_s, hovered=self._hero_hover, reduce_motion=rm)
                _draw_cloud_sprite(self._hero_mark_cv, self._sprites, 28, 24, 42, hpose)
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
                _draw_cloud_sprite(self._onboard_cv, self._sprites, 70, 56, 84, opose)

        self.pill.tick()
        self.root.after(28, self._pump)

    def run(self) -> int:
        self._tray.start()
        self.client.start()
        self.root.after(40, self._pump)
        try:
            self.root.mainloop()
        finally:
            self.quit()
        return 0

    def quit(self) -> None:
        if self._quit_flag:
            return
        self._quit_flag = True
        self.mic.stop()
        self.speaker.stop()
        self.confirm_pill.dismiss(notify=False)
        self.answer_card.dismiss()
        self.pill.destroy()
        self._tray.stop()
        self.client.stop()
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass


def main(brain_url: str | None = None, auto_serve: bool = True, minimized: bool = True) -> int:
    """Launch the Windows Freefall desktop app (single-instance)."""
    guard = SingleInstanceGuard()
    if not guard.acquire():
        guard.signal_existing()
        return 0
    try:
        cfg = WinAppConfig(
            brain_url=brain_url or WinAppConfig.brain_url,
            auto_serve=auto_serve,
        )
        return FreefallDesktopApp(cfg, minimized=minimized).run()
    finally:
        guard.release()
