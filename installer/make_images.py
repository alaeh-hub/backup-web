"""Draws the installer's wizard images (black + yellow, from app.ico) into installer/assets/*.bmp.

Run from anywhere:  python installer/make_images.py      (needs Pillow; only needed when the artwork changes,
the generated .bmp files are committed so the build itself does not depend on this script).
"""
import os
import sys
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "assets")
YELLOW = (255, 200, 0)
BLACK = (0, 0, 0)            # the app's paper: pure black
INK = (249, 249, 249)
SS = 4  # supersampling factor for smooth edges


def font(name_options, size):
    for n in name_options:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


BOLD = ["segoeuib.ttf", "arialbd.ttf"]
REG = ["segoeui.ttf", "arial.ttf"]


def logo(px):
    im = Image.open(os.path.join(HERE, "app.ico"))
    im.size = max(im.info["sizes"])
    return im.convert("RGBA").resize((px, px), Image.LANCZOS)


def centered(draw, y, text, f, fill, w):
    box = draw.textbbox((0, 0), text, font=f)
    draw.text(((w - (box[2] - box[0])) / 2 - box[0], y), text, font=f, fill=fill)


def side(w, h):
    """The tall image on the welcome and finish pages: the logo on black, the product name under it, one yellow rule."""
    W, H = w * SS, h * SS
    im = Image.new("RGB", (W, H), BLACK)
    d = ImageDraw.Draw(im)
    size = int(W * 0.62)
    lg = logo(size)
    top = int(H * 0.30) - size // 2
    im.paste(lg, ((W - size) // 2, top), lg)
    y = top + size + int(W * 0.12)
    centered(d, y, "File Backup", font(BOLD, int(W * 0.14)), INK, W)
    rule_y = y + int(W * 0.22)
    d.rectangle(((W - int(W * 0.18)) // 2, rule_y, (W + int(W * 0.18)) // 2, rule_y + SS * 3), fill=YELLOW)
    centered(d, rule_y + int(W * 0.09), "Ala Eh! Food Products", font(REG, int(W * 0.075)), YELLOW, W)
    return im.resize((w, h), Image.LANCZOS)


def small(px):
    """The logo in the top corner of the inner pages, on the same black as the wizard."""
    W = px * SS
    im = Image.new("RGB", (W, W), BLACK)
    lg = logo(int(W * 0.86))
    im.paste(lg, (int(W * 0.07), int(W * 0.07)), lg)
    return im.resize((px, px), Image.LANCZOS)


def main():
    os.makedirs(OUT, exist_ok=True)
    for scale, tag in ((1.0, ""), (1.25, "-125"), (1.5, "-150"), (2.0, "-200")):
        side(round(164 * scale), round(314 * scale)).save(os.path.join(OUT, f"side{tag}.bmp"))
        small(round(55 * scale)).save(os.path.join(OUT, f"small{tag}.bmp"))
    print("wrote", sorted(os.listdir(OUT)))


if __name__ == "__main__":
    sys.exit(main())
