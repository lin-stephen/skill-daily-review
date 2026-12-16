#!/usr/bin/env python3
"""Render the plugin listing icon. Pure stdlib -- no Pillow, no ImageMagick.

The plugin directory wants a square PNG, 512-2048 px a side, under 2 MB.
SVG and WebP are rejected, and this machine has no SVG converter, so the
icon is drawn here directly and committed as a PNG.

Shapes are signed distance fields, so edges are antialiased analytically
(one smoothstep across a pixel) rather than by supersampling. That keeps
it to roughly one pass over each shape's bounding box -- a second or two
for 1024x1024, against a minute for brute-force SSAA in pure Python.

Design: a cream journal page on deep indigo, three written lines, and an
amber check. It has to survive being shown at 32 px in a list, so it is
four shapes, not a scene.

    python3 tools/make_icon.py                 # -> .claude-plugin/icon.png
    python3 tools/make_icon.py --size 512 --out /tmp/icon.png
"""

import argparse
import struct
import zlib
from pathlib import Path

# -- palette ---------------------------------------------------------------
INDIGO = (0x23, 0x2B, 0x3E)   # background
CREAM  = (0xF6, 0xF1, 0xE7)   # the page
SLATE  = (0xBF, 0xC8, 0xD6)   # written lines
AMBER  = (0xE9, 0xA1, 0x3B)   # the check
SHADOW = (0x16, 0x1C, 0x2A)   # page shadow, barely there


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


# -- signed distance fields ------------------------------------------------
def sd_rounded_rect(px, py, cx, cy, hw, hh, r):
    """Negative inside. (cx, cy) centre, (hw, hh) half-extent, r corner."""
    qx = abs(px - cx) - (hw - r)
    qy = abs(py - cy) - (hh - r)
    ax, ay = max(qx, 0.0), max(qy, 0.0)
    return (ax * ax + ay * ay) ** 0.5 + min(max(qx, qy), 0.0) - r


def sd_segment(px, py, ax, ay, bx, by, r):
    """Capsule: distance to the segment a-b, minus radius r."""
    vx, vy = px - ax, py - ay
    wx, wy = bx - ax, by - ay
    denom = wx * wx + wy * wy
    t = 0.0 if denom == 0 else clamp((vx * wx + vy * wy) / denom)
    dx, dy = vx - wx * t, vy - wy * t
    return (dx * dx + dy * dy) ** 0.5 - r


class Canvas:
    def __init__(self, size, bg):
        self.n = size
        self.buf = bytearray(bg * (size * size))

    def draw(self, sdf, colour, box, feather=1.0):
        """Composite `colour` wherever sdf < 0, antialiased over `feather` px.

        `box` is (x0, y0, x1, y1) in pixels; nothing outside it is touched,
        which is what keeps this fast enough to run in pure Python.
        """
        n = self.n
        x0 = max(0, int(box[0])); y0 = max(0, int(box[1]))
        x1 = min(n, int(box[2]) + 1); y1 = min(n, int(box[3]) + 1)
        cr, cg, cb = colour
        buf = self.buf
        half = feather * 0.5
        for y in range(y0, y1):
            py = y + 0.5
            row = y * n
            for x in range(x0, x1):
                d = sdf(x + 0.5, py)
                if d >= half:
                    continue
                a = 1.0 if d <= -half else clamp(0.5 - d / feather)
                if a <= 0.0:
                    continue
                i = (row + x) * 3
                if a >= 1.0:
                    buf[i] = cr; buf[i + 1] = cg; buf[i + 2] = cb
                else:
                    ia = 1.0 - a
                    buf[i]     = int(cr * a + buf[i] * ia + 0.5)
                    buf[i + 1] = int(cg * a + buf[i + 1] * ia + 0.5)
                    buf[i + 2] = int(cb * a + buf[i + 2] * ia + 0.5)

    def png(self):
        n = self.n
        raw = bytearray()
        for y in range(n):
            raw.append(0)                      # filter type 0: None
            raw += self.buf[y * n * 3:(y + 1) * n * 3]

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

        return (b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
                + chunk(b"IEND", b""))


def render(size):
    u = size / 100.0          # one design unit, so the art scales with size
    c = Canvas(size, INDIGO)

    # Page: centred, so the top and bottom margins match once the shadow
    # is accounted for.
    pcx, pcy = 50 * u, 49 * u
    phw, phh = 29 * u, 34 * u
    rad = 5 * u

    # A soft drop shadow, offset down. Wide feather, so it reads as depth
    # rather than as a second outline.
    c.draw(lambda x, y: sd_rounded_rect(x, y, pcx, pcy + 2.5 * u, phw, phh, rad),
           SHADOW,
           (pcx - phw - 4 * u, pcy - phh, pcx + phw + 4 * u, pcy + phh + 7 * u),
           feather=4 * u)

    c.draw(lambda x, y: sd_rounded_rect(x, y, pcx, pcy, phw, phh, rad),
           CREAM,
           (pcx - phw - 2, pcy - phh - 2, pcx + phw + 2, pcy + phh + 2))

    # Three written lines. Lengths differ so it reads as text, not as a
    # barcode; the shortest sits last, like the end of a paragraph.
    bar_h = 2.6 * u
    for i, (left, right) in enumerate(((28, 72), (28, 66), (28, 52))):
        y = (29 + i * 10) * u
        c.draw(lambda x, py, L=left * u, R=right * u, Y=y:
               sd_rounded_rect(x, py, (L + R) / 2, Y, (R - L) / 2,
                               bar_h / 2, bar_h / 2),
               SLATE,
               (left * u - 2, y - bar_h, right * u + 2, y + bar_h))

    # The check, low on the page: the day read back and signed off.
    t = 5.2 * u
    ax, ay = 33 * u, 68 * u
    bx, by = 44 * u, 78 * u
    dx, dy = 69 * u, 57 * u
    c.draw(lambda x, y: min(sd_segment(x, y, ax, ay, bx, by, t / 2),
                            sd_segment(x, y, bx, by, dx, dy, t / 2)),
           AMBER,
           (ax - t, dy - t, dx + t, by + t))
    return c


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", type=int, default=1024,
                    help="square edge in px, 512-2048 (default 1024)")
    ap.add_argument("--out", default=None,
                    help="output path (default .claude-plugin/icon.png)")
    args = ap.parse_args()

    if not 512 <= args.size <= 2048:
        raise SystemExit("--size must be between 512 and 2048")

    out = Path(args.out) if args.out else \
        Path(__file__).resolve().parent.parent / ".claude-plugin" / "icon.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    data = render(args.size).png()
    out.write_bytes(data)
    print("wrote %s  %dx%d  %.1f KB" % (out, args.size, args.size,
                                        len(data) / 1024.0))


if __name__ == "__main__":
    main()
