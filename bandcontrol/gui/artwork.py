"""Drawn artwork: the Neural Band illustration, gesture glyphs and the app/tray icons (Pillow only).

Everything is rendered at 4x and scaled down, so edges stay smooth at any size.
"""

from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter

SS = 4  # supersampling


def _ellipse_mask(size, box) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).ellipse(box, fill=255)
    return mask


def _hex(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _horizontal_gradient(size, stops) -> Image.Image:
    """stops: list of (position 0..1, (r, g, b)). Returns an RGB image."""
    w, h = size
    row = Image.new("RGB", (w, 1))
    px = row.load()
    for x in range(w):
        t = x / max(1, w - 1)
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if p0 <= t <= p1:
                f = (t - p0) / max(1e-9, p1 - p0)
                px[x, 0] = tuple(round(c0[i] + (c1[i] - c0[i]) * f) for i in range(3))
                break
    return row.resize((w, h))


def _vertical_gradient(size, top, bottom) -> Image.Image:
    w, h = size
    col = Image.new("RGB", (1, h))
    px = col.load()
    for y in range(h):
        f = y / max(1, h - 1)
        px[0, y] = tuple(round(top[i] + (bottom[i] - top[i]) * f) for i in range(3))
    return col.resize((w, h))


@lru_cache(maxsize=16)
def band_image(size: int = 360, led: str = "#6b6c73", glow: bool = True) -> Image.Image:
    """The wristband in a 3/4 view from above, with the sensor pod and a status LED."""
    S = size * SS
    W = H = S
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cx, cy = W / 2, H * 0.40
    rx, ry = W * 0.40, H * 0.20  # top rim ellipse
    band_h = H * 0.17  # band width (seen as height)
    t = W * 0.035  # material thickness at the rim

    outer_top = (cx - rx, cy - ry, cx + rx, cy + ry)
    outer_bot = (cx - rx, cy - ry + band_h, cx + rx, cy + ry + band_h)
    inner_top = (cx - rx + t, cy - ry + t * 0.55, cx + rx - t, cy + ry - t * 0.55)
    inner_bot = (inner_top[0], inner_top[1] + band_h, inner_top[2], inner_top[3] + band_h)

    # Soft shadow under the band.
    shadow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shadow).ellipse((cx - rx * 0.95, cy + band_h + ry * 0.55, cx + rx * 0.95,
                                    cy + band_h + ry * 1.35), fill=150)
    shadow = shadow.filter(ImageFilter.GaussianBlur(S * 0.03))
    img.paste((0, 0, 0, 255), (0, 0), shadow)

    # Silhouette of the band body (outer surface, visible on the front).
    silhouette = ImageChops.lighter(_ellipse_mask((W, H), outer_top), _ellipse_mask((W, H), outer_bot))
    ImageDraw.Draw(silhouette).rectangle((cx - rx, cy, cx + rx, cy + band_h), fill=255)
    front = _horizontal_gradient((W, H), [(0, (22, 23, 26)), (0.18, (48, 49, 54)), (0.42, (74, 75, 81)),
                                          (0.62, (58, 59, 64)), (0.86, (34, 35, 39)), (1, (20, 21, 24))])
    img.paste(front, (0, 0), silhouette)

    # Fine sensor ribs along the front surface.
    ribs = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ribs)
    for i in range(1, 36):
        theta = math.pi * i / 36  # 0..pi = front half
        x = cx + rx * math.cos(theta)
        y = cy + ry * math.sin(theta)
        shade = int(28 * math.sin(theta))
        rd.line((x, y + band_h * 0.12, x, y + band_h * 0.88), fill=(255, 255, 255, shade), width=max(1, SS))
    img.alpha_composite(ribs)

    # Top surface: rim + visible inner wall of the back half + the opening.
    top = _ellipse_mask((W, H), outer_top)
    rim_color = _vertical_gradient((W, H), (92, 93, 99), (60, 61, 66))
    img.paste(rim_color, (0, 0), top)
    inner = _ellipse_mask((W, H), inner_top)
    wall = _vertical_gradient((W, H), (18, 19, 21), (40, 41, 45))
    img.paste(wall, (0, 0), inner)
    hole = ImageChops.multiply(inner, _ellipse_mask((W, H), inner_bot))
    img.paste((0, 0, 0, 0), (0, 0), hole)

    # Thin highlight on the rim edge.
    hl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(hl).arc(outer_top, 195, 345, fill=(255, 255, 255, 70), width=int(SS * 1.5))
    ImageDraw.Draw(hl).arc(outer_bot, 20, 160, fill=(255, 255, 255, 22), width=int(SS * 1.2))
    img.alpha_composite(hl)

    # Sensor pod on the front.
    pw, ph = rx * 0.62, band_h * 1.18
    px0, py0 = cx - pw / 2, cy + ry + band_h / 2 - ph / 2 - band_h * 0.02
    pod_mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(pod_mask).rounded_rectangle((px0, py0, px0 + pw, py0 + ph), radius=ph * 0.32, fill=255)
    pod_shadow = pod_mask.filter(ImageFilter.GaussianBlur(S * 0.012))
    img.paste((0, 0, 0, 200), (0, int(S * 0.006)), pod_shadow)
    pod = _vertical_gradient((W, H), (70, 71, 77), (30, 31, 35))
    img.paste(pod, (0, 0), pod_mask)
    edge = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(edge).rounded_rectangle((px0, py0, px0 + pw, py0 + ph), radius=ph * 0.32,
                                           outline=(255, 255, 255, 40), width=int(SS * 1.2))
    inset = ph * 0.22
    ImageDraw.Draw(edge).rounded_rectangle((px0 + inset, py0 + inset, px0 + pw - inset, py0 + ph - inset),
                                           radius=(ph - 2 * inset) * 0.4, outline=(255, 255, 255, 14),
                                           width=int(SS))
    img.alpha_composite(edge)

    # Status LED with glow.
    lr = ph * 0.075
    lx, ly = px0 + pw * 0.82, py0 + ph / 2
    color = _hex(led)
    if glow:
        g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse((lx - lr * 5, ly - lr * 5, lx + lr * 5, ly + lr * 5), fill=color + (110,))
        g = g.filter(ImageFilter.GaussianBlur(lr * 2.2))
        img.alpha_composite(g)
    ImageDraw.Draw(img).ellipse((lx - lr, ly - lr, lx + lr, ly + lr), fill=color + (255,))
    ImageDraw.Draw(img).ellipse((lx - lr * 0.4, ly - lr * 0.55, lx + lr * 0.1, ly - lr * 0.05),
                                fill=(255, 255, 255, 120))
    # Button on the pod.
    bx = px0 + pw * 0.18
    ImageDraw.Draw(img).ellipse((bx - lr * 1.6, ly - lr * 1.6, bx + lr * 1.6, ly + lr * 1.6),
                                outline=(255, 255, 255, 45), width=int(SS * 1.2))
    return img.resize((size, size), Image.LANCZOS)


@lru_cache(maxsize=16)
def app_icon(size: int = 256, dot: str | None = None, background: str = "#1e1f23") -> Image.Image:
    """Square app icon: a ring (the band seen from above) on a dark tile, optional status dot."""
    S = size * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((S * 0.04, S * 0.04, S * 0.96, S * 0.96), radius=S * 0.22, fill=_hex(background) + (255,))
    w = S * 0.11
    d.ellipse((S * 0.2, S * 0.28, S * 0.8, S * 0.72), outline=(210, 211, 216, 255), width=int(w))
    d.rounded_rectangle((S * 0.38, S * 0.6, S * 0.62, S * 0.78), radius=S * 0.06, fill=(150, 151, 158, 255))
    if dot:
        r = S * 0.13
        d.ellipse((S * 0.86 - r, S * 0.16 - r, S * 0.86 + r, S * 0.16 + r), fill=_hex(dot) + (255,),
                  outline=_hex(background) + (255,), width=int(S * 0.04))
    return img.resize((size, size), Image.LANCZOS)


def write_ico(path) -> None:
    image = app_icon(256)
    image.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


@lru_cache(maxsize=64)
def gesture_glyph(gesture: str, size: int = 40, color: str = "#c9cad0", active: bool = False) -> Image.Image:
    """Small round glyph for a gesture: arrow for swipes, dots for taps, ring for hold."""
    S = size * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fill = (68, 70, 78, 255) if active else (40, 41, 46, 255)
    d.ellipse((0, 0, S - 1, S - 1), fill=fill)
    c = _hex(color) + (255,)
    m = S / 2
    lw = int(S * 0.07)
    if gesture.startswith("swipe_"):
        direction = gesture[6:]
        angle = {"right": 0, "down": 90, "left": 180, "up": 270}[direction]
        a = math.radians(angle)
        L = S * 0.22
        x0, y0 = m - L * math.cos(a), m - L * math.sin(a)
        x1, y1 = m + L * math.cos(a), m + L * math.sin(a)
        d.line((x0, y0, x1, y1), fill=c, width=lw)
        for side in (-1, 1):
            b = a + math.pi + side * math.radians(40)
            d.line((x1, y1, x1 + S * 0.14 * math.cos(b), y1 + S * 0.14 * math.sin(b)), fill=c, width=lw)
        d.ellipse((x1 - lw / 2, y1 - lw / 2, x1 + lw / 2, y1 + lw / 2), fill=c)
    else:
        finger, _, kind = gesture.partition("_")
        r = S * 0.085
        if kind == "tap":
            d.ellipse((m - r, m - r, m + r, m + r), fill=c)
        elif kind == "doubletap":
            for dx in (-S * 0.12, S * 0.12):
                d.ellipse((m + dx - r, m - r, m + dx + r, m + r), fill=c)
        else:  # hold
            d.ellipse((m - r, m - r, m + r, m + r), fill=c)
            R = S * 0.24
            d.arc((m - R, m - R, m + R, m + R), -90, 200, fill=c, width=int(lw * 0.8))
        # finger marker: one bar = index, two = middle
        bars = 1 if finger == "index" else 2
        for i in range(bars):
            x = m + (i - (bars - 1) / 2) * S * 0.09
            d.line((x, S * 0.2, x, S * 0.29), fill=c[:3] + (150,), width=int(lw * 0.7))
    return img.resize((size, size), Image.LANCZOS)
