#!/usr/bin/env python3
"""Draws the Frost theme's wallpaper: soft glows of icy blue, violet and teal on deep navy, with a little grain so the
gradients don't band. Nothing sharp in it, so glass cards over it look frosted without blurring anything at run time.

    python3 tools/frost_wallpaper.py out.ppm   (then: sips -s format jpeg -z 1080 1920 out.ppm --out wallpaper.jpg)
"""
import math, random, sys

W, H = 960, 540
BASE = (9, 12, 24)
# x, y (0 to 1), radius (share of the width), color, strength
GLOWS = [
    (0.18, 0.22, 0.42, (58, 107, 255), 0.95),
    (0.78, 0.30, 0.36, (138, 92, 255), 0.85),
    (0.62, 0.92, 0.40, (41, 195, 217), 0.70),
    (0.08, 0.95, 0.30, (90, 70, 200), 0.55),
    (0.95, 0.85, 0.22, (255, 122, 168), 0.35),
    (0.45, 0.48, 0.20, (150, 190, 255), 0.30),
]

def main(out):
    random.seed(7)
    rows = []
    for y in range(H):
        row = bytearray()
        for x in range(W):
            r, g, b = BASE
            for gx, gy, gr, col, k in GLOWS:
                dx, dy = x / W - gx, (y - gy * H) / W
                f = k * math.exp(-(dx * dx + dy * dy) / (2 * (gr * .45) ** 2))
                r += (col[0] - r) * f * .85; g += (col[1] - g) * f * .85; b += (col[2] - b) * f * .85
            n = random.uniform(-1.6, 1.6)
            row += bytes(max(0, min(255, int(v + n))) for v in (r, g, b))
        rows.append(bytes(row))
    with open(out, "wb") as f:
        f.write(b"P6\n%d %d\n255\n" % (W, H))
        for row in rows: f.write(row)

if __name__ == "__main__":
    main(sys.argv[1])
