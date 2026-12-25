#!/usr/bin/env python3
"""Draw the catalog icon as a 64 px PNG: a globe outline over the travel-time
classes (MAP's own colour ramp, tools/palettes.py). Not a MAP logo. PNG,
because some STAC clients reject SVG icons.

    python tools/make_icon.py
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "catalog" / "_assets" / "icon.png"
S = 256  # drawn at 4x, saved at 64 px


def main() -> None:
    sys.path.insert(0, str(ROOT / "tools"))
    import palettes
    classes = palettes.classes("travel-time")
    bands = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(bands)
    h = S / len(classes)
    for i, c in enumerate(classes):
        d.rectangle([0, i * h, S, (i + 1) * h], fill=c["color"])
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=48, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(bands, (0, 0), mask)
    d = ImageDraw.Draw(img)
    c, r, w = S // 2, 84, 10
    ink = "#f4f4f4"
    d.ellipse([c - r, c - r, c + r, c + r], outline=ink, width=w)
    d.ellipse([c - r // 2, c - r, c + r // 2, c + r], outline=ink, width=w - 2)
    d.line([c - r, c, c + r, c], fill=ink, width=w - 2)
    d.line([c, c - r, c, c + r], fill=ink, width=w - 2)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.resize((64, 64), Image.LANCZOS).save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
