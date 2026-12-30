"""Generate assets/icon.png (512 px) and assets/icon.ico (multi-size) from the
same design as frontend/public/favicon.svg — a violet-to-fuchsia gradient rounded
square with a white four-point sparkle."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)

SCALE = 4            # supersampling factor
SIZE = 512
W = SIZE * SCALE


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def cubic(p0, p1, p2, p3, steps=40):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def build():
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Background rounded square (#0c0e13) filling the canvas.
    draw.rounded_rectangle((0, 0, W - 1, W - 1), radius=int(W * 0.28), fill=(12, 14, 19, 255))

    # Gradient tile inset 6/64 of the width.
    margin = round(W * 6 / 64)
    inner = (margin, margin, W - margin, W - margin)
    radius = round(W * 15 / 64)

    grad = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    gpx = grad.load()
    stops = [(0.0, (155, 139, 255)), (0.55, (117, 99, 234)), (1.0, (232, 121, 249))]
    for y in range(W):
        for x in range(W):
            t = (x + y) / (2 * (W - 1))
            if t <= 0.55:
                c = lerp(stops[0][1], stops[1][1], t / 0.55)
            else:
                c = lerp(stops[1][1], stops[2][1], (t - 0.55) / 0.45)
            gpx[x, y] = (*c, 255)
    mask = Image.new("L", (W, W), 0)
    ImageDraw.Draw(mask).rounded_rectangle(inner, radius=radius, fill=255)
    img.paste(grad, (0, 0), mask)

    # Sparkle path from the SVG (64-unit viewBox), centred at (32, 27).
    u = W / 64.0

    def s(x, y):
        return (x * u, y * u)

    star = []
    star += cubic(s(32, 14), s(33.6, 22.2), s(36.8, 25.4), s(45, 27))
    star += cubic(s(45, 27), s(36.8, 28.6), s(33.6, 31.8), s(32, 40))
    star += cubic(s(32, 40), s(30.4, 31.8), s(27.2, 28.6), s(19, 27))
    star += cubic(s(19, 27), s(27.2, 25.4), s(30.4, 22.2), s(32, 14))
    draw.polygon(star, fill=(255, 255, 255, 255))

    # Small dot at (45.5, 44.5), r = 4.
    cx, cy, r = 45.5 * u, 44.5 * u, 4 * u
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 255, 255, 230))

    out = img.resize((SIZE, SIZE), Image.LANCZOS)
    out.save(ASSETS / "icon.png")
    out.save(
        ASSETS / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("wrote", ASSETS / "icon.png", "and", ASSETS / "icon.ico")


if __name__ == "__main__":
    build()
