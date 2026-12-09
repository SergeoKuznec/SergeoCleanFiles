"""Draws the app icon: a notepad with a name that a broom sweeps away.
Run: .venv/bin/python tools/make_icon.py   -> assets/icon.png, icon.ico, icon.icns"""
import subprocess, shutil, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

OUT = Path(__file__).resolve().parent.parent / "assets"
OUT.mkdir(exist_ok=True)
N = 1024


def font(size):
    for p in ("/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf",
              "/System/Library/Fonts/Supplemental/Chalkboard.ttc",
              "/System/Library/Fonts/Helvetica.ttc"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def rrect(size, r, fill):
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), r, fill=fill)
    return im


def main():
    # background: rounded square, vertical blue gradient
    bg = Image.new("RGBA", (N, N))
    g = ImageDraw.Draw(bg)
    for y in range(N):
        t = y / N
        g.line([(0, y), (N, y)], fill=(int(60 - 25 * t), int(125 - 40 * t), int(240 - 45 * t), 255))
    mask = rrect((N, N), 225, (255, 255, 255, 255)).split()[3]
    icon = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    icon.paste(bg, (0, 0), mask)

    # notepad
    W, H = 600, 740
    pad = Image.new("RGBA", (W + 80, H + 80), (0, 0, 0, 0))
    sh = Image.new("RGBA", pad.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((50, 60, 50 + W, 60 + H), 40, fill=(0, 0, 0, 120))
    pad = Image.alpha_composite(pad, sh.filter(ImageFilter.GaussianBlur(18)))
    d = ImageDraw.Draw(pad)
    d.rounded_rectangle((40, 40, 40 + W, 40 + H), 40, fill=(253, 253, 250, 255))
    d.rounded_rectangle((40, 40, 40 + W, 40 + 120), 40, fill=(226, 70, 70, 255))  # top cover strip
    d.rectangle((40, 100, 40 + W, 160), fill=(226, 70, 70, 255))
    for i in range(7):  # spiral rings
        x = 110 + i * 78
        d.rounded_rectangle((x, 14, x + 30, 120), 15, fill=(70, 78, 96, 255))
        d.ellipse((x + 6, 92, x + 24, 110), fill=(253, 253, 250, 255))
    for k in range(4):  # ruled lines
        y = 330 + k * 105
        d.line((90, y + 62, 40 + W - 50, y + 62), fill=(196, 208, 232, 255), width=5)

    # handwriting, then fade it out left->right (the broom has swept the right part)
    txt = Image.new("RGBA", pad.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(txt)
    td.text((95, 200), "Name", font=font(150), fill=(28, 36, 60, 255))
    td.text((95, 360), "Surname", font=font(150), fill=(28, 36, 60, 255))
    fade = Image.new("L", pad.size, 255)
    fd = ImageDraw.Draw(fade)
    for x in range(pad.size[0]):
        a = 255 if x < 300 else max(0, 255 - int((x - 300) * 255 / 190))
        fd.line([(x, 0), (x, pad.size[1])], fill=a)
    txt.putalpha(ImageChops.multiply(txt.split()[3], fade))
    pad = Image.alpha_composite(pad, txt)
    pad = pad.rotate(5, resample=Image.BICUBIC, expand=True)
    icon.alpha_composite(pad, (60, 120))

    # broom (handle + bristles) sweeping at the fading edge
    B = Image.new("RGBA", (460, 760), (0, 0, 0, 0))
    bd = ImageDraw.Draw(B)
    bd.rounded_rectangle((205, 0, 255, 520), 22, fill=(168, 112, 62, 255))          # handle
    bd.rectangle((205, 0, 232, 520), fill=(190, 134, 80, 255))
    bd.rounded_rectangle((150, 470, 310, 520), 12, fill=(70, 78, 96, 255))           # ferrule
    bd.polygon([(150, 515), (310, 515), (440, 740), (20, 740)], fill=(240, 190, 60, 255))  # bristles
    for i in range(9):
        x0 = 150 + i * 20
        bd.line((x0, 520, 20 + i * 52, 738), fill=(200, 140, 30, 255), width=6)
    bd.rounded_rectangle((20, 722, 440, 745), 10, fill=(214, 156, 36, 255))
    B = B.rotate(-38, resample=Image.BICUBIC, expand=True)
    B.crop(B.getbbox()).save(OUT / "broom.png")  # also used on the Clean button
    shadow = Image.new("RGBA", B.size, (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 90), (0, 0), B.split()[3])
    icon.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(10)), (520, 190))
    icon.alpha_composite(B, (500, 170))

    # dust specks
    dd = ImageDraw.Draw(icon)
    for x, y, r in ((610, 770, 14), (680, 800, 10), (560, 810, 9), (740, 745, 8), (650, 735, 7)):
        dd.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, 190))

    icon = Image.composite(icon, Image.new("RGBA", (N, N), (0, 0, 0, 0)), mask)
    icon.save(OUT / "icon.png")
    icon.save(OUT / "icon.ico", sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])
    if sys.platform == "darwin" and shutil.which("iconutil"):
        iset = OUT / "icon.iconset"
        iset.mkdir(exist_ok=True)
        for s in (16, 32, 128, 256, 512):
            icon.resize((s, s), Image.LANCZOS).save(iset / f"icon_{s}x{s}.png")
            icon.resize((s * 2, s * 2), Image.LANCZOS).save(iset / f"icon_{s}x{s}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iset), "-o", str(OUT / "icon.icns")], check=True)
        shutil.rmtree(iset)
    print("saved", [p.name for p in OUT.iterdir()])


main()
