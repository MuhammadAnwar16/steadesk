"""Draws the Steadesk app icon and writes every format the app needs (macOS).

    uv run --no-project --with numpy --with pillow python scripts/make-icon.py

The mark is an S made of three level slabs (steady, desk) with one warm light at
the end of the top one. Everything is drawn from the shapes below, so change a
number and re-run instead of editing the images.

Writes to resources/: icon.icns (macOS), icon.ico (Windows), icon.png (Linux, dev).
"""

import math
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "resources"
N, SS = 1024, 2  # canvas size, supersampling
M = N * SS
_y, _x = np.mgrid[0:M, 0:M].astype(np.float32)
X, Y = (_x + 0.5) / SS, (_y + 0.5) / SS

PLATE_TOP, PLATE_BOTTOM, PLATE_GLOW = "#1f5553", "#071a1f", "#7fd6c0"
MARK_TOP, MARK_BOTTOM = "#ffffff", "#dbe7e1"
LIGHT_TOP, LIGHT_BOTTOM = "#ffc890", "#f0552f"


def rgb(h):
    return np.array([int(h[i : i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


def coverage(d):
    """Signed distance (negative inside) to anti-aliased opacity."""
    return np.clip(0.5 - d * SS, 0, 1)


def gradient(c0, c1, x0, y0, x1, y1):
    t = ((X - x0) * (x1 - x0) + (Y - y0) * (y1 - y0)) / ((x1 - x0) ** 2 + (y1 - y0) ** 2)
    t = np.clip(t, 0, 1)[..., None]
    return rgb(c0) * (1 - t) + rgb(c1) * t


def blur(a, radius):
    im = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(radius * SS))).astype(np.float32) / 255


def drop(a, dy):
    k = round(dy * SS)
    return np.pad(a, ((k, 0), (0, 0)))[:M] if k else a


def stroke(points, width):
    d = np.full((M, M), 1e9, np.float32)
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        px, py, vx, vy = X - ax, Y - ay, bx - ax, by - ay
        t = np.clip((px * vx + py * vy) / (vx * vx + vy * vy), 0, 1)
        d = np.minimum(d, np.hypot(px - t * vx, py - t * vy))
    return d - width / 2


def rounded_plate(size):
    """Straight sides with smooth corners, like the macOS icon grid."""
    n, r = 2.3, size * 0.252
    qx, qy = np.abs(X - 512) - size / 2 + r, np.abs(Y - 512) - size / 2 + r
    corner = (np.maximum(qx, 0) ** n + np.maximum(qy, 0) ** n) ** (1 / n)
    return corner + np.minimum(np.maximum(qx, qy), 0) - r


class Canvas:
    def __init__(self):
        self.c, self.a = np.zeros((M, M, 3), np.float32), np.zeros((M, M), np.float32)

    def over(self, colour, alpha):
        alpha = np.clip(alpha, 0, 1)
        out = alpha + self.a * (1 - alpha)
        mixed = colour * alpha[..., None] + self.c * (self.a * (1 - alpha))[..., None]
        self.c, self.a = mixed / np.maximum(out, 1e-6)[..., None], out

    def image(self):
        grain = np.random.default_rng(1).normal(0, 0.0015, (M, M, 1))  # stops gradient banding
        px = np.dstack([self.c + grain, self.a])
        im = Image.fromarray((np.clip(px, 0, 1) * 255 + 0.5).astype(np.uint8), "RGBA")
        return im.resize((N, N), Image.LANCZOS)


def lit_shape(cv, d, fill, clip, shadow):
    """A slightly raised shape: soft shadow, fill, light on top edges, shade below."""
    m, black, white = coverage(d), rgb("#000000"), rgb("#ffffff")
    cv.over(black, drop(blur(m, 22), 16) * shadow * clip)
    cv.over(black, drop(blur(m, 5), 4) * shadow * 0.6 * clip)
    cv.over(fill, m * clip)
    facing = np.gradient(d, 1 / SS, axis=0)
    edge = np.exp(-(((d + 2.2) / 2.2) ** 2))
    cv.over(white, m * edge * np.clip(-facing, 0, 1) * 0.55)
    cv.over(black, m * edge * np.clip(facing, 0, 1) * 0.18)


def draw(plate=824, mark=1.0, width=108, outer_shadow=True):
    """plate: size of the background; mark: scale of the S; width: slab thickness."""
    cv, d = Canvas(), rounded_plate(plate)
    m, black, white = coverage(d), rgb("#000000"), rgb("#ffffff")
    top, bottom = 512 - plate / 2, 512 + plate / 2
    if outer_shadow:
        cv.over(black, drop(blur(m, 14), 12) * 0.30)
        cv.over(black, drop(blur(m, 3), 2) * 0.16)
    cv.over(gradient(PLATE_TOP, PLATE_BOTTOM, 512, top, 512, bottom), m)
    cv.over(rgb(PLATE_GLOW), np.exp(-((X - 330) ** 2 + (Y - 170) ** 2) / 380**2) * 0.42 * m)
    facing, edge = np.gradient(d, 1 / SS, axis=0), np.exp(-(((d + 1.8) / 1.8) ** 2))
    cv.over(white, m * edge * np.clip(-facing, 0, 1) * 0.35)
    cv.over(black, m * edge * np.clip(facing, 0, 1) * 0.25)

    def at(x, y):
        return 512 + (x - 512) * mark, 512 + (y - 512) * mark

    r, left, right, y1 = 95, 424, 600, 322
    turn = np.linspace(0, math.pi, 48)
    s = [(560, y1)]
    s += [(left - r * math.sin(t), y1 + r - r * math.cos(t)) for t in turn]
    s += [(right + r * math.sin(t), y1 + 3 * r - r * math.cos(t)) for t in turn]
    s += [(332, y1 + 4 * r)]
    body = stroke([at(*p) for p in s], width * mark)
    lit_shape(cv, body, gradient(MARK_TOP, MARK_BOTTOM, 512, 262, 512, 762), m, 0.38)

    cx, cy = at(692, y1)
    light = np.hypot(X - cx, Y - cy) - width * mark / 2
    cv.over(rgb(LIGHT_BOTTOM), np.exp(-(((X - cx) ** 2 + (Y - cy) ** 2) / (120 * mark) ** 2)) * 0.28 * m * (1 - coverage(body)))
    lit_shape(cv, light, gradient(LIGHT_TOP, LIGHT_BOTTOM, cx - 30, cy - 52, cx + 28, cy + 58), m, 0.30)
    return cv.image()


def fit(im, size):
    return im.resize((size, size), Image.LANCZOS)


def main():
    # Small sizes get a larger, bolder mark, as detail is lost there.
    mac, mac_small = draw(), draw(plate=880, mark=1.22, width=112)
    win = draw(plate=1000, mark=1.2, outer_shadow=False)
    win_small = draw(plate=1016, mark=1.38, width=114, outer_shadow=False)

    OUT.mkdir(exist_ok=True)
    mac.save(OUT / "icon.png", optimize=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    layers = [fit(win_small if s <= 32 else win, s) for s in sizes]
    layers[-1].save(OUT / "icon.ico", sizes=[(s, s) for s in sizes], append_images=layers[:-1])
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "icon.iconset"
        iconset.mkdir()
        for pt in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                px = pt * scale
                name = f"icon_{pt}x{pt}{'@2x' if scale == 2 else ''}.png"
                fit(mac_small if px <= 32 else mac, px).save(iconset / name)
        subprocess.run(["iconutil", "-c", "icns", iconset, "-o", OUT / "icon.icns"], check=True)
    print("wrote", ", ".join(p.name for p in sorted(OUT.glob("icon.*"))))


if __name__ == "__main__":
    main()
