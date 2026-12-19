"""Apple-style chrome for the floating pill, rendered with supersampled Pillow.

The pill window is colour-keyed (``#010203`` is transparent), so the message
card, the mode chip and the circular controls are drawn here as small cached
RGBA images: soft vertical gradients, a single hairline rim that catches light
at the top, squircle-ish corners and true anti-aliased circles.  The canvas
composites them into the HUD frame in Python, which keeps Tk's 1x aliased
ovals off the pill and lets the controls feel like macOS/iOS glass.
"""

from __future__ import annotations

from functools import lru_cache

from PIL import Image, ImageDraw

# Supersampling factor for chrome assets (drawn big, downsampled with LANCZOS).
S = 4

RGB = tuple[int, int, int]


def _rgb(color: str | RGB) -> RGB:
    if isinstance(color, str):
        c = color.lstrip("#")
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return int(color[0]), int(color[1]), int(color[2])


def _mix(a: str | RGB, b: str | RGB, t: float) -> RGB:
    ca, cb = _rgb(a), _rgb(b)
    return tuple(int(round(ca[i] + (cb[i] - ca[i]) * t)) for i in range(3))  # type: ignore[return-value]


def _vgrad(w: int, h: int, top: str | RGB, bottom: str | RGB, *, curve: float = 1.0) -> Image.Image:
    """Vertical gradient as an RGB image."""
    import numpy as np

    t = np.linspace(0.0, 1.0, h, dtype=np.float32) ** curve
    ta = np.array(_rgb(top), dtype=np.float32)
    ba = np.array(_rgb(bottom), dtype=np.float32)
    col = ta[None, :] * (1.0 - t[:, None]) + ba[None, :] * t[:, None]
    arr = np.broadcast_to(col[:, None, :], (h, w, 3)).astype(np.uint8).copy()
    return Image.fromarray(arr, "RGB")


def _rim_layer(
    outer: Image.Image,
    inner: Image.Image,
    top_alpha: float,
    bottom_alpha: float,
    color: str | RGB,
) -> Image.Image:
    """Hairline rim between ``outer`` and ``inner`` masks, brighter at the top."""
    import numpy as np

    w, h = outer.size
    outer_a = np.asarray(outer, dtype=np.float32) / 255.0
    inner_a = np.asarray(inner, dtype=np.float32) / 255.0
    ring = np.clip(outer_a - inner_a, 0.0, 1.0)
    shade = np.linspace(top_alpha, bottom_alpha, h, dtype=np.float32)[:, None] * ring
    alpha = Image.fromarray(np.clip(shade, 0, 255).astype(np.uint8), "L")
    r, g, b = _rgb(color)
    layer = Image.new("RGBA", (w, h), (r, g, b, 0))
    layer.putalpha(alpha)
    return layer


def _rounded_masks(W: int, H: int, radius: int, inset: int) -> tuple[Image.Image, Image.Image]:
    outer = Image.new("L", (W, H), 0)
    inner = Image.new("L", (W, H), 0)
    ImageDraw.Draw(outer).rounded_rectangle((0, 0, W - 1, H - 1), radius=radius, fill=255)
    if inset > 0:
        ImageDraw.Draw(inner).rounded_rectangle(
            (inset, inset, W - 1 - inset, H - 1 - inset), radius=max(1, radius - inset), fill=255
        )
    return outer, inner


@lru_cache(maxsize=64)
def card_image(w: int, h: int) -> Image.Image:
    """Dark glass notification card: gradient fill, top sheen, hairline rim."""
    import numpy as np

    w, h = max(4, int(w)), max(4, int(h))
    W, H = w * S, h * S
    radius = int(round(min(20.0, h / 2.0) * S))

    body = _vgrad(W, H, "#2C2C31", "#18181B", curve=1.15).convert("RGBA")
    # Soft sheen across the top third gives the card its "lit glass" feel.
    arr = np.asarray(body, dtype=np.float32).copy()
    ys = np.linspace(0.0, 1.0, H, dtype=np.float32)
    sheen = np.clip(1.0 - ys / 0.45, 0.0, 1.0) ** 2 * 12.0
    arr[..., :3] = np.clip(arr[..., :3] + sheen[:, None, None], 0, 255)
    body = Image.fromarray(arr.astype(np.uint8), "RGBA")

    inset = max(1, S)
    outer, inner = _rounded_masks(W, H, radius, inset)
    body.putalpha(outer)
    body = Image.alpha_composite(body, _rim_layer(outer, inner, 84.0, 30.0, (255, 255, 255)))
    return body.resize((w, h), Image.LANCZOS)


@lru_cache(maxsize=128)
def chip_image(w: int, h: int, accent: str) -> Image.Image:
    """Tinted status capsule (mode chip) with its own hairline accent rim."""
    w, h = max(4, int(w)), max(4, int(h))
    W, H = w * S, h * S
    R = H // 2
    inset = max(1, int(round(S * 0.9)))

    top = _mix("#2B2B30", accent, 0.22)
    bottom = _mix("#1C1C20", accent, 0.16)
    body = _vgrad(W, H, top, bottom).convert("RGBA")
    outer, inner = _rounded_masks(W, H, R, inset)
    body.putalpha(outer)
    rim = _rim_layer(outer, inner, 132.0, 72.0, _mix(accent, "#FFFFFF", 0.25))
    body = Image.alpha_composite(body, rim)
    return body.resize((w, h), Image.LANCZOS)


def _round_line(draw: ImageDraw.ImageDraw, p1, p2, width: float, fill) -> None:
    draw.line([p1, p2], fill=fill, width=max(1, int(round(width))))
    r = width / 2.0
    for x, y in (p1, p2):
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def _rounded_triangle(draw: ImageDraw.ImageDraw, pts, radius: float, fill) -> None:
    draw.polygon(pts, fill=fill)
    for x, y in pts:
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=fill)


@lru_cache(maxsize=64)
def button_image(kind: str, hover: bool = False, pressed: bool = False) -> Image.Image:
    """Circular control (``close``, ``stop`` or ``resume``) as an RGBA tile.

    The returned tile is square with a 2px transparent margin for the rim AA;
    callers paste it centred on the button's centre point.
    """
    import numpy as np

    diameter = 28 if kind == "close" else 22
    margin = 2
    tile = diameter + 2 * margin
    W = tile * S
    cx = cy = W / 2.0
    scale = 0.93 if pressed else 1.0
    d = diameter * scale * S
    rad = d / 2.0

    if kind == "close":
        if hover:
            top, bottom = "#45454F", "#2D2D35"
        elif pressed:
            top, bottom = "#26262C", "#1C1C21"
        else:
            top, bottom = "#35353C", "#232328"
        glyph_col = "#F5F5F7" if (hover or pressed) else "#C9C9D1"
        rim_top, rim_bottom = 96.0, 26.0
        rim_color: str | RGB = (255, 255, 255)
        sheen_strength = 8.0
    elif kind == "stop":
        if hover:
            top, bottom = "#FFF1E8", "#FFDFCE"
        elif pressed:
            top, bottom = "#E2E2E6", "#CFCFD5"
        else:
            top, bottom = "#FFFFFF", "#E9E9EE"
        glyph_col = "#111114"
        rim_top, rim_bottom = 120.0, 20.0
        rim_color = (255, 255, 255)
        sheen_strength = 0.0
    else:  # resume
        if hover:
            top, bottom = "#FFA47C", "#FF6B3C"
        elif pressed:
            top, bottom = "#F25A2B", "#DE4A1C"
        else:
            top, bottom = "#FF9061", "#FF5B2A"
        glyph_col = "#FFFFFF"
        rim_top, rim_bottom = 150.0, 34.0
        rim_color = (255, 255, 255)
        sheen_strength = 16.0

    grad = _vgrad(W, W, top, bottom).convert("RGBA")
    if sheen_strength > 0:
        arr = np.asarray(grad, dtype=np.float32).copy()
        ys = np.linspace(0.0, 1.0, W, dtype=np.float32)
        sheen = np.clip(1.0 - ys / 0.5, 0.0, 1.0) ** 2 * sheen_strength
        arr[..., :3] = np.clip(arr[..., :3] + sheen[:, None, None], 0, 255)
        grad = Image.fromarray(arr.astype(np.uint8), "RGBA")

    box = (cx - rad, cy - rad, cx + rad, cy + rad)
    outer = Image.new("L", (W, W), 0)
    ImageDraw.Draw(outer).ellipse(box, fill=255)
    inset = max(1, int(round(1.0 * S)))
    inner = Image.new("L", (W, W), 0)
    ImageDraw.Draw(inner).ellipse(
        (cx - rad + inset, cy - rad + inset, cx + rad - inset, cy + rad - inset), fill=255
    )
    grad.putalpha(outer)
    grad = Image.alpha_composite(grad, _rim_layer(outer, inner, rim_top, rim_bottom, rim_color))

    draw = ImageDraw.Draw(grad)
    if kind == "close":
        half = 4.4 * S
        width = 2.1 * S
        _round_line(draw, (cx - half, cy - half), (cx + half, cy + half), width, glyph_col)
        _round_line(draw, (cx + half, cy - half), (cx - half, cy + half), width, glyph_col)
    elif kind == "stop":
        sq = (5.4 - (0.4 if pressed else 0.0)) * S
        draw.rounded_rectangle((cx - sq, cy - sq, cx + sq, cy + sq), radius=2.4 * S, fill=glyph_col)
    else:  # resume: white play triangle, optically nudged right
        pts = [
            (cx - 2.7 * S, cy - 4.5 * S),
            (cx - 2.7 * S, cy + 4.5 * S),
            (cx + 4.6 * S, cy + 0.2 * S),
        ]
        _rounded_triangle(draw, pts, 1.15 * S, glyph_col)

    return grad.resize((tile, tile), Image.LANCZOS)


def paste_centered(frame: Image.Image, tile: Image.Image, cx: float, cy: float) -> None:
    """Alpha-composite an RGBA tile onto an RGB frame, centred at (cx, cy)."""
    x = int(round(cx - tile.width / 2.0))
    y = int(round(cy - tile.height / 2.0))
    frame.paste(tile, (x, y), tile.getchannel("A"))
