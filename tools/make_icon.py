"""Draw the Day & Night Lighting icon: a light bulb, half night (moon), half day (sun)."""
# Usage: python tools/make_icon.py custom_components/day_night_lighting/brand   (needs Pillow)
import math
import sys

from PIL import Image, ImageDraw

S = 2048  # supersampled canvas
out_dir = sys.argv[1]


def sc(v):  # design coordinates are on a 1024 grid
    return int(v * S / 1024)


# Bulb mask: globe + tapered neck
mask = Image.new("L", (S, S), 0)
m = ImageDraw.Draw(mask)
m.ellipse([sc(162), sc(40), sc(862), sc(740)], fill=255)
m.polygon([(sc(300), sc(600)), (sc(724), sc(600)), (sc(650), sc(790)), (sc(374), sc(790))], fill=255)

# Night (left, deep blue) | day (right, amber) with a soft diagonal seam
night_a, night_b = (24, 36, 92), (88, 60, 170)
day_a, day_b = (255, 196, 40), (255, 128, 24)
grad = Image.new("RGB", (S, S))
px = grad.load()
for y in range(S):
    for x in range(S):
        seam = (x - S / 2) + (y - S / 2) * 0.35
        if seam < -S * 0.01:
            k = y / S
            px[x, y] = tuple(int(night_a[i] + (night_b[i] - night_a[i]) * k) for i in range(3))
        else:
            k = y / S
            px[x, y] = tuple(int(day_a[i] + (day_b[i] - day_a[i]) * k) for i in range(3))

icon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
icon.paste(grad, (0, 0), mask)
d = ImageDraw.Draw(icon)
white = (255, 255, 255, 255)

# Crescent moon (left)
moon = Image.new("L", (S, S), 0)
mm = ImageDraw.Draw(moon)
mm.ellipse([sc(240), sc(250), sc(480), sc(490)], fill=255)
mm.ellipse([sc(310), sc(215), sc(530), sc(435)], fill=0)
icon.paste(Image.new("RGBA", (S, S), (255, 244, 214, 255)), (0, 0), moon)
for cx, cy, r in ((420, 560, 16), (300, 160 + 380, 10), (470, 200, 12)):
    d.ellipse([sc(cx - r), sc(cy - r), sc(cx + r), sc(cy + r)], fill=(255, 244, 214, 255))

# Sun (right)
cx, cy = 650, 360
d.ellipse([sc(cx - 85), sc(cy - 85), sc(cx + 85), sc(cy + 85)], fill=white)
for i in range(8):
    a = i * math.pi / 4
    x1, y1 = cx + math.cos(a) * 115, cy + math.sin(a) * 115
    x2, y2 = cx + math.cos(a) * 160, cy + math.sin(a) * 160
    d.line([(sc(x1), sc(y1)), (sc(x2), sc(y2))], fill=white, width=sc(30))
    for x, y in ((x1, y1), (x2, y2)):
        d.ellipse([sc(x - 15), sc(y - 15), sc(x + 15), sc(y + 15)], fill=white)

# Screw base
base = (70, 82, 104, 255)
for i, y in enumerate((810, 870, 930)):
    w = 150 - i * 12
    d.rounded_rectangle([sc(512 - w), sc(y), sc(512 + w), sc(y + 46)], radius=sc(23), fill=base)
d.ellipse([sc(452), sc(950), sc(572), sc(1010)], fill=base)

for size, name in ((256, "icon.png"), (512, "icon@2x.png")):
    icon.resize((size, size), Image.LANCZOS).save(f"{out_dir}/{name}", optimize=True)
print("ok")
