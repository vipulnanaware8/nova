"""Generate Nova's app icons and Play Store graphics (the glowing orb).

Usage: .venv\\Scripts\\python tools\\make_icons.py
Writes mobile/assets/*.png and store/graphics/*.png.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "mobile" / "assets"
GRAPHICS = ROOT / "store" / "graphics"

BG = (20, 20, 31)
CYAN = (34, 211, 238)
VIOLET = (124, 92, 255)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def orb(size: int, glow: bool = True) -> Image.Image:
    """Radial-gradient orb with a soft glow on a transparent canvas."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    c = size / 2
    r = size * 0.30
    if glow:
        halo = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(halo)
        d.ellipse([c - r * 1.45, c - r * 1.45, c + r * 1.45, c + r * 1.45], fill=CYAN + (110,))
        img = Image.alpha_composite(img, halo.filter(ImageFilter.GaussianBlur(size * 0.07)))
    core = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = core.load()
    hx, hy = c - r * 0.35, c - r * 0.35  # highlight
    for y in range(int(c - r) - 1, int(c + r) + 2):
        for x in range(int(c - r) - 1, int(c + r) + 2):
            if (x - c) ** 2 + (y - c) ** 2 > r * r:
                continue
            t = min(1.0, math.hypot(x - hx, y - hy) / (r * 1.6))
            col = lerp((255, 255, 255), CYAN, min(1, t / 0.3)) if t < 0.3 else lerp(CYAN, VIOLET, (t - 0.3) / 0.7)
            px[x, y] = col + (255,)
    return Image.alpha_composite(img, core)


def flat_orb(size: int, color=(255, 255, 255, 255)) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    r = size * 0.30
    c = size / 2
    ImageDraw.Draw(img).ellipse([c - r, c - r, c + r, c + r], fill=color)
    return img


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    GRAPHICS.mkdir(parents=True, exist_ok=True)

    full = Image.new("RGBA", (1024, 1024), BG + (255,))
    full = Image.alpha_composite(full, orb(1024).resize((1024, 1024)))
    full.convert("RGB").save(ASSETS / "icon.png")

    # Adaptive icon: foreground must sit inside the central 66% safe zone
    fg = orb(1024)
    fg = fg.resize((int(1024 * 0.8),) * 2, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    canvas.paste(fg, ((1024 - fg.width) // 2,) * 2, fg)
    canvas.save(ASSETS / "android-icon-foreground.png")
    Image.new("RGBA", (1024, 1024), BG + (255,)).save(ASSETS / "android-icon-background.png")
    flat_orb(1024).resize((1024, 1024)).save(ASSETS / "android-icon-monochrome.png")
    orb(1024).save(ASSETS / "splash-icon.png")
    full.resize((48, 48), Image.Resampling.LANCZOS).save(ASSETS / "favicon.png")

    # Play Store: 512x512 icon and 1024x500 feature graphic
    full.resize((512, 512), Image.Resampling.LANCZOS).convert("RGB").save(GRAPHICS / "play-icon-512.png")
    fg_img = Image.new("RGBA", (1024, 500), BG + (255,))
    o = orb(460)
    fg_img.alpha_composite(o, (60, 20))
    d = ImageDraw.Draw(fg_img)
    try:
        title = ImageFont.truetype("segoeuib.ttf", 92)
        sub = ImageFont.truetype("segoeui.ttf", 36)
    except OSError:
        title = sub = ImageFont.load_default()
    d.text((540, 150), "Nova", font=title, fill=(236, 236, 244))
    d.text((545, 270), "Your PC's AI assistant,", font=sub, fill=(154, 154, 176))
    d.text((545, 315), "in your pocket", font=sub, fill=(154, 154, 176))
    fg_img.convert("RGB").save(GRAPHICS / "feature-graphic-1024x500.png")
    print("Icons written to", ASSETS, "and", GRAPHICS)


if __name__ == "__main__":
    main()
