"""Animated OpenSkiee cloud mascot helpers (layered PNG + Canvas motion)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

_PNG_PATH = Path(__file__).resolve().parent / "assets" / "opskiee.png"


def cloud_png_path() -> Path | None:
    return _PNG_PATH if _PNG_PATH.is_file() else None


def ease_in_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, float(t)))
    return 4.0 * t * t * t if t < 0.5 else 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


@dataclass(frozen=True)
class CloudPose:
    dx: float = 0.0
    dy: float = 0.0
    scale_x: float = 1.0
    scale_y: float = 1.0
    blink_amt: float = 0.0  # 0.0 = open, 0.55 = half-closed, 1.0 = closed
    glow_radius: float = 0.0
    ripple_phase: float = 0.0
    sparkle: bool = False
    sleeping: bool = False


def cloud_motion_offsets(
    state: str,
    t_s: float,
    *,
    level: float = 0.0,
    hovered: bool = False,
    reduce_motion: bool = False,
) -> CloudPose:
    """Compute smooth per-frame pose for the OpenSkiee cloud mascot."""
    if reduce_motion:
        return CloudPose(sleeping=(state == "sleeping"), blink_amt=1.0 if state == "sleeping" else 0.0)

    if state == "sleeping":
        return CloudPose(dy=math.sin(t_s * 1.4) * 1.2, blink_amt=1.0, sleeping=True)

    # Periodic natural blink every ~3.8s (duration ~0.16s)
    cyc = t_s % 3.8
    blink = 1.0 if 3.60 <= cyc <= 3.74 else 0.0

    if state == "listening":
        lv = max(0.15, min(1.0, float(level)))
        return CloudPose(
            dx=1.5,
            dy=math.sin(t_s * 3.1) * 1.8,
            scale_x=1.06 + lv * 0.05,
            scale_y=1.06 + lv * 0.05,
            blink_amt=0.0,
            glow_radius=6.0 + 10.0 * lv,
            ripple_phase=(t_s * 1.8) % 1.0,
        )
    if state in ("working", "thinking"):
        return CloudPose(
            dx=math.sin(t_s * 2.4) * 3.5,
            dy=math.cos(t_s * 3.1) * 1.6,
            blink_amt=blink,
            sparkle=True,
        )
    if state == "paused":
        breath = 1.0 + 0.025 * math.sin(t_s * 2.0)
        return CloudPose(scale_x=breath, scale_y=breath, blink_amt=0.55)
    if state == "done":
        bounce = -abs(math.sin(t_s * 7.5)) * 5.0
        return CloudPose(dy=bounce, scale_x=1.04, scale_y=0.97 if bounce > -1.0 else 1.04, sparkle=True)
    if state == "error":
        return CloudPose(dx=math.sin(t_s * 26.0) * 3.5, blink_amt=0.35)

    # Idle / hover bounce
    hover_dy = -abs(math.sin(t_s * 6.5)) * 4.5 if hovered else 0.0
    float_dy = math.sin(t_s * math.pi) * 2.4
    return CloudPose(dy=float_dy + hover_dy, blink_amt=blink)


@dataclass
class GlideState:
    """Skydive-style smooth glide path from pill -> target -> back."""

    active: bool = False
    start: tuple[float, float] = (0.0, 0.0)
    target: tuple[float, float] = (0.0, 0.0)
    started_at: float = 0.0
    glide_s: float = 0.28
    hold_s: float = 0.65

    def trigger(self, start: tuple[float, float], target: tuple[float, float], now: float) -> None:
        self.start = start
        self.target = target
        self.started_at = now
        self.active = True

    def position(self, now: float) -> tuple[float, float] | None:
        if not self.active:
            return None
        dt = now - self.started_at
        total = self.glide_s * 2.0 + self.hold_s
        if dt >= total:
            self.active = False
            return None
        if dt < self.glide_s:
            k = ease_in_out_cubic(dt / self.glide_s)
            return (
                self.start[0] + (self.target[0] - self.start[0]) * k,
                self.start[1] + (self.target[1] - self.start[1]) * k - math.sin(k * math.pi) * 24.0,
            )
        if dt < self.glide_s + self.hold_s:
            return self.target
        k = ease_in_out_cubic((dt - self.glide_s - self.hold_s) / self.glide_s)
        return (
            self.target[0] + (self.start[0] - self.target[0]) * k,
            self.target[1] + (self.start[1] - self.target[1]) * k - math.sin(k * math.pi) * 18.0,
        )


class CloudSpriteCache:
    """Caches Tk PhotoImage sprites resized from opskiee.png."""

    def __init__(self) -> None:
        self._base = None
        self._cache: dict[tuple[int, int], object] = {}

    def _load_base(self):
        if self._base is None:
            p = cloud_png_path()
            if p is not None:
                from PIL import Image

                self._base = Image.open(p).convert("RGBA")
        return self._base

    def get(self, width: int, height: int):
        w, h = max(8, int(width)), max(8, int(height))
        key = (w, h)
        if key in self._cache:
            return self._cache[key]
        base = self._load_base()
        if base is None:
            return None
        from PIL import Image, ImageTk

        resized = base.resize((w, h), Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(resized)
        if len(self._cache) > 48:
            self._cache.clear()
        self._cache[key] = photo
        return photo
