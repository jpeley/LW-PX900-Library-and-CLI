"""Five original emoji-style icons, drawn in code, for printing in one colour.

The printer has one ink, so an icon is two colours: ink and the tape itself.
Each icon is a function that draws on a 512 x 512 canvas using simple shapes
(rectangles, ellipses, polygons, lines). Shapes in INK print; shapes in TAPE
cut holes back out of ink drawn earlier (eyes, windows, whiskers).

to_size() then shrinks the drawing to the size you want to print and turns it
into a pure black-and-white image. Strokes are kept at roughly 5 % of the icon
size or more, so details survive even at 6 mm (about 85 dots).

These are original drawings, not copies of any emoji set. Printed results:
test label T27 on 21 mm tube (see examples/icons_on_tube.py).
"""
from __future__ import annotations

import math

from PIL import Image, ImageDraw

S = 512                 # drawing canvas size in pixels
INK, TAPE = 0, 255      # greyscale values: 0 = black ink, 255 = bare tape


def _canvas():
    """A fresh blank (all-tape) canvas and a drawing handle for it."""
    im = Image.new("L", (S, S), TAPE)
    return im, ImageDraw.Draw(im)


def robot():
    im, d = _canvas()
    d.line([(256, 40), (256, 110)], fill=INK, width=26)                     # antenna stalk
    d.ellipse([222, 18, 290, 86], fill=INK)                                 # antenna ball
    d.rounded_rectangle([70, 110, 442, 440], radius=70, fill=INK)           # head
    d.rectangle([30, 220, 80, 320], fill=INK)                               # left ear
    d.rectangle([432, 220, 482, 320], fill=INK)                             # right ear
    for cx in (176, 336):                                                   # eyes: white ring
        d.ellipse([cx - 58, 170, cx + 58, 286], fill=TAPE)                  #   with a black
        d.ellipse([cx - 26, 206, cx + 26, 258], fill=INK)                   #   pupil
    d.rounded_rectangle([150, 330, 362, 400], radius=20, fill=TAPE)         # mouth grille
    for x in (203, 256, 309):                                               #   divided by
        d.line([(x, 330), (x, 400)], fill=INK, width=18)                    #   three bars
    return im


def rocket():
    im, d = _canvas()
    d.polygon([(256, 20), (360, 170), (360, 380), (152, 380), (152, 170)], fill=INK)  # body
    d.pieslice([152, 20, 360, 320], 180, 360, fill=INK)                      # rounded nose
    d.ellipse([196, 150, 316, 270], fill=TAPE)                               # window ring
    d.ellipse([224, 178, 288, 242], fill=INK)
    d.polygon([(152, 270), (70, 400), (152, 380)], fill=INK)                 # left fin
    d.polygon([(360, 270), (442, 400), (360, 380)], fill=INK)                # right fin
    d.polygon([(190, 396), (322, 396), (256, 500)], fill=INK)                # flame...
    d.polygon([(220, 396), (292, 396), (256, 455)], fill=TAPE)               # ...hollow inside
    return im


def mug():
    im, d = _canvas()
    d.rounded_rectangle([70, 200, 360, 470], radius=40, fill=INK)            # cup
    d.ellipse([320, 250, 470, 410], fill=INK)                                # handle (a ring:
    d.ellipse([356, 286, 434, 374], fill=TAPE)                               #  black disc with
    d.rectangle([300, 286, 356, 374], fill=INK)                              #  a hole, joined)
    # A white heart on the cup: two circles and a triangle.
    d.ellipse([140, 270, 220, 350], fill=TAPE)
    d.ellipse([210, 270, 290, 350], fill=TAPE)
    d.polygon([(144, 322), (286, 322), (215, 410)], fill=TAPE)
    # Steam: three wavy lines following a sine curve upwards.
    for x0 in (130, 215, 300):
        pts = [(x0 + 22 * math.sin(t / 20), 175 - t) for t in range(0, 150, 6)]
        d.line(pts, fill=INK, width=24, joint="curve")
    return im


def cat():
    im, d = _canvas()
    d.polygon([(70, 60), (210, 170), (90, 250)], fill=INK)                   # left ear
    d.polygon([(442, 60), (302, 170), (422, 250)], fill=INK)                 # right ear
    d.ellipse([60, 130, 452, 480], fill=INK)                                 # head
    for cx in (180, 332):                                                    # eyes with
        d.ellipse([cx - 50, 230, cx + 50, 320], fill=TAPE)                   #  slit pupils
        d.ellipse([cx - 14, 238, cx + 14, 312], fill=INK)
    d.polygon([(230, 345), (282, 345), (256, 375)], fill=TAPE)               # nose
    d.line([(256, 375), (256, 400)], fill=TAPE, width=12)
    d.arc([206, 370, 258, 425], 20, 160, fill=TAPE, width=12)                # mouth, two arcs
    d.arc([254, 370, 306, 425], 20, 160, fill=TAPE, width=12)
    for y, dy in ((360, -18), (395, 0)):                                     # whiskers (white,
        d.line([(80, y + dy), (190, y)], fill=TAPE, width=10)                #  the finest
        d.line([(432, y + dy), (322, y)], fill=TAPE, width=10)               #  detail here)
    return im


def cactus():
    im, d = _canvas()
    d.rounded_rectangle([206, 40, 306, 400], radius=50, fill=INK)            # trunk
    d.rounded_rectangle([90, 150, 160, 290], radius=35, fill=INK)            # left arm, upright
    d.rounded_rectangle([90, 240, 230, 300], radius=30, fill=INK)            #   and its elbow
    d.rounded_rectangle([352, 100, 422, 240], radius=35, fill=INK)           # right arm, upright
    d.rounded_rectangle([282, 190, 422, 250], radius=30, fill=INK)           #   and its elbow
    for x, y in ((236, 110), (276, 170), (236, 230), (276, 300)):            # white spine dots
        d.ellipse([x - 9, y - 9, x + 9, y + 9], fill=TAPE)
    d.polygon([(130, 390), (382, 390), (350, 500), (162, 500)], fill=INK)    # pot
    d.rectangle([115, 370, 397, 415], fill=INK)                              # pot rim
    d.line([(150, 440), (362, 440)], fill=TAPE, width=10)                    # stripe on the pot
    return im


# Name -> drawing function, so callers can pick icons by name.
ICONS = {"robot": robot, "rocket": rocket, "mug": mug, "cat": cat, "cactus": cactus}


def to_size(im: Image.Image, px: int) -> Image.Image:
    """Shrink an icon to px x px and convert it to the printer's 1-bit format.

    LANCZOS resampling gives smooth grey edges; anything darker than 140 then
    becomes ink. The output uses the label convention: 1 = ink, 0 = tape.
    """
    small = im.resize((px, px), Image.LANCZOS)
    return small.point(lambda v: 255 if v < 140 else 0).convert("1")
