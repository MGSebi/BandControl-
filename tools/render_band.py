"""Renders the Neural Band model (own 3D model, raymarched signed distance fields) to a PNG.

    python tools/render_band.py [size] [--color black|sand] [--out path]

The band lies on a surface, seen from the front and above: a woven strap (Vectran-like weave) with
hinged sensor links around it, a larger main module at the front (button + status LED) and a metal clasp.
Output: RGBA PNG with a soft contact shadow, plus <name>.json with the LED position (0..1) so the UI can
draw the live status light on top. Only numpy and Pillow are needed; this runs at build time, not in the app.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
from PIL import Image

# -- geometry (units ~ 6 cm) --------------------------------------------------------------------
A, B = 1.00, 0.80          # ellipse radii of the loop (x, z): a wrist is oval
W = 0.34                   # strap width (y)
T = 0.055                  # strap thickness
GROUND = -W / 2 - 0.002
MAIN_THETA = math.pi / 2   # front (z max) faces the camera
LINKS = [MAIN_THETA + s * d for s in (-1, 1) for d in (0.40, 0.66, 0.92, 1.18, 1.44, 1.70, 1.96, 2.22)]
CLASP_THETA = -math.pi / 2


def frame(theta):
    """Point on the centre line, outward normal and tangent (all in xz) for parameter theta."""
    c = np.stack([A * np.cos(theta), np.zeros_like(theta), B * np.sin(theta)], -1)
    n = np.stack([np.cos(theta) / A, np.zeros_like(theta), np.sin(theta) / B], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    t = np.stack([-n[..., 2], np.zeros_like(theta), n[..., 0]], -1)
    return c, n, t


def round_box(q, half, r):
    """Rounded box SDF for local coordinates q (..., 3)."""
    d = np.abs(q) - (np.asarray(half) - r)
    outside = np.linalg.norm(np.maximum(d, 0.0), axis=-1)
    inside = np.minimum(np.max(d, axis=-1), 0.0)
    return outside + inside - r


def round_rect(qx, qy, hx, hy, r):
    dx, dy = np.abs(qx) - (hx - r), np.abs(qy) - (hy - r)
    return np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(np.maximum(dx, dy), 0) - r


PARTS = []  # (center, normal, tangent, half extents, radius, material)


def build_parts():
    PARTS.clear()
    for theta in LINKS:
        c, n, t = frame(np.array(theta))
        h = 0.032
        PARTS.append((c + n * (T / 2 + h / 2 - 0.012), n, t, (0.112, h / 2, W / 2 - 0.022), 0.03, 2))
    c, n, t = frame(np.array(MAIN_THETA))
    h = 0.085
    PARTS.append((c + n * (T / 2 + h / 2 - 0.02), n, t, (0.27, h / 2, W / 2 + 0.004), 0.06, 3))
    c, n, t = frame(np.array(CLASP_THETA))
    h = 0.05
    PARTS.append((c + n * (T / 2 + h / 2 - 0.012), n, t, (0.17, h / 2, W / 2 - 0.035), 0.02, 4))


def scene(p):
    """Distance and material id. Materials: 1 strap, 2 link, 3 main module, 4 clasp."""
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    theta = np.arctan2(z / B, x / A)
    c, n, _ = frame(theta)
    radial = np.einsum("ij,ij->i", p - c, n)
    dist = round_rect(radial, y, T / 2, W / 2, 0.022)
    mat = np.ones(len(p), dtype=np.int8)
    for center, normal, tangent, half, radius, material in PARTS:
        rel = p - center
        q = np.stack([rel @ tangent, rel @ normal, rel[:, 1]], -1)
        d = round_box(q, half, radius)
        closer = d < dist
        dist = np.where(closer, d, dist)
        mat = np.where(closer, material, mat)
    return dist, mat


def sdf(p):
    return scene(p)[0]


def normal(p, eps=1e-3):
    e = np.eye(3) * eps
    g = np.stack([sdf(p + e[i]) - sdf(p - e[i]) for i in range(3)], -1)
    return g / np.maximum(np.linalg.norm(g, axis=-1, keepdims=True), 1e-9)


def march(origin, direction, max_steps=160, far=12.0):
    n = len(direction)
    t = np.zeros(n)
    hit = np.zeros(n, bool)
    active = np.arange(n)
    for _ in range(max_steps):
        if not len(active):
            break
        pos = origin + direction[active] * t[active, None]
        d = sdf(pos)
        t[active] += d * 0.85
        done = d < 2e-4
        hit[active[done]] = True
        gone = t[active] > far
        active = active[~(done | gone)]
    return t, hit


def soft_shadow(p, light, k=10.0, steps=40):
    res = np.ones(len(p))
    t = np.full(len(p), 0.01)
    for _ in range(steps):
        d = sdf(p + light * t[:, None])
        res = np.minimum(res, np.clip(k * d / t, 0, 1))
        t += np.clip(d, 0.01, 0.15)
    return np.clip(res, 0, 1) ** 1.5


def ambient_occlusion(p, n):
    occ = np.zeros(len(p))
    for i in range(1, 6):
        h = 0.012 * i ** 1.6
        occ += (h - sdf(p + n * h)) * (0.75 ** i)
    ground = np.clip((p[:, 1] - GROUND) / 0.18, 0, 1)  # the table darkens the lower edge
    return np.clip(1 - 2.5 * occ, 0, 1) * (0.55 + 0.45 * ground)


def normalize(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def environment(r):
    """Studio: a large soft box above, a strip light at the back right, dark floor."""
    top = np.clip((r[:, 1] - 0.15) / 0.6, 0, 1) ** 1.4
    strip = np.exp(-((r[:, 0] - 0.65) ** 2) / 0.02 - ((r[:, 1] - 0.25) ** 2) / 0.08) * 0.8
    base = 0.035 + 0.05 * np.clip(r[:, 1] + 0.3, 0, 1)
    return base + 0.9 * top + strip


COLORS = {"black": {1: (0.030, 0.031, 0.034), 2: (0.040, 0.041, 0.045), 3: (0.034, 0.035, 0.038),
                    4: (0.56, 0.57, 0.60)},
          "sand": {1: (0.42, 0.36, 0.29), 2: (0.47, 0.41, 0.33), 3: (0.44, 0.39, 0.32), 4: (0.62, 0.60, 0.57)}}
GLOSS = {1: (0.025, 18.0), 2: (0.22, 38.0), 3: (0.32, 64.0), 4: (0.9, 160.0)}  # (specular, shininess)


def shade(p, n, view, mat, color):
    key = normalize(np.array([-0.45, 0.85, 0.55]))
    rim = normalize(np.array([0.75, 0.35, -0.65]))
    fill = normalize(np.array([0.3, 0.2, 1.0]))
    theta = np.arctan2(p[:, 2] / B, p[:, 0] / A)

    # Woven strap: fine diagonal twill in the albedo and a little in the normal.
    u = theta * 70.0
    v = p[:, 1] * 110.0
    weave = 0.5 + 0.5 * np.sin(u + v) * np.sin(u - v)
    strap = mat == 1
    _, nrm, tng = frame(theta)
    n = np.where(strap[:, None], normalize(n + tng * (np.cos(u + v) * 0.10)[:, None]), n)

    albedo = np.zeros((len(p), 3))
    for material, rgb in COLORS[color].items():
        albedo[mat == material] = rgb
    albedo *= np.where(strap, 0.78 + 0.44 * weave, 1.0)[:, None]
    ks = np.zeros(len(p))
    shin = np.ones(len(p))
    for material, (s, sh) in GLOSS.items():
        ks[mat == material] = s
        shin[mat == material] = sh

    shadow = soft_shadow(p + n * 0.003, key)
    ao = ambient_occlusion(p, n)
    ndl_key = np.clip(n @ key, 0, 1) * shadow
    ndl_rim = np.clip(n @ rim, 0, 1)
    ndl_fill = np.clip(n @ fill, 0, 1)
    diffuse = albedo * (1.5 * ndl_key + 0.35 * ndl_rim + 0.2 * ndl_fill + 0.16 * ao)[:, None]

    cos_v = np.clip(np.einsum("ij,ij->i", n, -view), 0, 1)
    fresnel = 0.04 + 0.96 * (1 - cos_v) ** 5
    spec = np.zeros(len(p))
    for light, strength, s in ((key, 1.6, shadow), (rim, 1.4, 1.0)):
        h = normalize(light - view)
        spec += strength * s * np.clip(n @ h if h.ndim == 1 else np.einsum("ij,ij->i", n, h), 0, 1) ** shin
    reflect = view - 2 * np.einsum("ij,ij->i", view, n)[:, None] * n
    env = environment(reflect)
    metal = mat == 4
    specular = ks * spec + np.where(metal, 0.85, ks * 0.22 + fresnel * 0.22) * env * ao
    tint = np.where(metal[:, None], albedo, 1.0)
    color_out = diffuse * np.where(metal, 0.25, 1.0)[:, None] + (specular[:, None] * tint)
    return color_out


def render(size: int, color: str = "black", supersample: float = 1.5):
    build_parts()
    res = int(size * supersample)
    eye = np.array([0.0, 1.55, 3.55])
    target = np.array([0.0, -0.05, 0.08])
    forward = normalize(target - eye)
    right = normalize(np.cross(forward, [0, 1, 0]))
    up = np.cross(right, forward)
    fov = math.radians(37)
    ys, xs = np.mgrid[0:res, 0:res]
    sx = (xs + 0.5) / res * 2 - 1
    sy = 1 - (ys + 0.5) / res * 2
    scale = math.tan(fov / 2)
    dirs = normalize(forward + right * (sx * scale)[..., None] + up * (sy * scale)[..., None]).reshape(-1, 3)

    started = time.time()
    t, hit = march(eye, dirs)
    rgb = np.zeros((len(dirs), 3))
    alpha = np.zeros(len(dirs))
    idx = np.nonzero(hit)[0]
    p = eye + dirs[idx] * t[idx, None]
    _, mat = scene(p)
    n = normal(p)
    rgb[idx] = shade(p, n, dirs[idx], mat, color)
    alpha[idx] = 1.0

    # Contact shadow on an invisible table: darkness from the band above, as alpha.
    miss = np.nonzero(~hit & (dirs[:, 1] < 0))[0]
    tg = (GROUND - eye[1]) / dirs[miss, 1]
    gp = eye + dirs[miss] * tg[:, None]
    near = np.abs(gp[:, 0]) < 1.6
    near &= np.abs(gp[:, 2]) < 1.5
    miss, gp = miss[near], gp[near]
    occlusion = np.zeros(len(gp))
    for h in (0.02, 0.06, 0.12, 0.22):
        occlusion += np.clip(1 - sdf(gp + np.array([0, h, 0])) / h, 0, 1) * 0.25
    sky = soft_shadow(gp + np.array([0, 0.002, 0]), normalize(np.array([-0.2, 1.0, 0.25])), k=4.0, steps=28)
    darkness = np.clip(0.75 * occlusion + 0.45 * (1 - sky), 0, 0.85)
    alpha[miss] = darkness
    print(f"Raymarching {res}x{res}: {time.time() - started:.1f} s")

    # Tone mapping + gamma.
    mapped = rgb / (1 + rgb)
    mapped = np.clip(mapped * 1.05, 0, 1) ** (1 / 2.2)
    image = np.concatenate([mapped, alpha[:, None]], -1).reshape(res, res, 4)
    out = Image.fromarray((image * 255 + 0.5).astype(np.uint8), "RGBA")
    out = out.resize((size, size), Image.LANCZOS)

    # LED: on the main module's outer face, right of centre.
    c, nrm, tng = frame(np.array(MAIN_THETA))
    led = c + nrm * (T / 2 + 0.085 - 0.02 + 0.001) - tng * 0.17
    rel = led - eye
    px = (rel @ right) / (rel @ forward) / scale
    py = (rel @ up) / (rel @ forward) / scale
    led_uv = ((px + 1) / 2, (1 - py) / 2)
    return out, led_uv


def crop(image, led, pad=0.04):
    """Trim the empty space around the band (alpha), keep the LED position in sync."""
    alpha = np.asarray(image)[:, :, 3]
    ys, xs = np.nonzero(alpha > 6)
    w, h = image.size
    m = int(pad * w)
    box = (max(0, xs.min() - m), max(0, ys.min() - m), min(w, xs.max() + m), min(h, ys.max() + m))
    cropped = image.crop(box)
    u = (led[0] * w - box[0]) / cropped.size[0]
    v = (led[1] * h - box[1]) / cropped.size[1]
    return cropped, (u, v)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("size", nargs="?", type=int, default=1200)
    parser.add_argument("--color", default="black", choices=list(COLORS))
    parser.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "bandcontrol" / "webui" / "band.png"))
    parser.add_argument("--supersample", type=float, default=1.5)
    args = parser.parse_args()
    image, led = render(args.size, args.color, args.supersample)
    image, led = crop(image, led)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out, optimize=True)
    out.with_suffix(".json").write_text(json.dumps({"led": [round(led[0], 4), round(led[1], 4)]}), encoding="utf-8")
    print(f"{out} ({out.stat().st_size // 1024} KB), LED bei {led[0]:.3f}/{led[1]:.3f}")


if __name__ == "__main__":
    main()
