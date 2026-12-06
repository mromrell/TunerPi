#!/usr/bin/env python3
"""Build the animated Miami artwork the touch screens use.

Source paintings (home-bg.png, dash-bg.png) were generated with an image model
and live next to this script.  This turns them into small, ready-to-draw files
for the 480x320 SPI display so the Pi never resamples big images while driving:

    <out>/480x320/home-00.png .. home-NN.png   seamless looping animation
    <out>/480x320/dash.png                     darkened still for the gauges

Animation (pure Pillow, no numpy): neon / sun bloom that breathes, water and
wet-road shimmer.  Run at install time:  python3 make_art.py SRC_DIR OUT_DIR
"""
import math
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

W, H = 480, 320
FRAMES = 24
NAVY = (11, 2, 33)


def load(src, name):
    return Image.open(os.path.join(src, name)).convert('RGB').resize((W, H), Image.LANCZOS)


def vertical_fade(height, y0, y1, a0, a1):
    """L mask: alpha a0 at y0 easing to a1 at y1, 0 elsewhere."""
    m = Image.new('L', (W, height), 0)
    d = ImageDraw.Draw(m)
    for y in range(max(0, y0), min(height, y1)):
        t = (y - y0) / float(max(1, y1 - y0))
        d.line([(0, y), (W, y)], fill=int(255 * (a0 + (a1 - a0) * t)))
    return m


def build_home(src):
    base = load(src, 'home-bg.png')
    navy = Image.new('RGB', (W, H), NAVY)
    # darken top (title) and bottom (buttons) so overlay text stays readable
    base = Image.composite(navy, base, vertical_fade(H, 0, int(H * 0.42), 0.86, 0.0))
    base = Image.composite(navy, base, vertical_fade(H, int(H * 0.68), H, 0.0, 0.88))

    bright = base.point(lambda v: max(0, v - 140) * 2)           # only the glowing parts
    bloom = bright.filter(ImageFilter.GaussianBlur(4))
    left = Image.new('L', (W, H), 0)
    ImageDraw.Draw(left).rectangle([0, 0, int(W * 0.36), H], fill=255)
    left = left.filter(ImageFilter.GaussianBlur(18))
    bloom_l = Image.composite(bloom, Image.new('RGB', (W, H), 0), left)
    bloom_r = Image.composite(Image.new('RGB', (W, H), 0), bloom, left)

    out = []
    for k in range(FRAMES):
        ph = 2 * math.pi * k / FRAMES
        f = base.copy()
        pl = 0.30 + 0.30 * math.sin(ph)                  # hotel neon
        pr = 0.30 + 0.30 * math.sin(ph + 2.1)            # sun / sky
        f = ImageChops.add(f, bloom_l.point(lambda v, a=pl: int(v * a)))
        f = ImageChops.add(f, bloom_r.point(lambda v, a=pr: int(v * a)))
        # water (right of the car) and wet road: horizontal ripple, loops cleanly
        for y0, y1, x0, amp in ((int(H * 0.43), int(H * 0.58), int(W * 0.76), 1.9),
                                (int(H * 0.60), int(H * 0.76), 0, 1.2)):
            for y in range(y0, y1):
                shift = int(round(amp * math.sin(ph + y * 0.85)))
                if shift:
                    strip = f.crop((x0, y, W, y + 1))
                    f.paste(ImageChops.offset(strip, shift, 0), (x0, y))
        out.append(f)
    return out


def build_dash(src):
    img = load(src, 'dash-bg.png')
    return Image.blend(img, Image.new('RGB', (W, H), NAVY), 0.30)


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(sys.argv[2] if len(sys.argv) > 2 else '/opt/tunerpi/art', '%dx%d' % (W, H))
    os.makedirs(out, exist_ok=True)
    for old in os.listdir(out):
        if old.startswith('home-') or old == 'dash.png':
            os.remove(os.path.join(out, old))
    if os.path.exists(os.path.join(src, 'home-bg.png')):
        for i, fr in enumerate(build_home(src)):
            fr.save(os.path.join(out, 'home-%02d.png' % i), optimize=False)
    if os.path.exists(os.path.join(src, 'dash-bg.png')):
        build_dash(src).save(os.path.join(out, 'dash.png'))
    print('art written to', out)


if __name__ == '__main__':
    main()
