"""Pillow-rendered Apple-style chrome for the desktop workspace.

Tk canvas primitives (ovals, smooth polygons) are aliased and look rough at
small sizes, so the app's glass cards, switches, segmented controls and
settings icon tiles are drawn supersampled with Pillow and shown as cached
``PhotoImage`` tiles by the widgets in :mod:`freefall.winapp.studio`.
"""

from __future__ import annotations

import math
import os
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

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
    import numpy as np

    t = np.linspace(0.0, 1.0, h, dtype=np.float32) ** curve
    ta = np.array(_rgb(top), dtype=np.float32)
    ba = np.array(_rgb(bottom), dtype=np.float32)
    col = ta[None, :] * (1.0 - t[:, None]) + ba[None, :] * t[:, None]
    arr = np.broadcast_to(col[:, None, :], (h, w, 3)).astype(np.uint8).copy()
    return Image.fromarray(arr, "RGB")


def _rim(outer: Image.Image, inner: Image.Image, top: str | RGB, bottom: str | RGB) -> Image.Image:
    """1px border between ``outer`` and ``inner`` masks, shading top to bottom."""
    import numpy as np

    w, h = outer.size
    oa = np.asarray(outer, dtype=np.float32) / 255.0
    ia = np.asarray(inner, dtype=np.float32) / 255.0
    ring = np.clip(oa - ia, 0.0, 1.0)
    ta = np.array(_rgb(top), dtype=np.float32)
    ba = np.array(_rgb(bottom), dtype=np.float32)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    col = ta[None, :] * (1.0 - t) + ba[None, :] * t
    arr = np.zeros((h, w, 4), dtype=np.float32)
    arr[..., :3] = col[:, None, :]
    arr[..., 3] = ring * 255.0
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")


def _rounded_pair(W: int, H: int, R: int, inset: int) -> tuple[Image.Image, Image.Image]:
    outer = Image.new("L", (W, H), 0)
    ImageDraw.Draw(outer).rounded_rectangle((0, 0, W - 1, H - 1), radius=max(0, R), fill=255)
    inner = Image.new("L", (W, H), 0)
    if inset > 0 and W > 2 * inset + 2 and H > 2 * inset + 2:
        ImageDraw.Draw(inner).rounded_rectangle(
            (inset, inset, W - 1 - inset, H - 1 - inset),
            radius=max(0, R - inset),
            fill=255,
        )
    return outer, inner


@lru_cache(maxsize=512)
def card_image(
    w: int,
    h: int,
    radius: int,
    top: str,
    bottom: str,
    rim_top: str,
    rim_bottom: str,
) -> Image.Image:
    """Rounded glass panel: soft vertical gradient + hairline rim that catches light."""
    w, h = max(2, int(w)), max(2, int(h))
    W, H = w * S, h * S
    R = int(round(min(radius, w / 2.0, h / 2.0) * S))
    W, H = w * S, h * S
    body = _vgrad(W, H, top, bottom).convert("RGBA")
    outer, inner = _rounded_pair(W, H, R, max(1, S))
    body.putalpha(outer)
    body = Image.alpha_composite(body, _rim(outer, inner, rim_top, rim_bottom))
    return body.resize((w, h), Image.LANCZOS)


@lru_cache(maxsize=256)
def segment_widths(labels: tuple[str, ...], font_px: int, padx: int, min_width: int = 0) -> tuple[int, ...]:
    reg = _font(font_px * S, "regular")
    semi = _font(font_px * S, "semibold")
    out = []
    for label in labels:
        tw = max(reg.getlength(label), semi.getlength(label)) / S
        out.append(max(min_width, int(math.ceil(tw)) + 2 * padx))
    return tuple(out)


@lru_cache(maxsize=128)
def segmented_image(
    widths: tuple[int, ...],
    labels: tuple[str, ...],
    selected: int,
    hover: int,
    height: int,
    font_px: int,
    track: str,
    track_rim: str,
    sel_top: str,
    sel_bottom: str,
    sel_rim: str,
    sel_text: str,
    text_color: str,
    hover_fill: tuple[int, int, int, int],
) -> Image.Image:
    """macOS-style segmented control rendered as one anti-aliased tile."""
    height = max(16, int(height))
    total_w = int(sum(widths)) + 4
    W, H = total_w * S, height * S
    R = H // 2

    base = _vgrad(W, H, track, track).convert("RGBA")
    outer, inner = _rounded_pair(W, H, R, max(1, S))
    base.putalpha(outer)
    base = Image.alpha_composite(base, _rim(outer, inner, track_rim, track_rim))

    def _seg_box(idx: int) -> tuple[int, int, int, int]:
        x0 = (2 + sum(widths[:idx])) * S
        x1 = x0 + widths[idx] * S
        pad = 2 * S
        return x0, pad, x1, H - pad

    def _capsule(box, fill_top: str, fill_bottom: str, rim_top: str, rim_bottom: str) -> Image.Image:
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        r = max(2, h // 2)
        layer = _vgrad(w, h, fill_top, fill_bottom).convert("RGBA")
        o, i = _rounded_pair(w, h, r, max(1, S))
        layer.putalpha(o)
        layer = Image.alpha_composite(layer, _rim(o, i, rim_top, rim_bottom))
        full = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        full.paste(layer, (x0, y0))
        return full

    if 0 <= hover < len(widths) and hover != selected:
        import numpy as np

        hx = _seg_box(hover)
        hw, hh = hx[2] - hx[0], hx[3] - hx[1]
        hlay = Image.new("RGBA", (hw, hh), hover_fill)
        hm_arr = np.zeros((hh, hw, 4), dtype=np.uint8)
        hm_arr[..., 0], hm_arr[..., 1], hm_arr[..., 2] = hover_fill[:3]
        hm_mask = Image.new("L", (hw, hh), 0)
        ImageDraw.Draw(hm_mask).rounded_rectangle((0, 0, hw - 1, hh - 1), radius=max(2, hh // 2), fill=255)
        hm_arr[..., 3] = (np.asarray(hm_mask, dtype=np.float32) * (hover_fill[3] / 255.0)).astype(np.uint8)
        hlay = Image.fromarray(hm_arr, "RGBA")
        base.alpha_composite(hlay, dest=(hx[0], hx[1]))

    if 0 <= selected < len(widths):
        base = Image.alpha_composite(base, _capsule(_seg_box(selected), sel_top, sel_bottom, sel_rim, track_rim))

    draw = ImageDraw.Draw(base)
    x = 2
    for i, (w_i, label) in enumerate(zip(widths, labels)):
        font = _font(font_px * S, "semibold" if i == selected else "regular")
        fill = sel_text if i == selected else text_color
        cx = (x + w_i / 2.0) * S
        cy = H / 2.0
        draw.text((cx, cy), label, font=font, fill=fill, anchor="mm")
        x += w_i
    return base.resize((total_w, height), Image.LANCZOS)


@lru_cache(maxsize=16)
def _font(size_px: int, weight: str = "regular") -> ImageFont.FreeTypeFont:
    size_px = max(4, int(size_px))
    names = {"regular": "segoeui.ttf", "semibold": "seguisb.ttf", "bold": "segoeuib.ttf"}
    path = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", names.get(weight, names["regular"]))
    try:
        return ImageFont.truetype(path, size_px)
    except Exception:
        return ImageFont.load_default()


@lru_cache(maxsize=64)
def toggle_image(on: bool, hover: bool, pressed: bool, on_color: str, off_color: str) -> Image.Image:
    """Apple-style switch tile (50x30 with room for knob shadow)."""
    w, h = 50, 30
    W, H = w * S, h * S
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    tx0, ty0, tx1, ty1 = 4 * S, 2 * S, 46 * S, 28 * S
    tw, th = tx1 - tx0, ty1 - ty0
    track_r = th // 2
    if on:
        top = _mix(on_color, "#FFFFFF", 0.16)
        bottom = _mix(on_color, "#000000", 0.10)
    else:
        top = _mix(off_color, "#FFFFFF", 0.10 if hover else 0.045)
        bottom = _mix(off_color, "#000000", 0.12)
    track = _vgrad(tw, th, top, bottom).convert("RGBA")
    o, i = _rounded_pair(tw, th, track_r, max(1, S))
    track.putalpha(o)
    track = Image.alpha_composite(
        track,
        _rim(o, i, _mix(top, "#FFFFFF", 0.20), _mix(bottom, "#000000", 0.25)),
    )
    img.alpha_composite(track, dest=(tx0, ty0))

    rad = (10.6 if pressed else 10.0) * S
    cy = H / 2.0
    cx = (33.0 if on else 17.0) * S
    # soft drop shadow under the knob (drawn at 1x then blurred by upscaling)
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.ellipse(
        (cx / S - rad / S - 0.6, cy / S - rad / S + 1.2, cx / S + rad / S + 0.6, cy / S + rad / S + 1.6),
        fill=(0, 0, 0, 70),
    )
    shadow = shadow.resize((W, H), Image.BILINEAR)
    img = Image.alpha_composite(img, shadow)

    kw, kh = int(round(rad * 2)), int(round(rad * 2))
    knob = _vgrad(kw, kh, "#FFFFFF", "#ECECEF").convert("RGBA")
    km = Image.new("L", (kw, kh), 0)
    ImageDraw.Draw(km).ellipse((0, 0, kw - 1, kh - 1), fill=255)
    knob.putalpha(km)
    img.alpha_composite(knob, dest=(int(round(cx - rad)), int(round(cy - rad))))
    return img.resize((w, h), Image.LANCZOS)


def _round_line(draw: ImageDraw.ImageDraw, p1, p2, width: float, fill) -> None:
    draw.line([p1, p2], fill=fill, width=max(1, int(round(width))))
    r = width / 2.0
    for x, y in (p1, p2):
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)


@lru_cache(maxsize=64)
def icon_tile(kind: str, size: int, top: str, bottom: str) -> Image.Image:
    """Rounded settings icon tile with a white line glyph (26pt design grid)."""
    size = int(size)
    W = size * S
    img = _vgrad(W, W, top, bottom).convert("RGBA")
    R = int(round(size * 0.27 * S))
    mask = Image.new("L", (W, W), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, W - 1), radius=R, fill=255)
    img.putalpha(mask)
    inner = Image.new("L", (W, W), 0)
    inset = max(1, S)
    ImageDraw.Draw(inner).rounded_rectangle(
        (inset, inset, W - 1 - inset, W - 1 - inset), radius=max(1, R - inset), fill=255
    )
    img = Image.alpha_composite(img, _rim(mask, inner, _mix(top, "#FFFFFF", 0.45), _mix(bottom, "#000000", 0.18)))

    d = ImageDraw.Draw(img)
    col = (255, 255, 255, 238)
    k = W / 26.0
    sw = 1.75 * k

    def P(x: float, y: float) -> tuple[float, float]:
        return x * k, y * k

    if kind == "gear":
        c = P(13, 13)
        r_out = 6.0 * k
        d.ellipse((c[0] - r_out, c[1] - r_out, c[0] + r_out, c[1] + r_out), outline=col, width=max(1, int(round(sw))))
        r = 2.3 * k
        d.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), outline=col, width=max(1, int(round(sw))))
        for i in range(6):
            a = math.radians(i * 60 + 30)
            _round_line(
                d,
                P(13 + math.cos(a) * 6.0, 13 + math.sin(a) * 6.0),
                P(13 + math.cos(a) * 8.6, 13 + math.sin(a) * 8.6),
                sw * 1.35,
                col,
            )
    elif kind == "mic":
        d.rounded_rectangle((10.3 * k, 4.8 * k, 15.7 * k, 14.2 * k), radius=2.7 * k, fill=col)
        d.arc((7.8 * k, 7.6 * k, 18.2 * k, 17.0 * k), start=15, end=165, fill=col, width=max(1, int(round(sw))))
        _round_line(d, P(13, 16.2), P(13, 20.8), sw, col)
        _round_line(d, P(9.4, 20.8), P(16.6, 20.8), sw, col)
    elif kind == "models":
        _round_line(d, P(13, 5.0), P(21, 9.4), sw, col)
        _round_line(d, P(21, 9.4), P(13, 13.8), sw, col)
        _round_line(d, P(13, 13.8), P(5, 9.4), sw, col)
        _round_line(d, P(5, 9.4), P(13, 5.0), sw, col)
        _round_line(d, P(5, 13.6), P(13, 18.0), sw, col)
        _round_line(d, P(13, 18.0), P(21, 13.6), sw, col)
        _round_line(d, P(5, 17.6), P(13, 22.0), sw, col)
        _round_line(d, P(13, 22.0), P(21, 17.6), sw, col)
    elif kind == "safety":
        _round_line(d, P(13, 4.2), P(20, 6.7), sw, col)
        _round_line(d, P(20, 6.7), P(20, 13.0), sw, col)
        _round_line(d, P(20, 13.0), P(13, 21.6), sw, col)
        _round_line(d, P(13, 21.6), P(6, 13.0), sw, col)
        _round_line(d, P(6, 13.0), P(6, 6.7), sw, col)
        _round_line(d, P(6, 6.7), P(13, 4.2), sw, col)
        _round_line(d, P(9.4, 12.9), P(12.1, 15.6), sw, col)
        _round_line(d, P(12.1, 15.6), P(16.8, 9.9), sw, col)
    elif kind == "about":
        c = P(13, 13)
        r = 8.2 * k
        d.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), outline=col, width=max(1, int(round(sw))))
        r = 1.15 * k
        d.ellipse((c[0] - r, 8.5 * k - r, c[0] + r, 8.5 * k + r), fill=col)
        _round_line(d, P(13, 11.8), P(13, 17.6), sw * 1.05, col)
    else:
        c = P(13, 13)
        r = 8.0 * k
        d.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), outline=col, width=max(1, int(round(sw))))
    return img.resize((size, size), Image.LANCZOS)
