"""OpenSkiee Windows workspace — OpenCode-style dark desktop shell.

The shell owns layout and page rendering only. Session lifecycle, safety and
input stay in :mod:`freefall.winapp.session_client` and ``ui.py``.
"""

from __future__ import annotations

import math
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from typing import Any, Callable, Iterable

from PIL import ImageTk

from .. import __version__
from . import app_glass
from .theme import (
    FONT_BODY,
    FONT_CALLOUT,
    FONT_CAPTION,
    FONT_LABEL,
    FONT_MONO_STRONG,
    INSTANT_COMMAND_GROUPS,
    MODE_META,
    Palette,
    blend_hex,
    rounded_rect_points,
)

FONT = "Segoe UI"
QUICK_COMMANDS = ("Open Chrome", "Neeche scroll karo", "Next tab", "Zoom in", "Scroll down")


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------


def _bg(widget: tk.Misc) -> str:
    try:
        return str(widget.cget("bg"))
    except Exception:
        return "#17171A"


_FONT_CACHE: dict[Any, tkfont.Font] = {}


def _measure(text: str, font: Any) -> int:
    try:
        f = _FONT_CACHE.get(font)
        if f is None:
            f = _FONT_CACHE[font] = tkfont.Font(font=font)
        return f.measure(text)
    except Exception:
        return len(text) * 7


def _label(
    parent: tk.Misc, text: str, size: int = 10, color: str | None = None, bold: bool = False, **kw: Any
) -> tk.Label:
    bg = kw.pop("bg", None) or _bg(parent)
    weight = "bold" if bold else "normal"
    font = kw.pop("font", None) or (FONT, size, weight)
    return tk.Label(parent, text=text, font=font, bg=bg, fg=color or "#F4F4F5", **kw)


def _txt(parent: tk.Misc, text: str, *, bg: str, fg: str, font: Any, **kw: Any) -> tk.Label:
    """Compact flat label (no stock Tk border padding) for workspace content."""
    kw.setdefault("anchor", "w")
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


def _bind_hover_tree(widget: tk.Misc, normal: str, hover: str) -> None:
    """Subtle background hover for a whole row and every child control in it."""
    targets: list[tk.Misc] = []

    def collect(w: tk.Misc) -> None:
        targets.append(w)
        for child in w.winfo_children():
            collect(child)

    collect(widget)

    def paint(col: str) -> None:
        for w in targets:
            try:
                if w.winfo_exists():
                    w.configure(bg=col)
            except Exception:
                pass

    for w in targets:
        w.bind("<Enter>", lambda _e: paint(hover), add="+")
        w.bind("<Leave>", lambda _e: paint(normal), add="+")


def _bind_click_tree(widget: tk.Misc, fn: Callable[[], None]) -> None:
    try:
        widget.bind("<Button-1>", lambda _e: fn(), add="+")
        widget.configure(cursor="hand2")
    except Exception:
        pass
    for child in widget.winfo_children():
        _bind_click_tree(child, fn)


def _draw_icon(cv: tk.Canvas, kind: str, cx: float, cy: float, color: str, s: float = 1.0) -> None:
    """Draw a minimal line icon on ``cv`` (OpenCode-like thin strokes)."""
    w = max(1, int(round(1.5 * s)))

    def p(dx: float, dy: float) -> tuple[float, float]:
        return (cx + dx * s, cy + dy * s)

    if kind == "home":
        cv.create_line(*p(-6, 0), *p(0, -6), *p(6, 0), fill=color, width=w, capstyle="round", joinstyle="round")
        cv.create_line(
            *p(-4, -1), *p(-4, 5), *p(4, 5), *p(4, -1), fill=color, width=w, capstyle="round", joinstyle="round"
        )
    elif kind == "search":
        cv.create_oval(*p(-5, -5), *p(2, 2), outline=color, width=w)
        cv.create_line(*p(1.5, 1.5), *p(5.5, 5.5), fill=color, width=w, capstyle="round")
    elif kind == "clock":
        cv.create_oval(*p(-5.5, -5.5), *p(5.5, 5.5), outline=color, width=w)
        cv.create_line(*p(0, -3), *p(0, 0.5), *p(2.6, 1.8), fill=color, width=w, capstyle="round", joinstyle="round")
    elif kind == "bolt":
        cv.create_polygon(
            *p(1, -6),
            *p(-4, 0.5),
            *p(-0.5, 0.5),
            *p(-1, 6),
            *p(4, -0.5),
            *p(0.5, -0.5),
            fill=color,
            outline="",
        )
    elif kind == "chart":
        cv.create_line(*p(-5, 5), *p(5, 5), fill=color, width=w, capstyle="round")
        cv.create_line(*p(-3.5, 5), *p(-3.5, 0), fill=color, width=w, capstyle="round")
        cv.create_line(*p(0, 5), *p(0, -4), fill=color, width=w, capstyle="round")
        cv.create_line(*p(3.5, 5), *p(3.5, -1.5), fill=color, width=w, capstyle="round")
    elif kind == "gear":
        cv.create_oval(*p(-3.2, -3.2), *p(3.2, 3.2), outline=color, width=w)
        cv.create_oval(*p(-0.9, -0.9), *p(0.9, 0.9), outline=color, width=w)
        for i in range(6):
            a = math.radians(i * 60)
            cv.create_line(
                *p(math.cos(a) * 4.0, math.sin(a) * 4.0),
                *p(math.cos(a) * 6.2, math.sin(a) * 6.2),
                fill=color,
                width=w,
                capstyle="round",
            )
    elif kind == "edit":
        cv.create_line(*p(-4.5, 4.5), *p(3.2, -3.2), fill=color, width=w, capstyle="round")
        cv.create_line(*p(1.4, -5.2), *p(4.6, -2.0), fill=color, width=w, capstyle="round")
        cv.create_line(*p(-4.5, 4.5), *p(-5.6, 5.6), fill=color, width=w, capstyle="round")
    elif kind == "plus":
        cv.create_line(*p(-5, 0), *p(5, 0), fill=color, width=w, capstyle="round")
        cv.create_line(*p(0, -5), *p(0, 5), fill=color, width=w, capstyle="round")
    elif kind == "mic":
        cv.create_oval(cx - 2.4 * s, cy - 6 * s, cx + 2.4 * s, cy + 1 * s, outline=color, width=w)
        cv.create_arc(
            cx - 4.6 * s,
            cy - 3.6 * s,
            cx + 4.6 * s,
            cy + 3.4 * s,
            start=180,
            extent=180,
            style="arc",
            outline=color,
            width=w,
        )
        cv.create_line(cx, cy + 3.4 * s, cx, cy + 5.6 * s, fill=color, width=w, capstyle="round")
        cv.create_line(cx - 3 * s, cy + 5.6 * s, cx + 3 * s, cy + 5.6 * s, fill=color, width=w, capstyle="round")
    elif kind == "arrow-up":
        cv.create_line(*p(0, 5), *p(0, -5), fill=color, width=w, capstyle="round")
        cv.create_line(*p(-4, -1), *p(0, -5), *p(4, -1), fill=color, width=w, capstyle="round", joinstyle="round")
    elif kind == "stop":
        cv.create_rectangle(*p(-3.4, -3.4), *p(3.4, 3.4), fill=color, outline="")
    elif kind == "close":
        cv.create_line(*p(-4, -4), *p(4, 4), fill=color, width=w, capstyle="round")
        cv.create_line(*p(4, -4), *p(-4, 4), fill=color, width=w, capstyle="round")
    elif kind == "check":
        cv.create_line(
            *p(-4.5, 0.5), *p(-1.2, 4), *p(4.8, -3.6), fill=color, width=w, capstyle="round", joinstyle="round"
        )
    elif kind == "chevron":
        cv.create_line(
            *p(-3.5, -1.8), *p(0, 1.8), *p(3.5, -1.8), fill=color, width=w, capstyle="round", joinstyle="round"
        )
    elif kind == "spark":
        cv.create_line(*p(0, -5), *p(0, 5), fill=color, width=w, capstyle="round")
        cv.create_line(*p(-5, 0), *p(5, 0), fill=color, width=w, capstyle="round")
        cv.create_line(*p(-3, -3), *p(3, 3), fill=color, width=max(1, w - 1), capstyle="round")
        cv.create_line(*p(3, -3), *p(-3, 3), fill=color, width=max(1, w - 1), capstyle="round")
    elif kind == "layers":
        cv.create_polygon(*p(0, -5.5), *p(5.5, -2.5), *p(0, 0.5), *p(-5.5, -2.5), outline=color, fill="", width=w)
        cv.create_line(
            *p(-5.5, 0.5), *p(0, 3.5), *p(5.5, 0.5), fill=color, width=w, capstyle="round", joinstyle="round"
        )
    else:
        cv.create_oval(*p(-4, -4), *p(4, 4), outline=color, width=w)


class _PillButton(tk.Canvas):
    """Rounded capsule button used for every chip/pill in the workspace."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None] | None = None,
        *,
        pal: Palette,
        bg: str | None = None,
        hover: str | None = None,
        fg: str | None = None,
        border: str | None = None,
        font: Any = None,
        height: int = 28,
        padx: int = 12,
        radius: int | None = None,
        dot: str | None = None,
        icon: str | None = None,
        accent: bool = False,
        selected: bool = False,
        stretch: bool = False,
        align: str = "center",
        **kw: Any,
    ):
        self._pal = pal
        self._text = text
        self._command = command
        self._font = font or FONT_CALLOUT
        self._padx = padx
        self._height = height
        self._radius = radius if radius is not None else height // 2
        self._dot = dot
        self._icon = icon
        self._stretch = stretch
        self._align = align
        self._hovered = False
        self._pressed = False
        if accent or selected:
            self._bg = bg or pal.canopy
            self._fg = fg or "#FFFFFF"
            self._border = border or self._bg
            self._hover = hover or (
                pal.canopy_hi if (bg is None or bg == pal.canopy) else blend_hex(self._bg, "#FFFFFF", 0.12)
            )
        else:
            self._bg = bg or pal.surface_hover
            self._fg = fg or pal.ink2
            self._border = border or pal.hairline_strong
            self._hover = hover or blend_hex(self._bg, pal.ink, 0.08)
        self._text_w = _measure(text, self._font) if text else 0
        extra = (12 if dot else 0) + (18 if icon else 0)
        self._req_w = max(height, self._text_w + padx * 2 + extra)
        self._cw = max(10, self._req_w) if stretch else self._req_w
        super().__init__(
            parent,
            width=self._cw,
            height=height,
            bg=_bg(parent),
            highlightthickness=0,
            bd=0,
            cursor="hand2" if command is not None else "",
            **kw,
        )
        self.bind("<Configure>", self._on_configure)
        if command is not None:
            self.bind("<Enter>", self._on_enter)
            self.bind("<Leave>", self._on_leave)
            self.bind("<ButtonPress-1>", self._on_press)
            self.bind("<ButtonRelease-1>", self._on_release)
        self._draw()

    def _on_configure(self, evt: Any) -> None:
        if self._stretch and evt.width and evt.width != self._cw:
            self._cw = max(self._req_w, int(evt.width))
            self._draw()

    def _on_enter(self, _e: Any) -> None:
        self._hovered = True
        self._draw()

    def _on_leave(self, _e: Any) -> None:
        self._hovered = False
        self._pressed = False
        self._draw()

    def _on_press(self, _e: Any) -> None:
        self._pressed = True
        self._draw()

    def _on_release(self, evt: Any) -> None:
        was = self._pressed
        self._pressed = False
        self._draw()
        if was and 0 <= evt.x <= self._cw and 0 <= evt.y <= self._height and self._command is not None:
            self._command()

    def set_colors(self, bg: str, hover: str, fg: str, border: str) -> None:
        self._bg, self._hover, self._fg, self._border = bg, hover, fg, border
        self._draw()

    def set_text(self, text: str) -> None:
        self._text = text
        self._text_w = _measure(text, self._font) if text else 0
        extra = (12 if self._dot else 0) + (18 if self._icon else 0)
        self._req_w = max(self._height, self._text_w + self._padx * 2 + extra)
        if not self._stretch:
            self._cw = self._req_w
            self.configure(width=self._cw)
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = self._cw, self._height
        fill = self._hover if (self._hovered or self._pressed) else self._bg
        inset = 2.0 if (self._pressed and self._command is not None) else 1.0
        pts = rounded_rect_points(inset, inset, w - inset, h - inset, max(2, self._radius))
        self.create_polygon(pts, fill=fill, outline=self._border, width=1, smooth=True)
        cy = h / 2.0
        if self._stretch and self._align == "w":
            x = self._padx
            if self._dot:
                self.create_oval(x, cy - 3, x + 6, cy + 3, fill=self._dot, outline="")
                x += 12
            if self._icon:
                _draw_icon(self, self._icon, x + 7, cy, self._fg, 0.9)
                x += 18
            if self._text:
                self.create_text(x, cy, text=self._text, fill=self._fg, font=self._font, anchor="w")
            return
        total = self._text_w + (12 if self._dot else 0) + (18 if self._icon else 0)
        x = (w - total) / 2.0
        if self._dot:
            self.create_oval(x, cy - 3, x + 6, cy + 3, fill=self._dot, outline="")
            x += 12
        if self._icon:
            _draw_icon(self, self._icon, x + 7, cy, self._fg, 0.9)
            x += 18
        if self._text:
            self.create_text(x + self._text_w / 2.0, cy, text=self._text, fill=self._fg, font=self._font)


def _pill(
    parent: tk.Misc,
    text: str,
    command: Callable[[], None] | None,
    pal: Palette,
    **kw: Any,
) -> _PillButton:
    return _PillButton(parent, text, command, pal=pal, **kw)


def _keycap(parent: tk.Misc, text: str, pal: Palette) -> _PillButton:
    return _PillButton(
        parent,
        text,
        None,
        pal=pal,
        bg=blend_hex(pal.surface_sunken, pal.ink, 0.07),
        fg=pal.ink2,
        border=pal.hairline_strong,
        font=FONT_MONO_STRONG,
        height=22,
        padx=8,
        radius=6,
    )


def _card(
    parent: tk.Misc,
    pal: Palette,
    *,
    bg: str | None = None,
    border: str | None = None,
    radius: int = 12,
    padx: int = 14,
    pady: int = 12,
    stretch: bool = False,
) -> tuple[tk.Canvas, tk.Frame]:
    """Rounded card: canvas paints the rounded background, inner frame holds content."""
    outer_bg = _bg(parent)
    fill = bg or pal.surface_hover
    line = border or pal.hairline
    cv = tk.Canvas(parent, bg=outer_bg, highlightthickness=0, bd=0, height=110 if stretch else 96)
    inner = tk.Frame(cv, bg=fill)
    win = cv.create_window(padx, pady, window=inner, anchor="nw")

    def redraw() -> None:
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 6 or h < 6:
            return
        cv.delete("cardbg")
        cv.create_polygon(
            rounded_rect_points(1, 1, w - 1, h - 1, radius),
            fill=fill,
            outline=line,
            width=1,
            smooth=True,
            tags="cardbg",
        )
        cv.tag_lower("cardbg")

    def fit_canvas() -> None:
        if stretch:
            return
        try:
            if not cv.winfo_exists() or not inner.winfo_exists():
                return
            need = max(20, inner.winfo_reqheight() + pady * 2)
            cur = int(float(cv.cget("height")))
            if cur != need:
                cv.configure(height=need)
        except Exception:
            pass

    def on_cv(evt: Any) -> None:
        cv.itemconfigure(win, width=max(10, evt.width - padx * 2))
        if stretch:
            cv.itemconfigure(win, height=max(10, evt.height - pady * 2))
        redraw()

    def on_inner(_evt: Any) -> None:
        fit_canvas()

    cv.bind("<Configure>", on_cv)
    inner.bind("<Configure>", on_inner)
    if stretch:
        cv.configure(height=110)
    else:
        cv.after_idle(fit_canvas)
    return cv, inner


class _Toggle(tk.Canvas):
    """Apple-style pill switch bound to a BooleanVar (Pillow-rendered, crisp)."""

    WIDTH, HEIGHT = 50, 30

    def __init__(
        self,
        parent: tk.Misc,
        var: tk.BooleanVar,
        *,
        pal: Palette,
        command: Callable[[], None] | None = None,
        blue_accent: bool = False,
    ):
        super().__init__(
            parent,
            width=self.WIDTH,
            height=self.HEIGHT,
            bg=_bg(parent),
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._var = var
        self._pal = pal
        self._command = command
        self._blue_accent = blue_accent
        self._hover = False
        self._pressed = False
        self._photo: Any = None
        self._trace = var.trace_add("write", lambda *a: self._draw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Destroy>", self._destroyed)
        self._draw()

    def _set_hover(self, on: bool) -> None:
        self._hover = on
        self._pressed = False
        self._draw()

    def _on_press(self, _evt: Any) -> None:
        self._pressed = True
        self._draw()

    def _on_release(self, evt: Any) -> None:
        was = self._pressed
        self._pressed = False
        self._draw()
        if was and 0 <= evt.x <= self.WIDTH and 0 <= evt.y <= self.HEIGHT:
            self._var.set(not bool(self._var.get()))
            if self._command is not None:
                self._command()

    def _destroyed(self, evt: Any) -> None:
        if evt.widget is not self:
            return
        try:
            self._var.trace_remove("write", self._trace)
        except Exception:
            pass

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        p = self._pal
        on = bool(self._var.get())
        img = app_glass.toggle_image(on, self._hover, self._pressed, p.switch_on, p.switch_off)
        self._photo = ImageTk.PhotoImage(img, master=self)
        self.delete("all")
        self.create_image(self.WIDTH / 2.0, self.HEIGHT / 2.0, image=self._photo)


class _SegmentedControl(tk.Canvas):
    """macOS-style segmented control drawn as one anti-aliased Pillow tile."""

    def __init__(
        self,
        parent: tk.Misc,
        var: tk.Variable,
        options: Iterable[Any],
        pal: Palette,
        *,
        font: Any = None,
        height: int = 28,
        padx: int = 12,
    ):
        self._var = var
        self._pal = pal
        self._height = max(18, int(height))
        opts: list[tuple[str, str]] = []
        for opt in options:
            if isinstance(opt, tuple):
                opts.append((str(opt[0]), str(opt[1])))
            else:
                opts.append((str(opt), str(opt)))
        self._values = tuple(v for v, _ in opts)
        self._labels = tuple(lbl for _, lbl in opts)
        pt = 9
        if isinstance(font, tuple) and len(font) > 1 and isinstance(font[1], (int, float)):
            pt = int(font[1])
        try:
            px_per_pt = float(parent.winfo_fpixels("1p"))
        except Exception:
            px_per_pt = 96 / 72.0
        self._font_px = max(10, int(round(pt * px_per_pt)))
        self._widths = app_glass.segment_widths(self._labels, self._font_px, int(padx), 0)
        self._total_w = int(sum(self._widths)) + 4
        self._hover = -1
        self._photo: Any = None
        super().__init__(
            parent,
            width=self._total_w,
            height=self._height,
            bg=_bg(parent),
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._draw()
        self._trace = var.trace_add("write", lambda *a: self._draw())
        self.bind("<Destroy>", self._on_destroy)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(-1))

    def _idx_at(self, x: float) -> int:
        pos = 2.0
        for i, w in enumerate(self._widths):
            if pos <= x <= pos + w:
                return i
            pos += w
        return -1

    def _selected_idx(self) -> int:
        try:
            val = str(self._var.get())
        except Exception:
            return -1
        try:
            return self._values.index(val)
        except ValueError:
            return -1

    def _set_hover(self, idx: int) -> None:
        if idx == self._hover:
            return
        self._hover = idx
        self._draw()

    def _on_motion(self, evt: Any) -> None:
        self._set_hover(self._idx_at(evt.x))

    def _on_click(self, evt: Any) -> None:
        idx = self._idx_at(evt.x)
        if 0 <= idx < len(self._values) and self._values[idx] != self._var.get():
            self._var.set(self._values[idx])

    def _on_destroy(self, evt: Any) -> None:
        if evt.widget is not self:
            return
        try:
            self._var.trace_remove("write", self._trace)
        except Exception:
            pass

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        p = self._pal
        dark = p.is_dark
        sel = self._selected_idx()
        sel_rim = (
            blend_hex(p.seg_selected_top, "#FFFFFF", 0.22) if dark else blend_hex(p.seg_selected_top, "#000000", 0.06)
        )
        hover_fill = (255, 255, 255, 18) if dark else (0, 0, 0, 10)
        img = app_glass.segmented_image(
            self._widths,
            self._labels,
            sel,
            self._hover if sel != self._hover else -1,
            self._height,
            self._font_px,
            p.seg_track,
            p.seg_track_rim,
            p.seg_selected_top,
            p.seg_selected_bottom,
            sel_rim,
            p.seg_selected_text,
            p.seg_text,
            hover_fill,
        )
        self._photo = ImageTk.PhotoImage(img, master=self)
        self.delete("all")
        self.create_image(0, 0, image=self._photo, anchor="nw")


class GlassCard(tk.Canvas):
    """Rounded Apple-style inset card: anti-aliased gradient + rim, auto height."""

    def __init__(
        self,
        parent: tk.Misc,
        pal: Palette,
        *,
        padx: int = 16,
        pady: int = 6,
        radius: int = 15,
        fill: str | None = None,
        stretch: bool = False,
        **kw: Any,
    ):
        self._pal = pal
        self._outer_bg = _bg(parent)
        self._fill = fill or pal.glass_card
        self._inner_bg = kw.pop("inner_bg", None) or self._fill
        super().__init__(
            parent,
            bg=self._outer_bg,
            highlightthickness=0,
            bd=0,
            height=int(kw.pop("height", 60)),
            **kw,
        )
        self.inner = tk.Frame(self, bg=self._inner_bg)
        self._win = self.create_window(padx, pady, window=self.inner, anchor="nw")
        self._img_item = self.create_image(0, 0, anchor="nw")
        self._photo: Any = None
        self._padx, self._pady = int(padx), int(pady)
        self._radius, self._stretch = int(radius), bool(stretch)
        self._size = (0, 0)
        self.bind("<Configure>", self._on_configure)
        self.inner.bind("<Configure>", self._on_inner)

    def _on_inner(self, _evt: Any) -> None:
        if self._stretch:
            return
        try:
            if not self.winfo_exists() or not self.inner.winfo_exists():
                return
            need = max(20, self.inner.winfo_reqheight() + self._pady * 2)
            if int(float(self.cget("height"))) != need:
                self.configure(height=need)
        except Exception:
            pass

    def _on_configure(self, evt: Any) -> None:
        w, h = max(2, int(evt.width)), max(2, int(evt.height))
        try:
            self.itemconfigure(self._win, width=max(10, w - self._padx * 2))
            if self._stretch:
                self.itemconfigure(self._win, height=max(10, h - self._pady * 2))
            if (w, h) == self._size:
                return
            self._size = (w, h)
            p = self._pal
            img = app_glass.card_image(
                w,
                h,
                self._radius,
                p.glass_card_top,
                p.glass_card_bottom,
                p.glass_rim_top,
                p.glass_rim_bottom,
            )
            self._photo = ImageTk.PhotoImage(img, master=self)
            self.itemconfigure(self._img_item, image=self._photo)
            self.tag_lower(self._img_item)
        except Exception:
            pass


class GlassInput(tk.Canvas):
    """Rounded inset text field used by the settings panes."""

    def __init__(
        self,
        parent: tk.Misc,
        pal: Palette,
        var: tk.Variable,
        *,
        width: int = 200,
        height: int = 34,
        font: Any = None,
        show: str = "",
        placeholder: str = "",
    ):
        self._pal = pal
        self._var = var
        self._width, self._height = int(width), int(height)
        self._outer_bg = _bg(parent)
        self._font_spec = font or FONT_BODY
        self._focus = False
        self._photo: Any = None
        super().__init__(
            parent,
            width=self._width,
            height=self._height,
            bg=self._outer_bg,
            highlightthickness=0,
            bd=0,
        )
        self._img_item = self.create_image(0, 0, anchor="nw")
        self.entry = tk.Entry(
            self,
            textvariable=var,
            show=show,
            bg=pal.field_fill,
            fg=pal.ink,
            insertbackground=pal.ink,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=self._font_spec,
            selectbackground=blend_hex(pal.field_fill, pal.canopy, 0.45),
            selectforeground="#FFFFFF",
        )
        self._win = self.create_window(
            11,
            self._height / 2.0,
            window=self.entry,
            anchor="w",
            width=self._width - 22,
            height=self._height - 12,
        )
        self._ph: tk.Label | None = None
        if placeholder:
            self._ph = tk.Label(
                self.entry,
                text=placeholder,
                bg=pal.field_fill,
                fg=pal.glass_muted,
                font=self._font_spec,
                cursor="xterm",
            )
            self._ph.bind("<Button-1>", lambda _e: self.entry.focus_set())
        self._trace = var.trace_add("write", lambda *a: self._sync_placeholder())
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Destroy>", self._on_destroy)
        self._draw()
        self._sync_placeholder()

    def _on_focus_in(self, _e: Any) -> None:
        self._focus = True
        self._draw()
        self._sync_placeholder()

    def _on_focus_out(self, _e: Any) -> None:
        self._focus = False
        self._draw()
        self._sync_placeholder()

    def _on_destroy(self, evt: Any) -> None:
        if evt.widget is not self:
            return
        try:
            self._var.trace_remove("write", self._trace)
        except Exception:
            pass

    def _sync_placeholder(self) -> None:
        ph = self._ph
        if ph is None:
            return
        try:
            if not ph.winfo_exists() or not self.entry.winfo_exists():
                return
            try:
                empty = not str(self._var.get())
            except Exception:
                empty = True
            if empty and not self._focus and self.entry.get() == "":
                ph.place(in_=self.entry, x=1, rely=0.5, anchor="w")
            else:
                ph.place_forget()
        except Exception:
            pass

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        p = self._pal
        rim = p.canopy if self._focus else p.field_border
        img = app_glass.card_image(
            self._width,
            self._height,
            9,
            p.field_fill,
            p.field_fill,
            rim,
            rim,
        )
        self._photo = ImageTk.PhotoImage(img, master=self)
        self.itemconfigure(self._img_item, image=self._photo)
        self.tag_lower(self._img_item)


def _glass_input(
    parent: tk.Misc,
    pal: Palette,
    var: tk.Variable,
    *,
    width: int = 200,
    height: int = 34,
    font: Any = None,
    show: str = "",
    placeholder: str = "",
) -> GlassInput:
    return GlassInput(parent, pal, var, width=width, height=height, font=font, show=show, placeholder=placeholder)


def _entry_field(
    parent: tk.Misc,
    pal: Palette,
    textvariable: tk.Variable,
    *,
    show: str | None = None,
    width: int | None = None,
    font: Any = None,
) -> tk.Entry:
    ent = tk.Entry(
        parent,
        textvariable=textvariable,
        show=show or "",
        bg=pal.surface_sunken,
        fg=pal.ink,
        insertbackground=pal.ink,
        relief="flat",
        highlightthickness=1,
        highlightbackground=pal.hairline,
        highlightcolor=pal.canopy,
        bd=0,
        font=font or FONT_BODY,
    )
    if width:
        ent.configure(width=width)
    return ent


def _choice_bar(
    parent: tk.Misc,
    var: tk.StringVar,
    options: Iterable[Any],
    pal: Palette,
    *,
    font: Any = None,
    height: int = 28,
    padx: int = 12,
) -> tk.Frame:
    """Segmented choice control (Apple-style); returns the wrapper frame."""
    row = tk.Frame(parent, bg=_bg(parent))
    ctrl = _SegmentedControl(
        row,
        var,
        options,
        pal,
        font=font or FONT_CALLOUT,
        height=height,
        padx=padx,
    )
    ctrl.pack(side="left")
    row._segmented = ctrl  # type: ignore[attr-defined]
    return row


def _remove_trace(var: tk.Variable, trace: str) -> None:
    try:
        var.trace_remove("write", trace)
    except Exception:
        pass


def _section_label(
    parent: tk.Misc,
    text: str,
    pal: Palette,
    *,
    trailing: str | None = None,
    command: Callable[[], None] | None = None,
) -> tk.Frame:
    row = tk.Frame(parent, bg=_bg(parent))
    tk.Label(row, text=text.upper(), bg=_bg(parent), fg=pal.ink3, font=(FONT, 8, "bold")).pack(side="left")
    if trailing:
        lbl = tk.Label(
            row, text=trailing, bg=_bg(row), fg=pal.ink2, font=FONT_CAPTION, cursor="hand2" if command else ""
        )
        lbl.pack(side="right")
        if command is not None:
            lbl.bind("<Button-1>", lambda _e: command())
    return row


def _result_style(result: str, pal: Palette) -> tuple[str, str, str, str]:
    r = (result or "").lower()
    if r == "done":
        return pal.landed_soft, pal.landed, pal.landed, "Done"
    if r == "error":
        return pal.cutaway_soft, pal.cutaway, pal.cutaway, "Error"
    return pal.hold_soft, pal.hold, pal.hold, (r.title() or "Stopped")


class _NavItem(tk.Canvas):
    def __init__(self, parent: tk.Misc, key: str, label: str, icon: str, command: Callable[[], None], pal: Palette):
        super().__init__(parent, height=36, bg=_bg(parent), highlightthickness=0, bd=0, cursor="hand2")
        self._key = key
        self._label = label
        self._icon = icon
        self._command = command
        self._pal = pal
        self._selected = False
        self._hover = False
        self._cw = 200
        self._photo: Any = None
        self.pack(fill="x", pady=1)
        self.bind("<Configure>", self._on_cfg)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda _e: self._command())
        self._draw()

    def _on_cfg(self, evt: Any) -> None:
        self._cw = max(40, int(evt.width))
        self._draw()

    def _set_hover(self, on: bool) -> None:
        self._hover = on
        self._draw()

    def set_selected(self, selected: bool) -> None:
        if self._selected != selected:
            self._selected = selected
            self._draw()

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        p = self._pal
        w, h = self._cw, 36
        if self._selected or self._hover:
            if self._selected:
                fill, rim = p.rail_selected, p.rail_selected_rim
            else:
                fill = rim = blend_hex(p.surface, p.ink, 0.035)
            img = app_glass.card_image(w, h, 10, fill, fill, rim, rim)
            self._photo = ImageTk.PhotoImage(img, master=self)
            self.create_image(0, 0, image=self._photo, anchor="nw")
        icon_col = p.canopy if self._selected else (p.ink if self._hover else p.ink2)
        text_col = p.ink if (self._selected or self._hover) else p.ink2
        _draw_icon(self, self._icon, 18, h / 2.0, icon_col, 0.95)
        font = ("Segoe UI Semibold", 10) if self._selected else (FONT, 10)
        self.create_text(37, h / 2.0, text=self._label, fill=text_col, font=font, anchor="w")


class Studio:
    """Shared workspace shell for the OpenSkiee desktop app."""

    _history_filter = "All"
    _commands_group = "All"

    # ------------------------------------------------------------------ shell
    def _brand_image(self, size: int = 28) -> tk.PhotoImage | None:
        cache = getattr(self, "_photo_cache", None)
        if cache is None:
            cache = self._photo_cache = {}
        if size in cache:
            return cache[size]
        path = Path(__file__).resolve().parent / "assets" / "opskiee.png"
        img: tk.PhotoImage | None = None
        try:
            raw = tk.PhotoImage(master=self.root, file=str(path))
            factor = max(1, int(round(raw.width() / float(size))))
            img = raw.subsample(factor, factor)
        except Exception:
            img = None
        cache[size] = img
        return img

    def _load_brand_mark(self, parent: tk.Misc, size: int = 28, *, bg: str | None = None) -> tk.Canvas:
        p = self.palette
        cv = tk.Canvas(parent, width=size + 4, height=size + 4, bg=bg or _bg(parent), highlightthickness=0, bd=0)
        img = self._brand_image(size)
        if img is not None:
            cv.create_image((size + 4) / 2, (size + 4) / 2, image=img)
        else:
            cv.create_polygon(rounded_rect_points(3, 3, size + 1, size + 1, 8), fill=p.canopy, outline="", smooth=True)
            _draw_icon(cv, "spark", (size + 4) / 2, (size + 4) / 2, "#FFFFFF", 0.9)
        return cv

    def _build_shell(self) -> None:
        for child in self.root.winfo_children():
            if not isinstance(child, tk.Toplevel):
                child.destroy()
        p = self.palette
        self.root.configure(bg=p.surface)
        self._nav_btns = {}
        if not hasattr(self, "_draft"):
            self._draft = tk.StringVar(self.root)
        self._draft_traced = getattr(self, "_draft_traced", False)

        shell = tk.Frame(self.root, bg=p.surface)
        shell.pack(fill="both", expand=True)

        # ---- left sidebar (OpenCode-style rail)
        self._sidebar = tk.Frame(shell, bg=p.surface, width=238)
        self._sidebar.pack(side="left", fill="y")
        self._sidebar.pack_propagate(False)
        self._build_sidebar()

        # ---- rounded workspace panel
        wrap = tk.Frame(shell, bg=p.surface)
        wrap.pack(side="left", fill="both", expand=True, padx=(0, 12), pady=12)
        self._panel_cv = tk.Canvas(wrap, bg=p.surface, highlightthickness=0, bd=0)
        self._panel_cv.pack(fill="both", expand=True)
        panel = tk.Frame(self._panel_cv, bg=p.surface_sunken)
        self._panel = panel
        self._panel_win = self._panel_cv.create_window(8, 8, window=panel, anchor="nw")

        def _panel_cfg(evt: Any) -> None:
            w, h = max(120, evt.width), max(100, evt.height)
            self._panel_cv.delete("panelbg")
            self._panel_cv.create_polygon(
                rounded_rect_points(1, 1, w - 1, h - 1, 16),
                fill=p.surface_sunken,
                outline=p.hairline,
                width=1,
                smooth=True,
                tags="panelbg",
            )
            self._panel_cv.tag_lower("panelbg")
            self._panel_cv.itemconfigure(self._panel_win, width=max(80, w - 16), height=max(80, h - 16))

        self._panel_cv.bind("<Configure>", _panel_cfg)

        # header row inside the panel
        header = tk.Frame(panel, bg=p.surface_sunken, height=50)
        header.pack(side="top", fill="x", padx=24, pady=(10, 2))
        header.pack_propagate(False)
        left = tk.Frame(header, bg=p.surface_sunken)
        left.pack(side="left", fill="y")
        self._page_title_lbl = tk.Label(left, text="Home", bg=p.surface_sunken, fg=p.ink, font=(FONT, 13, "bold"))
        self._page_title_lbl.pack(side="left")
        self._page_sub_lbl = tk.Label(left, text="", bg=p.surface_sunken, fg=p.ink3, font=FONT_CALLOUT)
        self._page_sub_lbl.pack(side="left", padx=(12, 0), pady=(3, 0))
        self._header_chips = tk.Frame(header, bg=p.surface_sunken)
        self._header_chips.pack(side="right", fill="y")
        # small mark on the left of the title like OpenCode's workspace header
        self._header_mark_lbl = tk.Label(header, text="◒", bg=p.surface_sunken, fg=p.canopy, font=(FONT, 12, "bold"))
        # (kept hidden: the text title is enough and avoids glyph roulette)

        # body / scrollable content
        self._body = tk.Frame(panel, bg=p.surface_sunken)
        self._body.pack(side="top", fill="both", expand=True)
        self._viewport = tk.Canvas(self._body, bg=p.surface_sunken, highlightthickness=0, bd=0)
        self._viewport.pack(side="left", fill="both", expand=True)
        self._content = tk.Frame(self._viewport, bg=p.surface_sunken, padx=26, pady=10)
        self._content_win = self._viewport.create_window(0, 0, window=self._content, anchor="nw")

        def _fit(evt: Any) -> None:
            width = min(940, max(320, evt.width - 8))
            self._viewport.itemconfigure(self._content_win, width=width)
            self._viewport.coords(self._content_win, max(0, (evt.width - width) // 2), 0)

        self._viewport.bind("<Configure>", _fit)
        self._content.bind("<Configure>", lambda _e: self._viewport.configure(scrollregion=self._viewport.bbox("all")))
        self.root.bind("<MouseWheel>", self._wheel)
        self.root.bind("<Control-k>", self._focus_command)
        self.root.bind("<Control-comma>", lambda _e: self._switch_page("settings"))
        if not self._draft_traced:
            self._draft.trace_add("write", lambda *a: self._update_composer_hint())
            self._draft_traced = True

        # docked composer (Home only)
        self._dock = tk.Frame(panel, bg=p.surface_sunken)
        self._build_composer()

        self._switch_page(getattr(self, "_active_page", "home") or "home")

    def _build_sidebar(self) -> None:
        p = self.palette
        side = self._sidebar
        for w in side.winfo_children():
            w.destroy()
        pad = tk.Frame(side, bg=p.surface)
        pad.pack(fill="both", expand=True, padx=10, pady=12)

        # brand row
        brand = tk.Frame(pad, bg=p.surface)
        brand.pack(fill="x", padx=6, pady=(2, 12))
        self._load_brand_mark(brand, 26).pack(side="left", padx=(0, 8))
        tk.Label(brand, text="OpenSkiee", bg=p.surface, fg=p.ink, font=(FONT, 13, "bold")).pack(side="left")
        tk.Label(brand, text=f"v{__version__}", bg=p.surface, fg=p.ink3, font=FONT_CAPTION).pack(side="right")

        # New command
        new_btn = _PillButton(
            pad,
            "New command",
            self._new_command,
            pal=p,
            icon="edit",
            font=FONT_LABEL,
            height=36,
            padx=12,
            radius=10,
            bg=blend_hex(p.surface, p.ink, 0.055),
            border=p.hairline,
            fg=p.ink,
            stretch=True,
            align="w",
        )
        new_btn.pack(fill="x", pady=(0, 10))

        # navigation
        tk.Label(
            pad,
            text="WORKSPACE",
            bg=p.surface,
            fg=p.ink3,
            font=("Segoe UI Semibold", 8),
            anchor="w",
        ).pack(fill="x", padx=8, pady=(2, 6))
        nav_defs = (
            ("home", "Home", "home"),
            ("history", "History", "clock"),
            ("commands", "Commands", "bolt"),
            ("insights", "Insights", "chart"),
            ("settings", "Settings", "gear"),
        )
        self._nav_btns = {}
        for key, label, icon in nav_defs:
            row = _NavItem(pad, key, label, icon, lambda k=key: self._switch_page(k), p)
            self._nav_btns[key] = row

        # bottom status block
        bottom = tk.Frame(pad, bg=p.surface)
        bottom.pack(side="bottom", fill="x")
        tk.Frame(bottom, bg=p.hairline, height=1).pack(fill="x", pady=(0, 10))
        srow = tk.Frame(bottom, bg=p.surface)
        srow.pack(fill="x", padx=4, pady=(0, 2))
        self._side_dot = tk.Canvas(srow, width=10, height=10, bg=p.surface, highlightthickness=0, bd=0)
        self._side_dot.pack(side="left", padx=(0, 7))
        self._side_status_lbl = tk.Label(
            srow,
            text="Starting…",
            bg=p.surface,
            fg=p.ink,
            font=FONT_CALLOUT,
            anchor="w",
        )
        self._side_status_lbl.pack(side="left")
        self._side_mode_lbl = tk.Label(
            bottom,
            text="",
            bg=p.surface,
            fg=p.ink3,
            font=FONT_CAPTION,
            anchor="w",
        )
        self._side_mode_lbl.pack(fill="x", padx=4, pady=(1, 6))
        quit_btn = _PillButton(
            bottom,
            "Quit OpenSkiee",
            self.quit,
            pal=p,
            bg=p.surface,
            border=p.surface,
            fg=p.ink3,
            font=FONT_CAPTION,
            height=30,
            hover=blend_hex(p.surface, p.ink, 0.06),
            stretch=True,
            align="w",
            padx=10,
            radius=8,
        )
        quit_btn.pack(fill="x")
        self._refresh_sidebar_status()

    def _status_color(self, text: str | None = None) -> str:
        p = self.palette
        low = (self._status_text if text is None else text or "").lower()
        if "connected" in low or "ready" in low:
            return p.landed
        if any(k in low for k in ("start", "connect", "reconnect", "wait", "listen")):
            return p.hold
        return p.cutaway

    def _refresh_sidebar_status(self) -> None:
        lbl = getattr(self, "_side_status_lbl", None)
        if lbl is not None and lbl.winfo_exists():
            text = str(getattr(self, "_status_text", "") or "Starting…")
            lbl.configure(text=text[:26])
        dot = getattr(self, "_side_dot", None)
        if dot is not None and dot.winfo_exists():
            col = self._status_color()
            dot.delete("all")
            dot.create_oval(1, 1, 9, 9, fill=col, outline="")
        mode = getattr(self, "_side_mode_lbl", None)
        if mode is not None and mode.winfo_exists():
            mode.configure(text=f"{self._mode_label()}  ·  {self._stt_short()}")

    def _mode_label(self) -> str:
        cfg = getattr(self, "cfg", None)
        mode = str(getattr(cfg, "mode", "dry-run") or "dry-run")
        for key, title, _desc in MODE_META:
            if key == mode:
                return title
        return mode.replace("-", " ").title()

    def _stt_short(self) -> str:
        cfg = getattr(self, "cfg", None)
        state = getattr(self, "app_state", None)
        val = str(getattr(cfg, "stt", "") or getattr(state, "stt", "") or "Auto")
        if len(val) > 20:
            val = val[:19] + "…"
        return val

    def _model_short(self) -> str:
        cfg = getattr(self, "cfg", None)
        val = str(getattr(self, "_provider_label", "") or getattr(cfg, "provider", "") or "Demo")
        if val.startswith("openrouter:"):
            val = val[len("openrouter:") :]
        if "/" in val and len(val) > 22:
            val = val.rsplit("/", 1)[-1]
        if len(val) > 22:
            val = val[:21] + "…"
        return val

    # ------------------------------------------------------------- composer
    def _build_composer(self) -> None:
        p = self.palette
        dock = self._dock
        for w in dock.winfo_children():
            w.destroy()
        bg = p.glass_card
        card = GlassCard(dock, p, padx=16, pady=10, radius=16)
        card.pack(fill="x", padx=22, pady=(0, 14))
        comp = card.inner
        self._composer_bg = bg

        top = tk.Frame(comp, bg=bg)
        top.pack(fill="x", pady=(0, 4))
        ghost_hover = blend_hex(bg, p.ink, 0.06)
        for label, cmd in (
            (f"{self._mode_label()}  ⌄", self._mode),
            (f"Voice · {self._stt_short()}  ⌄", lambda: self._open_settings("Voice")),
            (f"Model · {self._model_short()}  ⌄", lambda: self._open_settings("Models")),
        ):
            _PillButton(
                top,
                label,
                cmd,
                pal=p,
                bg=bg,
                hover=ghost_hover,
                border=bg,
                fg=p.glass_muted,
                font=FONT_CAPTION,
                height=24,
                padx=8,
                radius=7,
            ).pack(side="left", padx=(0, 2))

        mid = tk.Frame(comp, bg=bg)
        mid.pack(fill="x")
        self._entry = tk.Entry(
            mid,
            textvariable=self._draft,
            font=(FONT, 11),
            bg=bg,
            fg=p.ink,
            insertbackground=p.ink,
            relief="flat",
            bd=0,
            highlightthickness=0,
            selectbackground=blend_hex(bg, p.canopy, 0.5),
            selectforeground="#FFFFFF",
        )
        self._entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(2, 8))
        self._entry.bind("<Return>", self._on_composer_return)
        self._entry.bind("<FocusIn>", lambda _e: self._update_composer_hint())
        self._entry.bind("<FocusOut>", lambda _e: self._update_composer_hint())
        self._entry.bind("<KeyRelease>", lambda _e: self._update_composer_hint())

        self._send_hover = False
        self._mic_hover = False
        self._send_btn = tk.Canvas(mid, width=34, height=34, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._send_btn.pack(side="right")
        self._send_btn.bind("<ButtonRelease-1>", lambda _e: self._run_from_composer())
        self._send_btn.bind("<Enter>", lambda _e: self._set_send_hover(True))
        self._send_btn.bind("<Leave>", lambda _e: self._set_send_hover(False))
        self._mic_btn = tk.Canvas(mid, width=34, height=34, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._mic_btn.pack(side="right", padx=(0, 6))
        self._mic_btn.bind("<ButtonRelease-1>", lambda _e: self._trigger_listen_from_ui())
        self._mic_btn.bind("<Enter>", lambda _e: self._set_mic_hover(True))
        self._mic_btn.bind("<Leave>", lambda _e: self._set_mic_hover(False))

        self._composer_hint = tk.Label(
            self._entry,
            text="Ask OpenSkiee anything…",
            bg=bg,
            fg=p.glass_muted,
            font=(FONT, 11),
        )
        self._draw_mic_btn()
        self._draw_send_btn()
        self._update_composer_hint()

        foot = tk.Frame(comp, bg=bg)
        foot.pack(fill="x", pady=(8, 0))
        tk.Label(
            foot,
            text="Enter ↵ to run   ·   Ctrl+K to focus",
            bg=bg,
            fg=p.glass_muted,
            font=FONT_CAPTION,
        ).pack(side="left")
        tk.Label(foot, text="Esc ×2 to stop", bg=bg, fg=p.glass_muted, font=FONT_CAPTION).pack(side="right")

    def _set_send_hover(self, on: bool) -> None:
        self._send_hover = on
        self._draw_send_btn()

    def _set_mic_hover(self, on: bool) -> None:
        self._mic_hover = on
        self._draw_mic_btn()

    def _draw_send_btn(self) -> None:
        cv = getattr(self, "_send_btn", None)
        if cv is None or not cv.winfo_exists():
            return
        p = self.palette
        cv.delete("all")
        fill = p.canopy_hi if getattr(self, "_send_hover", False) else p.canopy
        cv.create_oval(1, 1, 33, 33, fill=fill, outline=fill)
        _draw_icon(cv, "arrow-up", 17, 17, "#FFFFFF", 1.0)

    def _draw_mic_btn(self) -> None:
        cv = getattr(self, "_mic_btn", None)
        if cv is None or not cv.winfo_exists():
            return
        p = self.palette
        bg = getattr(self, "_composer_bg", p.glass_card)
        cv.delete("all")
        if bool(getattr(self, "_ptt_active", False)):
            cv.create_oval(1, 1, 33, 33, fill=p.canopy, outline=p.canopy)
            _draw_icon(cv, "stop", 17, 17, "#FFFFFF", 1.0)
            return
        hover = bool(getattr(self, "_mic_hover", False))
        fill = blend_hex(bg, p.ink, 0.11 if hover else 0.055)
        cv.create_oval(1, 1, 33, 33, fill=fill, outline=p.hairline_strong)
        _draw_icon(cv, "mic", 17, 17, p.ink if hover else p.ink2, 0.95)

    def _update_composer_hint(self) -> None:
        hint = getattr(self, "_composer_hint", None)
        ent = getattr(self, "_entry", None)
        if hint is None or ent is None:
            return
        try:
            if not hint.winfo_exists() or not ent.winfo_exists():
                return
            draft = self._draft.get() if hasattr(self, "_draft") else ""
            if draft or ent.focus_get() == ent:
                hint.place_forget()
            else:
                hint.place(x=0, rely=0.5, anchor="w")
        except Exception:
            pass

    def _sync_composer(self) -> None:
        self._draw_mic_btn()
        self._draw_send_btn()
        self._update_composer_hint()

    def _on_composer_return(self, _evt: Any) -> str:
        self._run_from_composer()
        return "break"

    def _run_from_composer(self) -> None:
        try:
            text = self._draft.get().strip()
        except Exception:
            return
        if not text:
            entry = getattr(self, "_entry", None)
            if entry is not None:
                try:
                    entry.focus_set()
                except Exception:
                    pass
            return
        self._run_text_command(text)
        client = getattr(self, "client", None)
        if client is not None and getattr(client, "connected", False):
            self._draft.set("")
        self._update_composer_hint()

    # ------------------------------------------------------------ navigation
    def _page_subtitle(self, page: str) -> str:
        if page == "home":
            n = len(getattr(self, "_sessions", []))
            if n == 0:
                return "No runs yet"
            return f"{n} run{'s' if n != 1 else ''} in this session"
        if page == "history":
            n = len(getattr(self, "_sessions", []))
            return f"{n} saved run{'s' if n != 1 else ''}"
        if page == "commands":
            return "Local grammar · no model call"
        if page == "insights":
            return "This session"
        if page == "settings":
            return "Workspace preferences"
        return ""

    def _refresh_header_chips(self) -> None:
        box = getattr(self, "_header_chips", None)
        sub = getattr(self, "_page_sub_lbl", None)
        if sub is not None:
            try:
                if sub.winfo_exists():
                    page = str(getattr(self, "_active_page", "home") or "home")
                    sub.configure(text=self._page_subtitle(page))
            except Exception:
                pass
        if box is None or not box.winfo_exists():
            return
        for w in box.winfo_children():
            w.destroy()
        p = self.palette
        status = str(getattr(self, "_status_text", "") or "Starting…")
        chip_bg = blend_hex(p.surface_sunken, p.ink, 0.06)
        _PillButton(
            box,
            f"{self._mode_label()}  ⌄",
            self._mode,
            pal=p,
            dot=p.canopy,
            bg=chip_bg,
            hover=blend_hex(p.surface_sunken, p.ink, 0.11),
            border=p.hairline,
            fg=p.ink2,
            font=FONT_CAPTION,
            height=26,
            padx=10,
        ).pack(side="left", padx=(0, 6))
        _PillButton(
            box,
            status[:26],
            None,
            pal=p,
            dot=self._status_color(status),
            bg=chip_bg,
            border=p.hairline,
            fg=p.ink2,
            font=FONT_CAPTION,
            height=26,
            padx=10,
        ).pack(side="left")

    def _switch_page(self, page: str) -> None:
        if page not in ("home", "history", "commands", "insights", "settings"):
            page = "home"
        self._active_page = page
        try:
            self._refresh_sidebar_status()
        except Exception:
            pass
        for key, row in getattr(self, "_nav_btns", {}).items():
            try:
                row.set_selected(key == page)
            except Exception:
                pass
        try:
            self._viewport.yview_moveto(0)
        except Exception:
            pass
        titles = {
            "home": "Home",
            "history": "History",
            "commands": "Instant commands",
            "insights": "Insights",
            "settings": "Settings",
        }
        for attr, val in (
            ("_page_title_lbl", titles.get(page, "Home")),
            ("_page_sub_lbl", self._page_subtitle(page)),
        ):
            lbl = getattr(self, attr, None)
            if lbl is not None:
                try:
                    lbl.configure(text=val)
                except Exception:
                    pass
        self._refresh_header_chips()
        dock = getattr(self, "_dock", None)
        if dock is not None and dock.winfo_exists():
            if page == "home":
                if not dock.winfo_manager():
                    dock.pack(side="bottom", fill="x", before=self._body)
            else:
                dock.pack_forget()
        if page == "home":
            self._render_home()
        elif page == "history":
            self._render_history()
        elif page == "commands":
            self._render_commands()
        elif page == "insights":
            self._render_insights()
        elif page == "settings":
            self._render_settings()

    def _clear_content(self) -> tk.Frame:
        root = self._content
        for w in root.winfo_children():
            w.destroy()
        return root

    def _focus_command(self, _event: Any = None) -> str:
        if getattr(getattr(self, "app_state", None), "onboarded", True):
            if getattr(self, "_active_page", "home") != "home":
                self._switch_page("home")
            entry = getattr(self, "_entry", None)
            if entry is not None and entry.winfo_exists():
                entry.focus_set()
        return "break"

    def _new_command(self) -> None:
        if not getattr(getattr(self, "app_state", None), "onboarded", True):
            self._render_onboarding(0)
            return
        self._draft.set("")
        if getattr(self, "_active_page", "home") != "home":
            self._switch_page("home")
        entry = getattr(self, "_entry", None)
        if entry is not None and entry.winfo_exists():
            entry.focus_set()
        self._update_composer_hint()

    def _open_settings(self, tab: str) -> None:
        self._settings_tab = tab
        self._switch_page("settings")

    def _mode(self) -> None:
        self._open_settings("Safety")

    def _prefill(self, text: str) -> None:
        self._draft.set(text)
        if getattr(self, "_active_page", "home") != "home":
            self._switch_page("home")
        entry = getattr(self, "_entry", None)
        if entry is not None and entry.winfo_exists():
            entry.focus_set()
            entry.icursor("end")
        self._update_composer_hint()

    def _wheel(self, e: Any) -> None:
        try:
            if self._content.winfo_reqheight() > self._viewport.winfo_height():
                self._viewport.yview_scroll(-int(e.delta / 120), "units")
        except Exception:
            pass

    # ---------------------------------------------------------------- home
    def _glass_search(
        self,
        parent: tk.Misc,
        pal: Palette,
        initial: str,
        placeholder: str,
        on_change: Callable[[str], None],
    ) -> GlassCard:
        """Rounded glass search field with a quiet placeholder overlay."""
        card = GlassCard(parent, pal, padx=12, pady=6, radius=13)
        bg = pal.glass_card
        row = tk.Frame(card.inner, bg=bg)
        row.pack(fill="x")
        icon = tk.Canvas(row, width=18, height=18, bg=bg, highlightthickness=0, bd=0)
        _draw_icon(icon, "search", 9, 9, pal.glass_muted, 0.9)
        icon.pack(side="left", padx=(2, 8))
        var = tk.StringVar(master=self.root, value=initial)
        entry = tk.Entry(
            row,
            textvariable=var,
            bg=bg,
            fg=pal.ink,
            insertbackground=pal.ink,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=FONT_BODY,
            selectbackground=blend_hex(bg, pal.canopy, 0.45),
            selectforeground="#FFFFFF",
        )
        entry.pack(side="left", fill="x", expand=True, ipady=5)
        ph = tk.Label(
            entry,
            text=placeholder,
            bg=bg,
            fg=pal.glass_muted,
            font=FONT_BODY,
            cursor="xterm",
            bd=0,
            padx=0,
            pady=0,
            highlightthickness=0,
        )
        ph.bind("<Button-1>", lambda _e: entry.focus_set())

        def sync_placeholder(*_a: Any) -> None:
            try:
                if not ph.winfo_exists() or not entry.winfo_exists():
                    return
                if var.get() or entry.focus_get() == entry:
                    ph.place_forget()
                else:
                    ph.place(in_=entry, x=1, rely=0.5, anchor="w")
            except Exception:
                pass

        trace_id = var.trace_add("write", sync_placeholder)
        entry.bind("<FocusIn>", lambda _e: sync_placeholder())
        entry.bind("<FocusOut>", lambda _e: sync_placeholder())
        entry.bind("<KeyRelease>", lambda _e: on_change(var.get().strip()))
        card.bind(
            "<Destroy>",
            lambda e, tid=trace_id: _remove_trace(var, tid) if e.widget is card else None,
        )
        card._search_var = var  # type: ignore[attr-defined]
        card._search_entry = entry  # type: ignore[attr-defined]
        sync_placeholder()
        return card

    def _status_chip(self, parent: tk.Misc, result: str, card_bg: str) -> _PillButton:
        """Soft tinted status chip (no neon outline) for a run result."""
        p = self.palette
        r = (result or "").lower()
        if r == "done":
            fg, label = p.landed, "Done"
        elif r == "error":
            fg, label = p.cutaway, "Error"
        else:
            fg, label = p.hold, (r.title() or "Stopped")
        bg = blend_hex(card_bg, fg, 0.16 if p.is_dark else 0.11)
        rim = blend_hex(card_bg, fg, 0.24 if p.is_dark else 0.18)
        return _PillButton(
            parent,
            label,
            None,
            pal=p,
            bg=bg,
            border=rim,
            fg=fg,
            font=("Segoe UI Semibold", 8),
            height=22,
            padx=9,
            radius=7,
        )

    def _activity_row(self, parent: tk.Misc, rec: Any, *, last: bool = False) -> tk.Frame:
        p = self.palette
        card_bg = p.glass_card
        hover_bg = blend_hex(card_bg, p.ink, 0.05 if p.is_dark else 0.04)
        row = tk.Frame(parent, bg=card_bg, padx=8, pady=8)
        row.pack(fill="x")
        result = str(getattr(rec, "result", "") or "").lower()
        if result == "done":
            dot_col = p.landed
        elif result == "error":
            dot_col = p.cutaway
        else:
            dot_col = p.hold
        dot = tk.Canvas(row, width=14, height=22, bg=card_bg, highlightthickness=0, bd=0)
        dot.create_oval(3, 6, 11, 14, fill=dot_col, outline="")
        dot.pack(side="left", padx=(2, 8), anchor="n")
        text_col = tk.Frame(row, bg=card_bg)
        text_col.pack(side="left", fill="x", expand=True)
        cmd = str(getattr(rec, "command", "Task") or "Task")
        _txt(
            text_col,
            cmd[:80],
            bg=card_bg,
            fg=p.ink,
            font=("Segoe UI Semibold", 10),
            anchor="w",
        ).pack(fill="x")
        transcript = str(getattr(rec, "transcript", "") or "").strip()
        started = str(getattr(rec, "started_at", "") or "").strip()
        dur = float(getattr(rec, "duration_s", 0.0) or 0.0)
        meta = "  ·  ".join(bit for bit in (started, f"{dur:.1f}s") if bit)
        if transcript and transcript != cmd:
            meta = f"{meta}  ·  {transcript[:56]}" if meta else transcript[:64]
        _txt(
            text_col,
            meta[:104],
            bg=card_bg,
            fg=p.glass_muted,
            font=FONT_CAPTION,
            anchor="w",
        ).pack(fill="x", pady=(1, 0))
        chip = self._status_chip(row, result, card_bg)
        chip.pack(side="right", padx=(10, 2), anchor="n")
        _bind_click_tree(row, lambda c=cmd: self._prefill(c))
        _bind_hover_tree(row, card_bg, hover_bg)
        if not last:
            tk.Frame(parent, bg=p.glass_divider, height=1).pack(fill="x", padx=8)
        return row

    def _activity_card(
        self,
        parent: tk.Misc,
        sessions: list[Any],
        *,
        title: str,
        trailing: str | None = None,
        trailing_cmd: Callable[[], None] | None = None,
        max_rows: int | None = None,
        empty_title: str = "Nothing here yet",
        empty_sub: str = "",
    ) -> GlassCard:
        p = self.palette
        card_bg = p.glass_card
        card = GlassCard(parent, p, padx=10, pady=10, radius=15)
        inner = card.inner
        head = tk.Frame(inner, bg=card_bg)
        head.pack(fill="x", padx=8, pady=(0, 4))
        _txt(
            head,
            title,
            bg=card_bg,
            fg=p.ink,
            font=("Segoe UI Semibold", 11),
            anchor="w",
        ).pack(side="left")
        if trailing:
            link = _txt(
                head,
                trailing,
                bg=card_bg,
                fg=p.glass_muted,
                font=FONT_CAPTION,
                cursor="hand2",
            )
            link.pack(side="right")
            if trailing_cmd is not None:
                link.bind("<Button-1>", lambda _e: trailing_cmd())
            link.bind("<Enter>", lambda _e: link.configure(fg=p.ink))
            link.bind("<Leave>", lambda _e: link.configure(fg=p.glass_muted))
        shown = list(sessions[:max_rows] if max_rows else sessions)
        if not shown:
            body = tk.Frame(inner, bg=card_bg, padx=8, pady=10)
            body.pack(fill="x")
            _txt(
                body,
                empty_title,
                bg=card_bg,
                fg=p.ink2,
                font=("Segoe UI Semibold", 10),
                anchor="w",
            ).pack(fill="x")
            if empty_sub:
                _txt(
                    body,
                    empty_sub,
                    bg=card_bg,
                    fg=p.glass_muted,
                    font=FONT_CAPTION,
                    anchor="w",
                    justify="left",
                    wraplength=320,
                ).pack(fill="x", pady=(2, 0))
        else:
            for i, rec in enumerate(shown):
                self._activity_row(inner, rec, last=(i == len(shown) - 1))
        return card

    def _render_home(self) -> None:
        p = self.palette
        root = self._clear_content()
        self._refresh_sidebar_status()
        self._refresh_header_chips()
        self._sync_composer()

        if self._last_error:
            err_bg = blend_hex(p.surface_hover, p.cutaway, 0.14)
            banner_cv, banner = _card(
                root,
                p,
                bg=err_bg,
                border=p.cutaway,
                radius=12,
                padx=14,
                pady=10,
            )
            banner_cv.pack(fill="x", pady=(0, 12))
            brow = tk.Frame(banner, bg=err_bg)
            brow.pack(fill="x")
            tk.Label(
                brow,
                text=self._last_error,
                bg=err_bg,
                fg=p.cutaway,
                font=FONT_BODY,
                anchor="w",
                justify="left",
                wraplength=640,
                bd=0,
                padx=0,
                pady=0,
            ).pack(side="left", fill="x", expand=True)
            _PillButton(
                brow,
                "Dismiss",
                self._dismiss_error,
                pal=p,
                bg=p.surface_sunken,
                border=p.hairline,
                fg=p.ink2,
                font=FONT_CAPTION,
                height=26,
                padx=10,
                radius=8,
            ).pack(side="right")

        # ===== HERO =====
        hero = tk.Frame(root, bg=p.surface_sunken)
        hero.pack(fill="x", pady=(6, 18))
        state = str(getattr(self, "_active_state", "idle") or "idle")
        if bool(getattr(self, "_ptt_active", False)):
            headline = "Listening…"
        elif state in ("running", "working", "thinking") and getattr(self, "_active_task", ""):
            headline = str(self._active_task)[:72]
        elif self._last_error:
            headline = "Needs attention"
        else:
            headline = "Ready when you are"
        mark = self._load_brand_mark(hero, 42)
        mark.pack(side="left", anchor="n", padx=(0, 14), pady=(3, 0))
        self._hero_mark_cv = mark
        htext = tk.Frame(hero, bg=p.surface_sunken)
        htext.pack(side="left", fill="x", expand=True, anchor="n")
        _txt(
            htext,
            headline,
            bg=p.surface_sunken,
            fg=p.ink,
            font=("Segoe UI Semibold", 20),
            anchor="w",
        ).pack(fill="x")
        sub = tk.Frame(htext, bg=p.surface_sunken)
        sub.pack(fill="x", pady=(6, 0))
        _txt(sub, "Hold", bg=p.surface_sunken, fg=p.ink2, font=FONT_BODY).pack(
            side="left",
            padx=(0, 6),
            pady=(2, 0),
        )
        hotkey = str(getattr(getattr(self, "app_state", None), "hotkey", "Ctrl+Alt+Space"))
        for part in hotkey.split("+"):
            _keycap(sub, part.strip(), p).pack(side="left", padx=(0, 4))
        _txt(
            sub,
            "and speak, or type a command below",
            bg=p.surface_sunken,
            fg=p.glass_muted,
            font=FONT_BODY,
        ).pack(side="left", padx=(5, 0), pady=(2, 0))

        # ===== HOME COLUMNS =====
        sessions = list(getattr(self, "_sessions", []))
        cols = tk.Frame(root, bg=p.surface_sunken)
        cols.pack(fill="x")
        cols.grid_columnconfigure(0, minsize=246)
        cols.grid_columnconfigure(1, weight=1)
        cols.grid_rowconfigure(0, weight=1)

        quick = GlassCard(cols, p, padx=10, pady=10, radius=15)
        quick.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        qin = quick.inner
        qb = p.glass_card
        qhead = tk.Frame(qin, bg=qb)
        qhead.pack(fill="x", padx=8, pady=(0, 4))
        _txt(
            qhead,
            "Quick commands",
            bg=qb,
            fg=p.ink,
            font=("Segoe UI Semibold", 11),
        ).pack(side="left")
        qlink = _txt(qhead, "All →", bg=qb, fg=p.glass_muted, font=FONT_CAPTION, cursor="hand2")
        qlink.pack(side="right")
        qlink.bind("<Button-1>", lambda _e: self._switch_page("commands"))
        qlink.bind("<Enter>", lambda _e: qlink.configure(fg=p.ink))
        qlink.bind("<Leave>", lambda _e: qlink.configure(fg=p.glass_muted))
        q_hover = blend_hex(qb, p.ink, 0.05 if p.is_dark else 0.04)
        for phrase in QUICK_COMMANDS:
            _PillButton(
                qin,
                phrase,
                lambda s=phrase: self._prefill(s),
                pal=p,
                bg=qb,
                hover=q_hover,
                border=qb,
                fg=p.ink,
                font=FONT_BODY,
                height=32,
                padx=8,
                radius=8,
                stretch=True,
                align="w",
            ).pack(fill="x", pady=1)

        recent = self._activity_card(
            cols,
            sessions,
            title="Recent activity",
            trailing="View all →",
            trailing_cmd=lambda: self._switch_page("history"),
            max_rows=4,
            empty_title="Nothing here yet",
            empty_sub="Hold your hotkey or type a command below to get started.",
        )
        recent.grid(row=0, column=1, sticky="nsew")

    # ------------------------------------------------------------- history
    def _render_history(self) -> None:
        p = self.palette
        root = self._clear_content()
        self._refresh_sidebar_status()
        self._refresh_header_chips()
        card_bg = p.glass_card

        results_card = GlassCard(root, p, padx=10, pady=8, radius=15)
        filters = ("All", "Done", "Error", "Stopped")
        fvar = tk.StringVar(master=self.root, value=getattr(self, "_history_filter", "All") or "All")

        def refresh() -> None:
            for w in results_card.inner.winfo_children():
                w.destroy()
            q = str(getattr(self, "_search_q", "") or "").strip().lower()
            flt = str(getattr(self, "_history_filter", "All") or "All")
            rows = []
            for rec in list(getattr(self, "_sessions", [])):
                result = str(getattr(rec, "result", "") or "").lower()
                if flt == "Done" and result != "done":
                    continue
                if flt == "Error" and result != "error":
                    continue
                if flt == "Stopped" and result in ("done", "error"):
                    continue
                hay = f"{getattr(rec, 'command', '')} {getattr(rec, 'transcript', '')}".lower()
                if q and q not in hay:
                    continue
                rows.append(rec)
            if not rows:
                body = tk.Frame(results_card.inner, bg=card_bg, padx=8, pady=14)
                body.pack(fill="x")
                if q or flt != "All":
                    msg = "No runs match your search."
                else:
                    msg = "No history yet — your commands will appear here."
                _txt(body, msg, bg=card_bg, fg=p.glass_muted, font=FONT_CALLOUT).pack(fill="x")
                return
            shown = rows[:40]
            for i, rec in enumerate(shown):
                self._activity_row(results_card.inner, rec, last=(i == len(shown) - 1))

        def on_search(text: str) -> None:
            self._search_q = text
            refresh()

        search_card = self._glass_search(
            root,
            p,
            getattr(self, "_search_q", ""),
            "Search history…",
            on_search,
        )
        search_card.pack(fill="x", pady=(2, 10))

        holder = tk.Frame(root, bg=p.surface_sunken)
        holder.pack(fill="x", pady=(0, 10))
        _choice_bar(holder, fvar, filters, p, font=FONT_CALLOUT, height=28, padx=12).pack(side="left")
        results_card.pack(fill="x")

        def on_filter(*_a: Any) -> None:
            self._history_filter = fvar.get()
            refresh()

        fvar.trace_add("write", on_filter)
        refresh()

    # ------------------------------------------------------------ commands
    def _render_commands(self) -> None:
        p = self.palette
        root = self._clear_content()
        self._refresh_header_chips()
        card_bg = p.glass_card

        results = tk.Frame(root, bg=p.surface_sunken)
        groups = ["All"] + [name for name, _rows in INSTANT_COMMAND_GROUPS]
        gvar = tk.StringVar(master=self.root, value=getattr(self, "_commands_group", "All") or "All")
        if gvar.get() not in groups:
            gvar.set("All")

        def refresh() -> None:
            for w in results.winfo_children():
                w.destroy()
            q = str(getattr(self, "_commands_q", "") or "").strip().lower()
            group = str(getattr(self, "_commands_group", "All") or "All")
            shown = 0
            hover_bg = blend_hex(card_bg, p.ink, 0.045 if p.is_dark else 0.035)
            for name, rows in INSTANT_COMMAND_GROUPS:
                if group != "All" and name != group:
                    continue
                matched = [
                    (label, phrases) for label, phrases in rows if not q or q in label.lower() or q in phrases.lower()
                ]
                if not matched:
                    continue
                card = GlassCard(results, p, padx=10, pady=10, radius=15)
                card.pack(fill="x", pady=(0, 10))
                inner = card.inner
                _txt(
                    inner,
                    name,
                    bg=card_bg,
                    fg=p.ink,
                    font=("Segoe UI Semibold", 11),
                ).pack(fill="x", padx=8, pady=(0, 4))
                for i, (label, phrases) in enumerate(matched):
                    shown += 1
                    row = tk.Frame(inner, bg=card_bg, padx=8, pady=7)
                    row.pack(fill="x")
                    left = tk.Frame(row, bg=card_bg)
                    left.pack(side="left", fill="x", expand=True)
                    _txt(
                        left,
                        label,
                        bg=card_bg,
                        fg=p.ink,
                        font=("Segoe UI Semibold", 10),
                        anchor="w",
                    ).pack(fill="x")
                    _txt(
                        left,
                        phrases,
                        bg=card_bg,
                        fg=p.glass_muted,
                        font=FONT_CAPTION,
                        anchor="w",
                        justify="left",
                    ).pack(fill="x", pady=(1, 0))
                    first = phrases.split(" · ")[0].strip()
                    _PillButton(
                        row,
                        "Use",
                        lambda s=first: self._prefill(s),
                        pal=p,
                        bg=card_bg,
                        hover=hover_bg,
                        border=card_bg,
                        fg=p.glass_muted,
                        font=FONT_CAPTION,
                        height=26,
                        padx=10,
                        radius=8,
                    ).pack(side="right", padx=(10, 0), anchor="n", pady=(1, 0))
                    _bind_click_tree(left, lambda s=first: self._prefill(s))
                    _bind_hover_tree(row, card_bg, hover_bg)
                    if i < len(matched) - 1:
                        tk.Frame(inner, bg=p.glass_divider, height=1).pack(fill="x", padx=8)
            if shown == 0:
                card = GlassCard(results, p, padx=14, pady=14, radius=15)
                card.pack(fill="x")
                _txt(
                    card.inner,
                    "No commands match your search.",
                    bg=card_bg,
                    fg=p.glass_muted,
                    font=FONT_CALLOUT,
                ).pack(fill="x")

        def on_search(text: str) -> None:
            self._commands_q = text
            refresh()

        search_card = self._glass_search(
            root,
            p,
            getattr(self, "_commands_q", ""),
            "Search commands, phrases or Hindi…",
            on_search,
        )
        search_card.pack(fill="x", pady=(2, 10))

        holder = tk.Frame(root, bg=p.surface_sunken)
        holder.pack(fill="x", pady=(0, 10))
        _choice_bar(holder, gvar, groups, p, font=FONT_CALLOUT, height=28, padx=12).pack(side="left")
        results.pack(fill="x")

        def on_group(*_a: Any) -> None:
            self._commands_group = gvar.get()
            refresh()

        gvar.trace_add("write", on_group)
        refresh()

    # ------------------------------------------------------------ insights
    def _render_insights(self) -> None:
        p = self.palette
        root = self._clear_content()
        self._refresh_header_chips()
        sessions = list(getattr(self, "_sessions", []))
        count = len(sessions)
        done = sum(1 for s in sessions if str(getattr(s, "result", "")) == "done")
        errors = sum(1 for s in sessions if str(getattr(s, "result", "")) == "error")
        avg = sum(float(getattr(s, "duration_s", 0.0) or 0.0) for s in sessions) / max(1, count)
        rate = int(round(100 * done / max(1, count))) if count else 0
        card_bg = p.glass_card

        # ===== STAT STRIP (one glass card, quiet metrics) =====
        strip = GlassCard(root, p, padx=6, pady=6, radius=15)
        strip.pack(fill="x", pady=(2, 12))
        sgrid = tk.Frame(strip.inner, bg=card_bg)
        sgrid.pack(fill="x")
        stats = (
            ("Runs", str(count), "in this session" if count else "No runs yet", p.ink),
            ("Completed", f"{rate}%", f"{done} of {count} runs" if count else "—", p.ink),
            ("Avg. duration", f"{avg:.1f}s" if count else "—", "per command" if count else "—", p.ink),
            ("Errors", str(errors), f"{errors} failed" if count else "None", p.cutaway if errors else p.ink),
        )
        for i, (label, value, caption, value_col) in enumerate(stats):
            if i > 0:
                sep = tk.Frame(sgrid, bg=p.glass_divider, width=1)
                sep.grid(row=0, column=i * 2 - 1, sticky="ns", pady=8)
            cell = tk.Frame(sgrid, bg=card_bg, padx=14, pady=8)
            cell.grid(row=0, column=i * 2, sticky="nsew")
            sgrid.grid_columnconfigure(i * 2, weight=1, uniform="stat")
            _txt(cell, label, bg=card_bg, fg=p.glass_muted, font=FONT_CALLOUT).pack(fill="x")
            _txt(
                cell,
                value,
                bg=card_bg,
                fg=value_col,
                font=("Segoe UI Semibold", 22),
            ).pack(fill="x", pady=(2, 0))
            _txt(cell, caption, bg=card_bg, fg=p.glass_muted, font=FONT_CAPTION).pack(
                fill="x",
                pady=(1, 0),
            )

        # ===== ACTIVITY + SESSION =====
        mid = tk.Frame(root, bg=p.surface_sunken)
        mid.pack(fill="x", pady=(0, 12))
        mid.grid_columnconfigure(0, weight=2, uniform="ins")
        mid.grid_columnconfigure(1, weight=1, uniform="ins")
        mid.grid_rowconfigure(0, weight=1)

        act = GlassCard(mid, p, padx=16, pady=12, radius=15, stretch=True, height=236)
        act.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        ainner = act.inner
        ahead = tk.Frame(ainner, bg=card_bg)
        ahead.pack(fill="x")
        _txt(
            ahead,
            "Activity",
            bg=card_bg,
            fg=p.ink,
            font=("Segoe UI Semibold", 11),
        ).pack(side="left")
        _txt(
            ahead,
            "Run duration · newest last",
            bg=card_bg,
            fg=p.glass_muted,
            font=FONT_CAPTION,
        ).pack(side="right")
        bars = tk.Canvas(ainner, height=160, bg=card_bg, highlightthickness=0, bd=0)
        bars.pack(fill="both", expand=True, pady=(6, 0))
        data = sessions[:12]

        def paint_bars(_e: Any = None) -> None:
            bars.delete("all")
            w = max(260, bars.winfo_width())
            h = max(120, bars.winfo_height())
            base = h - 20
            bars.create_line(0, base, w, base, fill=p.hairline)
            if not data:
                bars.create_text(
                    4,
                    h / 2 - 4,
                    text="No runs yet — your activity will appear here.",
                    fill=p.glass_muted,
                    font=(FONT, 9),
                    anchor="w",
                )
                return
            durs = [max(0.0, float(getattr(s, "duration_s", 0.0) or 0.0)) for s in data]
            top = max(0.8, max(durs))
            n = len(data)
            slot = w / max(1, n)
            bw = max(8.0, min(26.0, slot * 0.42))
            for i, (rec, dur) in enumerate(zip(data, durs)):
                res = str(getattr(rec, "result", "") or "").lower()
                col = p.landed if res == "done" else (p.cutaway if res == "error" else p.ink3)
                col = blend_hex(card_bg, col, 0.88)
                v = max(0.18, min(1.0, dur / top))
                bh = max(8.0, (base - 24) * v)
                x = slot * i + (slot - bw) / 2
                bars.create_polygon(
                    rounded_rect_points(x, base - bh, x + bw, base, min(5.0, bw / 2)),
                    fill=col,
                    outline="",
                    smooth=True,
                )
                if slot >= 44:
                    bars.create_text(
                        x + bw / 2,
                        base - bh - 9,
                        text=f"{dur:.1f}s",
                        fill=p.glass_muted,
                        font=(FONT, 8),
                    )
                stamp = str(getattr(rec, "started_at", "") or "").strip()
                if " " in stamp:
                    stamp = stamp.split(" ")[-1]
                if slot >= 44 and stamp:
                    bars.create_text(
                        x + bw / 2,
                        base + 12,
                        text=stamp[:5],
                        fill=p.glass_muted,
                        font=(FONT, 8),
                    )

        bars.bind("<Configure>", paint_bars)

        sess = GlassCard(mid, p, padx=16, pady=12, radius=15, stretch=True, height=236)
        sess.grid(row=0, column=1, sticky="nsew")
        sinner = sess.inner
        _txt(
            sinner,
            "Session",
            bg=card_bg,
            fg=p.ink,
            font=("Segoe UI Semibold", 11),
        ).pack(fill="x", pady=(0, 4))

        def kv(label: str, value: str) -> None:
            row = tk.Frame(sinner, bg=card_bg)
            row.pack(fill="x", pady=3)
            _txt(row, label, bg=card_bg, fg=p.glass_muted, font=FONT_CAPTION).pack(side="left")
            _txt(row, value, bg=card_bg, fg=p.ink, font=FONT_CALLOUT, anchor="e").pack(side="right")

        kv("Mode", self._mode_label())
        kv("Voice", self._stt_short())
        kv("Model", self._model_short())
        kv("Avg. duration", f"{avg:.1f} s" if count else "—")
        kv("Completed", f"{done} of {count}" if count else "—")
        kv("Errors", str(errors))

        # ===== COMMANDS BY TYPE =====
        group_counts: dict[str, int] = {}
        for s in sessions:
            cmd = str(getattr(s, "command", "") or "").strip().lower()
            if not cmd:
                continue
            hit = "Other"
            for gname, rows in INSTANT_COMMAND_GROUPS:
                matched = False
                for _label, phrases in rows:
                    for phrase in phrases.split(" · "):
                        ph = phrase.strip().lower()
                        if ph and (ph in cmd or cmd in ph):
                            matched = True
                            break
                    if matched:
                        break
                if matched:
                    hit = gname
                    break
            group_counts[hit] = group_counts.get(hit, 0) + 1
        if group_counts:
            types = sorted(group_counts.items(), key=lambda kv_item: (-kv_item[1], kv_item[0]))[:6]
            card = GlassCard(root, p, padx=16, pady=12, radius=15)
            card.pack(fill="x")
            inner = card.inner
            head = tk.Frame(inner, bg=card_bg)
            head.pack(fill="x", pady=(0, 4))
            _txt(
                head,
                "Commands by type",
                bg=card_bg,
                fg=p.ink,
                font=("Segoe UI Semibold", 11),
            ).pack(side="left")
            _txt(
                head,
                "Matched to command groups",
                bg=card_bg,
                fg=p.glass_muted,
                font=FONT_CAPTION,
            ).pack(side="right")
            peak = max(1, max(v for _, v in types))
            for ctype, cval in types:
                row = tk.Frame(inner, bg=card_bg)
                row.pack(fill="x", pady=3)
                _txt(
                    row,
                    ctype,
                    bg=card_bg,
                    fg=p.ink2,
                    font=FONT_CALLOUT,
                    width=15,
                    anchor="w",
                ).pack(side="left")
                bar = tk.Canvas(row, height=14, bg=card_bg, highlightthickness=0, bd=0)
                bar.pack(side="left", fill="x", expand=True, padx=(4, 10))
                _txt(
                    row,
                    str(cval),
                    bg=card_bg,
                    fg=p.ink,
                    font=FONT_CALLOUT,
                    width=3,
                    anchor="e",
                ).pack(side="right")

                def paint_type(_e: Any = None, cv: tk.Canvas = bar, frac: float = cval / peak) -> None:
                    cv.delete("all")
                    w = max(40, cv.winfo_width())
                    cv.create_polygon(
                        rounded_rect_points(0, 3, w, 11, 4),
                        fill=p.field_fill,
                        outline="",
                        smooth=True,
                    )
                    fw = max(8.0, (w - 2) * frac)
                    cv.create_polygon(
                        rounded_rect_points(1, 3, 1 + fw, 11, 4),
                        fill=blend_hex(card_bg, p.canopy, 0.58 if p.is_dark else 0.62),
                        outline="",
                        smooth=True,
                    )

                bar.bind("<Configure>", paint_type)
