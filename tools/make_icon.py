#!/usr/bin/env python3
"""Render the NexaResource IDE app icon — v3.1 "glass mono" identity.

Matches the design language of the WebView UI: near-black rounded tile,
soft inner light, white hexagon "N" mark with a faint facet lattice —
no cyan/violet (that was the retired Qt-era identity).

Outputs:
  assets/icon.png      512×512 (README, preview)
  gui/web/icon.png     256×256 (favicon)
  assets/icon.ico      16..256 multi-size (exe + installer)
"""
import math
import os

from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 1024  # master canvas


def rounded_rect_mask(size, radius):
    m = Image.new('L', (size, size), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def hex_points(cx, cy, r, rot=-math.pi / 2):
    return [(cx + r * math.cos(rot + i * math.tau / 6),
             cy + r * math.sin(rot + i * math.tau / 6)) for i in range(6)]


def main():
    img = Image.new('RGBA', (S, S), (0, 0, 0, 0))

    # ── tile: vertical near-black gradient with a faint cool lift at top ──
    grad = Image.new('RGB', (1, S))
    for y in range(S):
        t = y / (S - 1)
        # #2b2b2e → #17171a (30%) → #08080a
        if t < 0.34:
            k = t / 0.34
            c = tuple(round(a + (b - a) * k) for a, b in zip((43, 43, 46), (23, 23, 26)))
        else:
            k = (t - 0.34) / 0.66
            c = tuple(round(a + (b - a) * k) for a, b in zip((23, 23, 26), (8, 8, 10)))
        grad.putpixel((0, y), c)
    tile = grad.resize((S, S)).convert('RGBA')

    mask = rounded_rect_mask(S, int(S * 0.235))
    img.paste(tile, (0, 0), mask)

    # ── soft radial glow behind the mark (white, low alpha) ──
    glow = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([S * 0.14, S * 0.14, S * 0.86, S * 0.86], fill=(255, 255, 255, 26))
    glow = glow.filter(ImageFilter.GaussianBlur(S * 0.09))
    img.alpha_composite(Image.composite(glow, Image.new('RGBA', (S, S), (0, 0, 0, 0)), mask))

    # ── 1px inner stroke (top light, bottom shade) ──
    stroke = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stroke)
    sd.rounded_rectangle([S * 0.012, S * 0.012, S * 0.988, S * 0.988],
                         radius=int(S * 0.225), outline=(255, 255, 255, 46),
                         width=int(S * 0.008))
    img.alpha_composite(stroke)

    # ── hexagon "N" mark (mirrors the titlebar SVG) ──
    cx = cy = S / 2
    r_outer = S * 0.30
    rr = hex_points(cx, cy, r_outer)

    # glow pass
    mark_glow = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    mg = ImageDraw.Draw(mark_glow)
    glow_draw_needed = True
    w_out = int(S * 0.035)
    mg.polygon(rr, outline=(255, 255, 255, 210), width=w_out)
    mark_glow = mark_glow.filter(ImageFilter.GaussianBlur(S * 0.022))
    img.alpha_composite(mark_glow)

    # crisp pass
    mark = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    md = ImageDraw.Draw(mark)
    md.polygon(rr + [rr[0]], outline=(255, 255, 255, 255), width=int(S * 0.030))

    # facet lattice at lower alpha
    def line(p1, p2, alpha, width):
        md.line([p1, p2], fill=(255, 255, 255, alpha), width=width)

    top = (cx, cy - r_outer)
    bottom = (cx, cy + r_outer)
    left_hi = (cx - r_outer * math.cos(math.pi / 6), cy - r_outer * 0.5)
    right_hi = (cx + r_outer * math.cos(math.pi / 6), cy - r_outer * 0.5)
    left_lo = (cx - r_outer * math.cos(math.pi / 6), cy + r_outer * 0.5)
    right_lo = (cx + r_outer * math.cos(math.pi / 6), cy + r_outer * 0.5)
    lw = int(S * 0.013)
    line(top, bottom, 175, lw)
    line(left_hi, right_lo, 105, lw)
    line(right_hi, left_lo, 105, lw)
    img.alpha_composite(mark)

    # ── export ──
    png512 = img.resize((512, 512), Image.LANCZOS)
    png512.save(os.path.join(ROOT, 'assets', 'icon.png'))
    img.resize((256, 256), Image.LANCZOS).save(os.path.join(ROOT, 'gui', 'web', 'icon.png'))

    sizes = [256, 128, 64, 48, 32, 24, 16]
    ico_images = [img.resize((n, n), Image.LANCZOS) for n in sizes]
    ico_images[0].save(os.path.join(ROOT, 'assets', 'icon.ico'), format='ICO',
                       sizes=[(n, n) for n in sizes], append_images=ico_images[1:])
    print('icon.png / gui/web/icon.png / icon.ico written')


if __name__ == '__main__':
    main()
