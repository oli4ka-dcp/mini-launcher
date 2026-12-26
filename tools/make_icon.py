"""Иконка Мини-Лаунчера: пиксельный изометрический блок травы без фона и букв."""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "web" / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)

# Логическая сетка 32×32, затем увеличение NEAREST до 256×256 — честные пиксели.
G = 32
img = Image.new("RGBA", (G, G), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# Вершины изометрического куба
T = (16, 2)
R = (30, 10)
B = (16, 18)
L = (2, 10)
BL = (2, 24)
BR = (30, 24)
BOT = (16, 31)

OUTLINE = (20, 28, 21, 255)

# Грани
top = [T, R, B, L]
left = [L, B, BOT, BL]
right = [B, R, BR, BOT]

d.polygon(top, fill=(155, 229, 100, 255))
d.polygon(left, fill=(123, 102, 73, 255))
d.polygon(right, fill=(94, 76, 55, 255))

# Трава на боковых гранях (ступенчатая кромка)
grass_left = [(2, 10), (16, 18), (16, 22), (14, 22), (14, 21), (11, 21), (11, 22), (8, 22), (8, 21), (5, 21), (5, 22), (2, 22)]
grass_right = [(16, 18), (30, 10), (30, 22), (27, 22), (27, 21), (24, 21), (24, 22), (21, 22), (21, 21), (18, 21), (18, 22), (16, 22)]
d.polygon(grass_left, fill=(112, 196, 78, 255))
d.polygon(grass_right, fill=(84, 158, 62, 255))

# Пиксельные пятна на траве и земле
def px(rect, color):
    d.rectangle(rect, fill=color)

# Верхняя грань: светлые и тёмные пиксели
px((15, 7, 18, 9), (190, 246, 150, 255))
px((21, 11, 24, 12), (190, 246, 150, 255))
px((8, 10, 11, 12), (173, 239, 126, 255))
px((14, 13, 17, 15), (132, 207, 84, 255))
px((20, 9, 22, 10), (132, 207, 84, 255))
px((11, 8, 12, 9), (132, 207, 84, 255))
px((22, 13, 25, 14), (134, 209, 86, 255))
px((13, 11, 16, 12), (181, 242, 137, 255))

# Левая грань: земля
px((5, 24, 7, 25), (105, 85, 61, 255))
px((10, 25, 13, 27), (138, 112, 80, 255))
px((4, 19, 5, 20), (138, 112, 80, 255))
px((12, 21, 14, 22), (96, 78, 56, 255))
px((7, 21, 9, 22), (132, 107, 76, 255))

# Правая грань: земля (темнее)
px((22, 23, 24, 24), (82, 66, 48, 255))
px((18, 25, 21, 27), (112, 90, 65, 255))
px((26, 18, 28, 20), (112, 90, 65, 255))
px((21, 20, 23, 21), (78, 62, 45, 255))
px((25, 21, 27, 22), (106, 85, 61, 255))

# Блики на кромке травы
px((15, 19, 18, 20), (132, 216, 92, 255))
px((3, 12, 5, 13), (128, 212, 90, 255))
px((25, 13, 27, 14), (96, 172, 70, 255))

# Контур куба
d.line([T, R, BR, BOT, BL, L, T], fill=OUTLINE, width=1)
d.line([L, B, R], fill=OUTLINE, width=1)
d.line([B, BOT], fill=OUTLINE, width=1)
# Внутренние рёбра
d.line([(2, 22), (16, 30)], fill=OUTLINE, width=1)
d.line([(30, 22), (16, 30)], fill=OUTLINE, width=1)

# Лёгкая пиксельная тень-подложка снизу
shadow = Image.new("RGBA", (G, G), (0, 0, 0, 0))
ImageDraw.Draw(shadow).rectangle([7, 29, 25, 31], fill=(0, 0, 0, 55))
img = Image.alpha_composite(shadow, img)

big = img.resize((256, 256), Image.NEAREST)
big.save(ASSETS / "icon.png")
ico_sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
big.save(ASSETS / "icon.ico", format="ICO", sizes=ico_sizes)
big.resize((180, 180), Image.NEAREST).save(ASSETS / "icon-180.png")
big.resize((128, 128), Image.NEAREST).save(ASSETS / "icon-128.png")
print("new block icon saved")
