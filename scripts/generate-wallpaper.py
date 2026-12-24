#!/usr/bin/env python3
"""Procedurally paint the 'liquid glass' wallpapers: soft, blurred, translucent
colour blobs over a deep gradient background -- the glassmorphism look used
throughout the Liquid OS theme. Regenerated on every build so the desktop,
GRUB background, and Plymouth splash all share the same artwork.

    generate-wallpaper.py out.png                       the default wallpaper
    generate-wallpaper.py --palette reef --seed 3 out.png
    generate-wallpaper.py --all <chroot folder>         every palette, plus the
                                                        list GNOME Settings reads
"""
import argparse
import random
import re
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageFilter

SIZE = (3840, 2160)
SEED = 7

# name: (gradient top, gradient bottom, blob colours)
PALETTES = {
    "liquid": (
        (10, 12, 26),
        (28, 16, 48),
        [
            (120, 170, 255, 130),
            (255, 140, 200, 110),
            (140, 255, 220, 100),
            (200, 150, 255, 120),
            (255, 200, 140, 90),
        ],
    ),
    "reef": (
        (4, 20, 34),
        (6, 52, 62),
        [(70, 220, 210, 120), (90, 160, 255, 120), (180, 255, 200, 90), (255, 170, 150, 80)],
    ),
    "ember": (
        (26, 10, 18),
        (58, 20, 26),
        [(255, 130, 90, 120), (255, 200, 110, 100), (255, 110, 160, 110), (190, 120, 255, 90)],
    ),
    "dawn": (
        (196, 206, 240),
        (250, 222, 226),
        [(255, 255, 255, 150), (150, 190, 255, 120), (255, 180, 205, 120), (190, 240, 225, 120)],
    ),
}
DEFAULT = "liquid"
BACKGROUNDS = "usr/share/backgrounds/liquidos"
PROPERTIES = "usr/share/gnome-background-properties/liquidos.xml"


def lerp(a, b, t):
    return a + (b - a) * t


def make_gradient_background(size, top, bottom):
    width, height = size
    column = Image.new("RGB", (1, height))
    for y in range(height):
        t = y / max(1, height - 1)
        column.putpixel((0, y), tuple(int(lerp(top[i], bottom[i], t)) for i in range(3)))
    return column.resize(size, Image.BILINEAR).convert("RGBA")


def add_blob(layer, cx, cy, r, color, around=(0, 0, 0)):
    # Give the circle generous transparent padding before blurring it, so the
    # blur has room to feather off into nothing instead of flattening into a
    # uniform-alpha square the moment the blur radius approaches the canvas
    # size.
    canvas = max(1, int(r * 2.6))
    margin = canvas * 0.32
    blob = Image.new("RGBA", (canvas, canvas), (*around, 0))
    draw = ImageDraw.Draw(blob)
    draw.ellipse((margin, margin, canvas - margin, canvas - margin), fill=color)
    blob = blob.filter(ImageFilter.GaussianBlur(r * 0.22))
    # Pillow before 11 refuses a negative destination, which a blob near the top or left
    # edge has. Paste on a layer of the same size instead: paste() crops.
    placed = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    placed.paste(blob, (int(cx - canvas / 2), int(cy - canvas / 2)))
    layer.alpha_composite(placed)


def paint(palette=DEFAULT, seed=SEED, size=SIZE):
    top, bottom, blob_colors = PALETTES[palette]
    width, height = size
    rng = random.Random(seed)
    background = make_gradient_background(size, top, bottom)
    blobs = Image.new("RGBA", size, (0, 0, 0, 0))

    for _ in range(9):
        color = rng.choice(blob_colors)
        radius = rng.randint(int(width * 0.12), int(width * 0.22))
        cx = rng.randint(0, width)
        cy = rng.randint(0, height)
        # Blurring towards transparent black leaves a dark ring, which is dirty
        # on a light background. The original keeps it: it is the look in the
        # screenshots, and nearly invisible on that gradient.
        around = (0, 0, 0) if palette == DEFAULT else color[:3]
        add_blob(blobs, cx, cy, radius, color, around)

    combined = Image.alpha_composite(background, blobs)
    # The softening is 2px on the 4K original; keep it in step with the size.
    return combined.filter(ImageFilter.GaussianBlur(2 * width / SIZE[0])).convert("RGB")


def filename(palette):
    # dconf, GRUB and Plymouth all point at wallpaper.png.
    return "wallpaper.png" if palette == DEFAULT else f"wallpaper-{palette}.png"


def properties_xml(palettes=PALETTES):
    """The list GNOME Settings > Appearance builds its background picker from."""
    entries = "".join(
        f"""  <wallpaper deleted="false">
    <name>Liquid OS {escape(name.title())}</name>
    <filename>/{BACKGROUNDS}/{filename(name)}</filename>
    <filename-dark>/{BACKGROUNDS}/{filename(name)}</filename-dark>
    <options>zoom</options>
    <shade_type>solid</shade_type>
    <pcolor>#{bytes(palettes[name][0]).hex()}</pcolor>
    <scolor>#{bytes(palettes[name][1]).hex()}</scolor>
  </wallpaper>
"""
        for name in palettes
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE wallpapers SYSTEM "gnome-wp-list.dtd">\n'
        f"<wallpapers>\n{entries}</wallpapers>\n"
    )


def parse_size(text):
    match = re.fullmatch(r"(\d{2,5})x(\d{2,5})", text)
    if not match:
        raise argparse.ArgumentTypeError("use WIDTHxHEIGHT, for example 1920x1080")
    return int(match[1]), int(match[2])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Paint the Liquid OS wallpapers.")
    parser.add_argument("out", nargs="?", default="wallpaper.png",
                        help="picture to write, or the chroot folder with --all")
    parser.add_argument("--palette", choices=PALETTES, default=DEFAULT)
    parser.add_argument("--seed", type=int, default=SEED, help="another number, another layout")
    parser.add_argument("--size", type=parse_size, default=SIZE, metavar="WxH")
    parser.add_argument("--all", action="store_true",
                        help="every palette, and the list GNOME Settings reads")
    args = parser.parse_args(argv)

    if not args.all:
        paint(args.palette, args.seed, args.size).save(args.out, "PNG")
        print(f"wrote {args.out}")
        return

    root = Path(args.out)
    folder = root / BACKGROUNDS
    folder.mkdir(parents=True, exist_ok=True)
    for name in PALETTES:
        paint(name, args.seed, args.size).save(folder / filename(name), "PNG")
        print(f"wrote {folder / filename(name)}")
    listing = root / PROPERTIES
    listing.parent.mkdir(parents=True, exist_ok=True)
    listing.write_text(properties_xml(), encoding="utf-8")
    print(f"wrote {listing}")


if __name__ == "__main__":
    main()
