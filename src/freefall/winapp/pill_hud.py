"""Hex Dot Scope HUD renderer: a pixel port of ``rune_hud.wgsl`` (stock, dark).

The dictation HUD is always a dark surface, so ``dark`` is 1 and the shader's
light branch never runs.  Positions are points from the window's middle, y
down; colours are sRGB floats in [0, 1].  The fragment shader is evaluated per
pixel on a supersampled grid and downsampled, so the dots' soft edges, rim and
shadow keep Hex's exact coverage math.  Needs numpy; the caller falls back to a
Pillow approximation when it is missing.
"""

from __future__ import annotations

import math

TAU = math.tau


def sstep(edge0, edge1, x):
    import numpy as np

    t = (x - edge0) / (edge1 - edge0)
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def rounded_box(point, half_size, radius):
    """Signed distance to a rounded box; ``point`` (..., 2) pt, y down."""
    import numpy as np

    q = np.abs(point) - np.asarray(half_size, dtype=float) + radius
    sq = np.maximum(q, 0.0)
    corner = np.sqrt((sq * sq).sum(axis=-1))
    inner = np.minimum(np.max(q, axis=-1), 0.0)
    return corner + inner - radius


def coverage(distance, softness):
    return sstep(softness, -softness, distance)


class HudUniforms:
    """``DotUniforms`` for the stock dark plate (no island, no glass, no ears)."""

    def __init__(self, pose, palette, tuning, center=(0.0, 0.0), fit=1.0):
        self.backing_scale = 3.0
        self.width = pose.width
        self.height = pose.height
        self.opacity = pose.opacity
        self.scale = pose.scale
        self.softness = pose.softness
        self.pitch = tuning.spacing
        self.columns = float(tuning.columns)
        self.rows = float(tuning.rows)
        self.glow = pose.glow
        self.grid = pose.grid
        self.live = pose.live
        self.cool = pose.cool
        self.dark = 1.0
        self.base = list(palette.base) + [1.0]
        self.core = list(palette.core) + [1.0]
        self.plate = list(palette.plate)
        self.rim = list(palette.rim)
        self.shadow = list(palette.shadow)
        self.plate_layout = [center[0], center[1], fit, 0.0]
        self.island = [0.0, 0.0, 0.0, 0.0]
        self.field = [pose.height / 2.0, 0.0, 0.0, 0.0]
        self.ears = [0.0, 0.0, pose.shift, 0.0]
        self.glass = [0.0, 0.0, 0.0, 0.0]
        self.wing = [0.0, 0.0, 0.0, 0.0]


def _over(rgb, a, color, alpha_in):
    """Straight-alpha over compositing, exactly like the shader's ``composite``."""
    import numpy as np

    alpha = np.clip(np.asarray(alpha_in, dtype=float), 0.0, 1.0)
    color = np.asarray(color, dtype=float)
    if color.shape != rgb.shape:
        color = np.broadcast_to(color, rgb.shape).copy() if color.ndim == 1 else color
    rgb = color * alpha[..., None] + rgb * (1.0 - alpha)[..., None]
    a = alpha + a * (1.0 - alpha)
    return rgb, a


KEY_COLOR = "#010203"
KEY_RGB = (1.0 / 255.0, 2.0 / 255.0, 3.0 / 255.0)

_RENDER_ARGTYPES = None


def render_scope_hud(scope, *, ss: int = 3, opacity: float = 1.0, key_rgb=KEY_RGB):
    """Render the HUD from a native/``DotScope`` straight to a keyed RGB image.

    The native Rust renderer (``freefall_hud_render`` in ``dot_scope.dll``)
    evaluates the shader per pixel in a few milliseconds and composites it onto
    the window's colour key, so Tk's ``-transparentcolor`` gives a pill with no
    dark box around it.  Returns a downsampled Pillow image, or ``None`` when
    the native renderer is unavailable (caller falls back to the numpy port).
    """
    global _RENDER_ARGTYPES
    import ctypes

    lib = getattr(scope, "_lib", None)
    handle = getattr(scope, "_handle", None)
    if lib is None or handle is None or not hasattr(lib, "freefall_hud_render"):
        return None
    try:
        fn = lib.freefall_hud_render
        if _RENDER_ARGTYPES is None:
            _RENDER_ARGTYPES = [
                ctypes.POINTER(ctypes.c_float),  # dots
                ctypes.c_int,
                ctypes.c_int,  # columns, rows
                ctypes.c_float,
                ctypes.c_float,  # width, height
                ctypes.c_float,
                ctypes.c_float,
                ctypes.c_float,  # opacity, scale, softness
                ctypes.c_float,  # pitch
                ctypes.c_float,
                ctypes.c_float,
                ctypes.c_float,
                ctypes.c_float,
                ctypes.c_float,  # glow live cool grid shift
                ctypes.POINTER(ctypes.c_float),  # base_rgb
                ctypes.POINTER(ctypes.c_float),  # core_rgb
                ctypes.POINTER(ctypes.c_float),  # plate
                ctypes.POINTER(ctypes.c_float),  # rim
                ctypes.c_int,  # ss
                ctypes.POINTER(ctypes.c_float),  # key_rgb
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
            ]
            fn.argtypes = _RENDER_ARGTYPES
            fn.restype = ctypes.c_void_p
            lib.freefall_hud_free.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
            lib.freefall_hud_free.restype = None

        from .dot_scope import dot_palette

        pose = scope.pose()
        pal = dot_palette(pose, dark=True)
        if hasattr(scope, "_dots_buf"):
            # Native scope keeps the dot buffer in C memory; ask the sim to fill it.
            lib.freefall_scope_dots(handle, scope._dots_buf)
            dots_buf = scope._dots_buf
        else:
            dots = scope.dots()
            n = len(dots)
            dots_buf = (ctypes.c_float * (n * 2))()
            for i, (power, fresh) in enumerate(dots):
                dots_buf[i * 2] = power
                dots_buf[i * 2 + 1] = fresh
        base_buf = (ctypes.c_float * 3)(*pal.base)
        core_buf = (ctypes.c_float * 3)(*pal.core)
        plate_buf = (ctypes.c_float * 4)(*pal.plate)
        rim_buf = (ctypes.c_float * 4)(*pal.rim)
        key_buf = (ctypes.c_float * 3)(*key_rgb)
        out_w = ctypes.c_int(0)
        out_h = ctypes.c_int(0)
        ptr = fn(
            dots_buf,
            int(scope.columns),
            int(scope.rows),
            float(pose.width),
            float(pose.height),
            float(max(0.0, min(1.0, pose.opacity * opacity))),
            float(pose.scale),
            float(pose.softness),
            float(scope.tuning.spacing),
            float(pose.glow),
            float(pose.live),
            float(pose.cool),
            float(pose.grid),
            float(pose.shift),
            base_buf,
            core_buf,
            plate_buf,
            rim_buf,
            int(ss),
            key_buf,
            ctypes.byref(out_w),
            ctypes.byref(out_h),
        )
        if not ptr or out_w.value <= 0 or out_h.value <= 0:
            return None
        w, h = out_w.value, out_h.value
        raw = ctypes.string_at(ptr, w * h * 3)
        lib.freefall_hud_free(ptr, w * h * 3)
        from PIL import Image

        img = Image.frombuffer("RGB", (w, h), raw, "raw", "RGB", 0, 1)
        dw = max(1, w // ss)
        dh = max(1, h // ss)
        if (dw, dh) != (w, h):
            img = img.resize((dw, dh), Image.LANCZOS)
        return img.copy()
    except Exception:
        return None


def render_hud(u, dots, ss=None):
    """Evaluate ``dot_scope_fragment`` over the plate's neighbourhood.

    ``dots`` is (columns*rows, 2) (power, freshness) row by row.  Returns an
    RGBA uint8 image supersampled ``ss``x; downsample with LANCZOS.
    """
    from PIL import Image
    import numpy as np

    ss = ss or int(round(u.backing_scale))
    scale = max(u.scale, 0.001) * max(u.plate_layout[2], 0.01)
    half_w = u.width / 2.0
    half_h = u.height / 2.0
    radius = min(max(u.field[0], 0.0), u.height * 0.5)
    reach = 34.0 + 20.0 * u.glow
    pad_x = max(half_w + reach + 6.0, half_w + 14.0)
    pad_y = half_h + 16.0
    xs = np.arange(-pad_x, pad_x, 1.0 / ss) + 0.5 / ss
    ys = np.arange(-pad_y, pad_y, 1.0 / ss) + 0.5 / ss
    X, Y = np.meshgrid(xs, ys)
    point = np.stack([X, Y], axis=-1)
    point_local = (point - np.array(u.plate_layout[:2])) / scale
    pixel = 1.0 / (u.backing_scale * scale)
    softness = max(u.softness, 0.0)
    aa = pixel * 0.75 + softness * 0.72
    edge_aa = aa
    half_size = np.array([half_w, half_h])
    distance = rounded_box(point_local, half_size, radius)
    shape = coverage(distance, edge_aa)
    dark = u.dark > 0.5

    rgb = np.zeros(point.shape[:-1] + (3,))
    a = np.zeros(point.shape[:-1])

    shadow_rgb = np.array(u.shadow[:3])
    shadow_distance = rounded_box(point_local - np.array([0.0, 3.0]), half_size, radius)
    rgb, a = _over(
        rgb,
        a,
        shadow_rgb,
        u.shadow[3] * (0.5 - 0.5 * np.tanh(np.clip(shadow_distance / 6.5, -8.0, 8.0))),
    )
    plate_rgb = np.array(u.plate[:3])
    rgb, a = _over(rgb, a, plate_rgb, u.plate[3] * shape)
    rim_rgb = np.array(u.rim[:3])
    rgb, a = _over(rgb, a, rim_rgb, u.rim[3] * coverage(np.abs(distance) - 0.3, aa))

    if u.glow > 0.01:
        dot_plate = np.array([u.wing[0], 0.0])
        from_center_len = np.linalg.norm(point_local - dot_plate, axis=-1)
        t = np.clip(from_center_len / reach, 0.0, 1.0)
        strength = (0.3 if dark else 0.19) * 0.55 * min(1.0, u.glow)
        middle = (np.array(u.base[:3]) + np.array(u.core[:3])) / 2.0
        col = middle + (np.array(u.base[:3]) - middle) * t[..., None]
        rgb, a = _over(rgb, a, col, strength * (1.0 - t) * shape)

    columns = int(u.columns + 0.5)
    rows = int(u.rows + 0.5)
    pitch = u.pitch
    center_offset = np.array([columns - 1.0, rows - 1.0]) * 0.5
    shift = np.array([u.ears[2], 0.0])
    i0 = np.round((point_local[..., 0] - shift[0]) / pitch + center_offset[0]).astype(int)
    j0 = np.round(point_local[..., 1] / pitch + center_offset[1]).astype(int)
    unlit = 0.07 if dark else 0.085
    full = 0.96 if dark else 1.0
    curve = 0.9 if dark else 0.75
    presence = 0.5 + 0.5 * max(u.live, u.cool)
    glass_hud = False
    halo = 0.132 if not glass_hud else 0.044
    dot_half_size = np.array([half_w, half_h])
    if u.wing[2] > 0.5:
        dot_half_size = np.array([u.wing[1], half_h])
    dot_plate_pt = np.array([u.wing[0], 0.0])
    base_rgb = np.array(u.base[:3])
    core_rgb = np.array(u.core[:3])

    for dj in (-1, 0, 1):
        for di in (-1, 0, 1):
            i = i0 + di
            j = j0 + dj
            inside = (i >= 0) & (j >= 0) & (i < columns) & (j < rows)
            if not bool(inside.any()):
                continue
            ii = np.where(inside, i, 0)
            jj = np.where(inside, j, 0)
            idx = jj * columns + ii
            power_v = dots[idx, 0]
            fresh_v = dots[idx, 1]
            center = (np.stack([ii, jj], axis=-1).astype(float) - center_offset) * pitch + shift
            cap = -rounded_box(center - dot_plate_pt, dot_half_size, radius)
            mask = sstep(1.4, 4.6, cap)
            keep = inside & (mask > 0.0)
            if not bool(keep.any()):
                continue
            power = np.where(keep, np.maximum(power_v, 1e-5), 1e-5)
            fresh = np.where(keep, fresh_v, 0.0)
            row = np.abs(center[..., 1]) / half_h
            floor_alpha = unlit * (1.0 - 0.7 * sstep(0.35, 0.95, row)) * presence * u.grid
            alpha = floor_alpha + (full - floor_alpha) * np.power(power, curve * (1.4 + (1.0 - 1.4) * fresh))
            dot_radius = (
                (0.25 + 0.17 * np.power(power, 0.6))
                * (1.0 + ((0.82 + (1.0 - 0.82) * fresh) - 1.0) * sstep(0.03, 0.2, power))
                * pitch
            )
            core = np.clip(power * power * 1.1, 0.0, 0.9) * (0.3 + 0.7 * fresh)
            color = base_rgb + (core_rgb - base_rgb) * core[..., None]
            from_center = np.linalg.norm(point_local - center, axis=-1)
            m = mask * shape
            lit = keep & (power_v > 0.05)
            halo_alpha = np.where(
                lit,
                halo * power * power * mask * shape * coverage(from_center - dot_radius * 2.0, aa),
                0.0,
            )
            rgb, a = _over(rgb, a, np.where(lit[..., None], color, 0.0), halo_alpha)
            core_alpha = np.where(keep, alpha * m * coverage(from_center - dot_radius, aa), 0.0)
            rgb, a = _over(rgb, a, np.where(keep[..., None], color, 0.0), core_alpha)

    rgb = rgb * u.opacity
    a = a * u.opacity
    rgb = np.clip(rgb, 0.0, 1.0)
    a = np.clip(a, 0.0, 1.0)
    straight = np.zeros(point.shape[:-1] + (4,))
    denom = np.where(a > 0.0, a, 1.0)
    straight[..., 0] = np.where(a > 0.0, rgb[..., 0] / denom, 0.0)
    straight[..., 1] = np.where(a > 0.0, rgb[..., 1] / denom, 0.0)
    straight[..., 2] = np.where(a > 0.0, rgb[..., 2] / denom, 0.0)
    straight[..., 3] = a
    img = Image.fromarray((straight * 255).round().astype("uint8"), "RGBA")
    return img
