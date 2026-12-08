"""Ikon aplikasi web (PWA) digambar dengan Pillow saat pertama diminta, lalu disimpan di memori.

Dibuat lewat kode (bukan file PNG) agar repository cukup berisi file teks.
"""
from __future__ import annotations

import io
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

SOFT = (204, 227, 253, 255)
WHITE = (255, 255, 255, 255)
SIZES = {  # nama file -> (ukuran, maskable, sudut membulat)
    "icon-192.png": (192, False, True),
    "icon-512.png": (512, False, True),
    "icon-maskable-512.png": (512, True, False),
    "apple-touch-icon.png": (180, False, False),
}
FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf",
         "C:/Windows/Fonts/segoeuib.ttf", "DejaVuSans-Bold.ttf", "arialbd.ttf")


def _font(px: int):
    for f in FONTS:
        try:
            return ImageFont.truetype(f, px)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=px)   # Pillow >= 10.1
    except TypeError:
        return None


def _rgb(hexcolor: str) -> tuple[int, int, int, int]:
    h = hexcolor.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255


def draw(size: int, maskable: bool = False, rounded: bool = True, color: str = "#2370cd") -> Image.Image:
    bg = _rgb(color)
    S = size * 4  # digambar besar lalu diperkecil agar halus
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if rounded and not maskable:
        d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * .22), fill=bg)
    else:
        d.rectangle([0, 0, S, S], fill=bg)
    w = S * (.62 if maskable else .78)
    h = w * .72
    x0, y0 = (S - w) / 2, S * .5 - w * .36
    d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=int(w * .12), fill=WHITE)          # dompet
    px0, py0 = x0 + w * .58, y0 + h * .32
    d.rounded_rectangle([px0, py0, x0 + w * 1.04, py0 + h * .36], radius=int(w * .07), fill=SOFT)  # kantong
    r = h * .13
    d.ellipse([px0 + w * .08, py0 + h * .12, px0 + w * .08 + r, py0 + h * .12 + r], fill=bg)
    font = _font(int(w * .26))
    if font:
        d.text((x0 + w * .08, y0 + h * .5), "Rp", font=font, fill=bg, anchor="lm")
    return im.resize((size, size), Image.LANCZOS)


@lru_cache(maxsize=16)
def png(name: str, color: str = "#2370cd") -> bytes | None:
    spec = SIZES.get(name)
    if not spec:
        return None
    im = draw(*spec, color=color)
    if name == "apple-touch-icon.png":
        im = im.convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()
