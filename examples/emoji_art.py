"""Original 2-colour (ink + tape) emoji-style icons drawn with PIL vectors.

Each icon is drawn at 512 px on a white canvas (0 = ink, 255 = tape) and
downsampled to the target size with a threshold, so strokes stay solid.
Strokes are >= ~5 % of the icon size so they survive at 6 mm (~85 dots).
"""
from __future__ import annotations

import math

from PIL import Image, ImageDraw

S = 512
INK, TAPE = 0, 255


def _canvas():
    im = Image.new("L", (S, S), TAPE)
    return im, ImageDraw.Draw(im)


def robot():
    im, d = _canvas()
    d.line([(256, 40), (256, 110)], fill=INK, width=26)                     # antenna
    d.ellipse([222, 18, 290, 86], fill=INK)
    d.rounded_rectangle([70, 110, 442, 440], radius=70, fill=INK)           # head
    d.rectangle([30, 220, 80, 320], fill=INK); d.rectangle([432, 220, 482, 320], fill=INK)  # ears
    for cx in (176, 336):                                                   # eyes
        d.ellipse([cx - 58, 170, cx + 58, 286], fill=TAPE)
        d.ellipse([cx - 26, 206, cx + 26, 258], fill=INK)
    d.rounded_rectangle([150, 330, 362, 400], radius=20, fill=TAPE)         # mouth grill
    for x in (203, 256, 309):
        d.line([(x, 330), (x, 400)], fill=INK, width=18)
    return im


def rocket():
    im, d = _canvas()
    d.polygon([(256, 20), (360, 170), (360, 380), (152, 380), (152, 170)], fill=INK)  # body
    d.pieslice([152, 20, 360, 320], 180, 360, fill=INK)
    d.ellipse([196, 150, 316, 270], fill=TAPE)                               # window
    d.ellipse([224, 178, 288, 242], fill=INK)
    d.polygon([(152, 270), (70, 400), (152, 380)], fill=INK)                 # fins
    d.polygon([(360, 270), (442, 400), (360, 380)], fill=INK)
    d.polygon([(190, 396), (322, 396), (256, 500)], fill=INK)                # flame
    d.polygon([(220, 396), (292, 396), (256, 455)], fill=TAPE)
    return im


def mug():
    im, d = _canvas()
    d.rounded_rectangle([70, 200, 360, 470], radius=40, fill=INK)            # cup
    d.ellipse([320, 250, 470, 410], fill=INK)                                # handle
    d.ellipse([356, 286, 434, 374], fill=TAPE)
    d.rectangle([300, 286, 356, 374], fill=INK)
    # heart on the cup
    d.ellipse([140, 270, 220, 350], fill=TAPE); d.ellipse([210, 270, 290, 350], fill=TAPE)
    d.polygon([(144, 322), (286, 322), (215, 410)], fill=TAPE)
    # steam: three wavy strokes
    for x0 in (130, 215, 300):
        pts = [(x0 + 22 * math.sin(t / 20), 175 - t) for t in range(0, 150, 6)]
        d.line(pts, fill=INK, width=24, joint="curve")
    return im


def cat():
    im, d = _canvas()
    d.polygon([(70, 60), (210, 170), (90, 250)], fill=INK)                   # ears
    d.polygon([(442, 60), (302, 170), (422, 250)], fill=INK)
    d.ellipse([60, 130, 452, 480], fill=INK)                                 # head
    for cx in (180, 332):                                                    # eyes
        d.ellipse([cx - 50, 230, cx + 50, 320], fill=TAPE)
        d.ellipse([cx - 14, 238, cx + 14, 312], fill=INK)
    d.polygon([(230, 345), (282, 345), (256, 375)], fill=TAPE)               # nose
    d.line([(256, 375), (256, 400)], fill=TAPE, width=12)
    d.arc([206, 370, 258, 425], 20, 160, fill=TAPE, width=12)                # mouth
    d.arc([254, 370, 306, 425], 20, 160, fill=TAPE, width=12)
    for y, dy in ((360, -18), (395, 0)):                                     # whiskers
        d.line([(80, y + dy), (190, y)], fill=TAPE, width=10)
        d.line([(432, y + dy), (322, y)], fill=TAPE, width=10)
    return im


def cactus():
    im, d = _canvas()
    d.rounded_rectangle([206, 40, 306, 400], radius=50, fill=INK)            # trunk
    d.rounded_rectangle([90, 150, 160, 290], radius=35, fill=INK)            # left arm
    d.rounded_rectangle([90, 240, 230, 300], radius=30, fill=INK)
    d.rounded_rectangle([352, 100, 422, 240], radius=35, fill=INK)           # right arm
    d.rounded_rectangle([282, 190, 422, 250], radius=30, fill=INK)
    for x, y in ((236, 110), (276, 170), (236, 230), (276, 300)):            # spine dots
        d.ellipse([x - 9, y - 9, x + 9, y + 9], fill=TAPE)
    d.polygon([(130, 390), (382, 390), (350, 500), (162, 500)], fill=INK)    # pot
    d.rectangle([115, 370, 397, 415], fill=INK)
    d.line([(150, 440), (362, 440)], fill=TAPE, width=10)
    return im


ICONS = {"robot": robot, "rocket": rocket, "mug": mug, "cat": cat, "cactus": cactus}


def to_size(im: Image.Image, px: int) -> Image.Image:
    """Downsample to px x px, threshold to 1-bit (ink = 1)."""
    small = im.resize((px, px), Image.LANCZOS)
    return small.point(lambda v: 255 if v < 140 else 0).convert("1")
