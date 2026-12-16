"""Premium placeholder artwork for demo products (Pillow only, no network).

Dark "studio" canvas lit by one soft accent glow, a hairline grid, fine grain, the product name in a
clean grotesk with a serif-italic subtitle, and a crisp app-window mockup that bleeds off the edge.
Deterministic per seed so re-seeding produces the same images.
"""
import io
import os
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

# Restrained accents (one per product) - glow colour and UI highlight.
ACCENTS = [
    (99, 102, 241),   # indigo
    (16, 185, 129),   # emerald
    (245, 158, 11),   # amber
    (244, 63, 94),    # rose
    (56, 189, 248),   # sky
    (167, 139, 250),  # violet
    (45, 212, 191),   # teal
]
BG = (12, 12, 15)
INK = (240, 239, 244)

_FONT_DIRS = [os.environ.get("WINDIR", "C:\\Windows") + "\\Fonts", "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/TTF",
              "/System/Library/Fonts/Supplemental", "/Library/Fonts"]
_FONTS = {
    "display": ["seguisb.ttf", "segoeuib.ttf", "Inter-SemiBold.ttf", "DejaVuSans-Bold.ttf", "Arial Bold.ttf"],
    "body": ["segoeui.ttf", "Inter-Regular.ttf", "DejaVuSans.ttf", "Arial.ttf"],
    "serif": ["georgiai.ttf", "DejaVuSerif-Italic.ttf", "Georgia Italic.ttf"],
    "mono": ["consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc"],
}


def _font(kind, size):
    for d in _FONT_DIRS:
        for name in _FONTS[kind]:
            path = os.path.join(d, name)
            if os.path.exists(path):
                try:
                    return ImageFont.truetype(path, size)
                except OSError:
                    continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _glow(size, centre, radius, colour, alpha):
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x, y = centre
    d.ellipse([x - radius, y - radius, x + radius, y + radius], fill=colour + (alpha,))
    return layer.filter(ImageFilter.GaussianBlur(radius * 0.55))


def _fit(draw, text, font_kind, max_w, start, minimum):
    size = start
    while size > minimum:
        f = _font(font_kind, size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 2
    return _font(font_kind, minimum)


def _smooth(pts, steps=12):
    """Catmull-Rom spline through the points for a soft, premium chart line."""
    out = []
    ext = [pts[0]] + pts + [pts[-1]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for k in range(steps):
            t = k / steps
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * (2 * p1[j] + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                    + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in range(2)))
    out.append(pts[-1])
    return out


def render(title, seed, size=(1200, 800), label=""):
    rnd = random.Random(seed)
    w, h = size
    s = w / 1200  # scale factor
    accent = ACCENTS[seed % len(ACCENTS)]
    second = ACCENTS[(seed + 3) % len(ACCENTS)]

    img = Image.new("RGBA", size, BG + (255,))
    # Lighting: a large accent glow upper-right, a faint second hue lower-left, and a soft top sheen.
    img.alpha_composite(_glow(size, (int(w * 0.82), int(h * 0.05)), int(w * 0.42), accent, 120))
    img.alpha_composite(_glow(size, (int(w * 0.05), int(h * 1.05)), int(w * 0.35), second, 45))
    img.alpha_composite(_glow(size, (int(w * 0.5), int(-h * 0.35)), int(w * 0.6), (255, 255, 255), 18))

    # Hairline grid, fading out towards the bottom.
    grid = Image.new("RGBA", size, (0, 0, 0, 0))
    g = ImageDraw.Draw(grid)
    step = int(60 * s)
    for x in range(0, w, step):
        g.line([(x, 0), (x, h)], fill=(255, 255, 255, 10), width=1)
    for y in range(0, h, step):
        g.line([(0, y), (w, y)], fill=(255, 255, 255, 10), width=1)
    fade = Image.linear_gradient("L").resize(size).point(lambda v: 255 - v)
    grid.putalpha(ImageChops.multiply(grid.getchannel("A"), fade))
    img.alpha_composite(grid)

    d = ImageDraw.Draw(img)
    pad = int(64 * s)

    # Eyebrow: accent dot + mono label
    mono = _font("mono", max(12, int(19 * s)))
    r = int(5 * s)
    ey = pad + int(6 * s)
    d.ellipse([pad, ey - r, pad + 2 * r, ey + r], fill=accent + (255,))
    eyebrow = ("CODEXA" + (f"  ·  {label.upper()}" if label else "")).strip()
    d.text((pad + 3 * r + int(4 * s), ey), eyebrow, font=mono, fill=(255, 255, 255, 140), anchor="lm")

    # Title + serif subtitle
    name, _, rest = title.partition(" - ")
    title_font = _fit(d, name, "display", w * 0.62, int(92 * s), int(36 * s))
    ty = pad + int(48 * s)
    d.text((pad - int(3 * s), ty), name, font=title_font, fill=INK + (255,))
    tb = d.textbbox((pad, ty), name, font=title_font)
    if rest:
        sub_font = _font("serif", max(14, int(34 * s)))
        sub = rest if d.textlength(rest, font=sub_font) <= w * 0.6 else rest[: max(10, int(len(rest) * (w * 0.6) / d.textlength(rest, font=sub_font))) - 1].rstrip() + "…"
        d.text((pad, tb[3] + int(16 * s)), sub, font=sub_font, fill=(255, 255, 255, 150))

    # App window mockup, bleeding off the bottom-right edge.
    win = Image.new("RGBA", size, (0, 0, 0, 0))
    wd = ImageDraw.Draw(win)
    x0, y0, x1, y1 = int(w * 0.30), int(h * 0.50), int(w * 1.04), int(h * 1.12)
    radius = int(22 * s)
    # shadow
    shadow = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([x0 + int(10 * s), y0 + int(24 * s), x1, y1], radius=radius, fill=(0, 0, 0, 170))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(int(30 * s))))
    wd.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=(22, 22, 27, 255), outline=(255, 255, 255, 34), width=max(1, int(1.5 * s)))
    # title bar
    bar = y0 + int(46 * s)
    wd.line([(x0, bar), (x1, bar)], fill=(255, 255, 255, 18), width=1)
    for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        cx, cy, cr = x0 + int((26 + i * 22) * s), y0 + int(23 * s), int(6 * s)
        wd.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=c + (200,))
    wd.rounded_rectangle([x0 + int(120 * s), y0 + int(14 * s), x0 + int(420 * s), y0 + int(32 * s)], radius=int(9 * s), fill=(255, 255, 255, 14))
    # sidebar
    side = x0 + int(170 * s)
    wd.line([(side, bar), (side, y1)], fill=(255, 255, 255, 14), width=1)
    for i in range(6):
        yy = bar + int((28 + i * 34) * s)
        fill = accent + (190,) if i == 1 else (255, 255, 255, 30)
        wd.rounded_rectangle([x0 + int(22 * s), yy, x0 + int((70 + rnd.randint(30, 70)) * s), yy + int(10 * s)], radius=int(5 * s), fill=fill)
    # KPI tiles
    kx = side + int(26 * s)
    for i in range(3):
        bx = kx + i * int(150 * s)
        wd.rounded_rectangle([bx, bar + int(26 * s), bx + int(132 * s), bar + int(96 * s)], radius=int(12 * s), fill=(255, 255, 255, 9), outline=(255, 255, 255, 20))
        wd.rounded_rectangle([bx + int(16 * s), bar + int(42 * s), bx + int(66 * s), bar + int(50 * s)], radius=int(4 * s), fill=(255, 255, 255, 40))
        wd.rounded_rectangle([bx + int(16 * s), bar + int(60 * s), bx + int((70 + rnd.randint(10, 40)) * s), bar + int(78 * s)], radius=int(5 * s),
                             fill=(accent + (230,)) if i == 0 else (255, 255, 255, 62))
    # chart: smooth-ish line with soft area fill
    cx0, cy0, cx1, cy1 = kx, bar + int(128 * s), min(x1 - int(30 * s), w - int(20 * s)), bar + int(300 * s)
    pts, n = [], 9
    level = rnd.uniform(0.35, 0.6)
    for i in range(n):
        level = min(0.92, max(0.12, level + rnd.uniform(-0.18, 0.22)))
        pts.append((cx0 + (cx1 - cx0) * i / (n - 1), cy1 - (cy1 - cy0) * level))
    pts = _smooth(pts)
    area = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(area).polygon(pts + [(cx1, cy1), (cx0, cy1)], fill=accent + (255,))
    top = int(min(p[1] for p in pts))
    ramp = Image.linear_gradient("L").resize((1, max(1, cy1 - top))).point(lambda v: int((255 - v) * 0.30))
    mask = Image.new("L", size, 0)
    mask.paste(ramp.resize((w, max(1, cy1 - top))), (0, top))
    area.putalpha(ImageChops.multiply(area.getchannel("A"), mask))
    win.alpha_composite(area)
    for gy in range(4):
        yy = cy0 + (cy1 - cy0) * gy / 3
        wd.line([(cx0, yy), (cx1, yy)], fill=(255, 255, 255, 12), width=1)
    wd.line(pts, fill=accent + (255,), width=max(2, int(4 * s)), joint="curve")
    lx, ly = pts[int(len(pts) * 0.7)]
    rr = int(7 * s)
    wd.ellipse([lx - rr, ly - rr, lx + rr, ly + rr], fill=(255, 255, 255, 255), outline=accent + (255,), width=max(2, int(3 * s)))
    img.alpha_composite(win)

    # Film grain
    noise = Image.effect_noise(size, 40).convert("L")
    grain = Image.merge("RGBA", (noise, noise, noise, Image.new("L", size, 10)))
    img.alpha_composite(grain)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "WEBP", quality=88, method=6)
    return buf.getvalue()


# --------------------------------------------------------------------------------------------
# Realistic app "screenshots" for demo galleries (light UI, real-looking text and data).
# --------------------------------------------------------------------------------------------
SCREENS = ["dashboard", "records", "settings", "mobile"]
_PEOPLE = ["Amina Otieno", "Brian Kamau", "Cynthia Wanjiru", "David Mwangi", "Esther Njeri", "Felix Ochieng", "Grace Akinyi", "Hassan Ali"]
_STATUS = [("Paid", (16, 185, 129)), ("Pending", (245, 158, 11)), ("Paid", (16, 185, 129)), ("Overdue", (244, 63, 94)), ("Paid", (16, 185, 129)), ("Draft", (120, 120, 135))]
_DEFAULT_NAV = ["Dashboard", "Orders", "Customers", "Products", "Payments", "Reports", "Settings"]


def screens_for(product):
    """Which demo screens suit an item: phone view only when it ships a mobile app or is an app."""
    mobile = getattr(product, "includes_mobile_app", False) or getattr(product, "item_type", "") == "app"
    return ["dashboard", "records", "mobile"] if mobile else ["dashboard", "records", "settings"]


def _nav_from(modules):
    """Turn 'Fees - invoices, M-Pesa' lines into short nav labels."""
    out = []
    for line in (modules or "").splitlines():
        name = line.split(" - ")[0].split(",")[0].strip()
        if name and len(name) <= 18 and name not in out:
            out.append(name)
    return (["Dashboard"] + out)[:7] if out else _DEFAULT_NAV


def render_screenshot(title, seed, screen="dashboard", modules="", size=(1200, 800)):
    """A believable screen of the product: browser chrome, branded sidebar, and a page per `screen`."""
    rnd = random.Random(f"{seed}-{screen}")
    w, h = size
    s = w / 1200
    accent = ACCENTS[seed % len(ACCENTS)]
    name = title.split(" - ")[0].strip() or "App"
    nav = _nav_from(modules)
    page_names = {"dashboard": nav[0], "records": nav[1] if len(nav) > 1 else "Records", "settings": "Settings", "mobile": nav[0]}
    f = lambda kind, px: _font(kind, max(9, int(px * s)))  # noqa: E731
    INKD, MUTED, LINE, SOFT = (24, 24, 32), (112, 112, 128), (230, 230, 236), (246, 246, 249)

    img = Image.new("RGB", size, (236, 237, 242))
    d = ImageDraw.Draw(img)

    if screen == "mobile":
        # Soft backdrop + two phones side by side
        img.paste(Image.new("RGB", size, (238, 238, 244)))
        bg = Image.new("RGBA", size, (0, 0, 0, 0))
        bg.alpha_composite(_glow(size, (int(w * 0.5), int(h * 0.45)), int(w * 0.35), accent, 70))
        img = Image.alpha_composite(img.convert("RGBA"), bg).convert("RGB")
        d = ImageDraw.Draw(img)
        d.text((int(60 * s), int(56 * s)), f"{name} on mobile", font=f("display", 34), fill=INKD)
        d.text((int(60 * s), int(100 * s)), "Phone-friendly screens for staff and customers.", font=f("body", 18), fill=MUTED)
        for k, px in enumerate((int(w * 0.40), int(w * 0.66))):
            pw, ph = int(250 * s), int(520 * s)
            x0, y0 = px - pw // 2, int(h * 0.24) + (k * int(30 * s))
            sh = Image.new("RGBA", size, (0, 0, 0, 0))
            ImageDraw.Draw(sh).rounded_rectangle([x0 + 8, y0 + 18, x0 + pw + 8, y0 + ph + 18], radius=int(38 * s), fill=(0, 0, 0, 90))
            img = Image.alpha_composite(img.convert("RGBA"), sh.filter(ImageFilter.GaussianBlur(int(22 * s)))).convert("RGB")
            d = ImageDraw.Draw(img)
            d.rounded_rectangle([x0, y0, x0 + pw, y0 + ph], radius=int(38 * s), fill=(18, 18, 22))
            sx0, sy0, sx1, sy1 = x0 + int(10 * s), y0 + int(10 * s), x0 + pw - int(10 * s), y0 + ph - int(10 * s)
            d.rounded_rectangle([sx0, sy0, sx1, sy1], radius=int(30 * s), fill=(255, 255, 255))
            d.rounded_rectangle([px - int(40 * s), sy0 + int(8 * s), px + int(40 * s), sy0 + int(26 * s)], radius=int(9 * s), fill=(18, 18, 22))
            yy = sy0 + int(44 * s)
            d.text((sx0 + int(16 * s), yy), nav[k + 1] if len(nav) > k + 1 and k else "Home", font=f("display", 20), fill=INKD)
            yy += int(40 * s)
            d.rounded_rectangle([sx0 + int(14 * s), yy, sx1 - int(14 * s), yy + int(92 * s)], radius=int(16 * s), fill=accent)
            d.text((sx0 + int(28 * s), yy + int(16 * s)), "Balance" if k == 0 else "This month", font=f("body", 13), fill=(255, 255, 255))
            d.text((sx0 + int(28 * s), yy + int(38 * s)), f"KES {rnd.randint(12, 98)},{rnd.randint(100, 999)}", font=f("display", 24), fill=(255, 255, 255))
            yy += int(110 * s)
            for r_ in range(5):
                person = _PEOPLE[(r_ + k * 3) % len(_PEOPLE)]
                d.ellipse([sx0 + int(16 * s), yy, sx0 + int(48 * s), yy + int(32 * s)], fill=SOFT, outline=LINE)
                d.text((sx0 + int(32 * s), yy + int(16 * s)), person[0], font=f("display", 13), fill=MUTED, anchor="mm")
                d.text((sx0 + int(58 * s), yy + int(1 * s)), person, font=f("display", 13), fill=INKD)
                d.text((sx0 + int(58 * s), yy + int(18 * s)), f"{rnd.randint(1, 28)} Nov · M-Pesa", font=f("body", 11), fill=MUTED)
                d.text((sx1 - int(16 * s), yy + int(8 * s)), f"{rnd.randint(200, 9900):,}", font=f("display", 13), fill=INKD, anchor="ra")
                yy += int(48 * s)
            # tab bar
            d.line([(sx0, sy1 - int(56 * s)), (sx1, sy1 - int(56 * s))], fill=LINE)
            for t in range(4):
                cx = sx0 + (sx1 - sx0) * (t + 0.5) / 4
                d.rounded_rectangle([cx - int(9 * s), sy1 - int(40 * s), cx + int(9 * s), sy1 - int(22 * s)], radius=int(5 * s), fill=accent if t == 0 else LINE)
        buf = io.BytesIO()
        img.save(buf, "WEBP", quality=88, method=6)
        return buf.getvalue()

    # Browser chrome
    d.rectangle([0, 0, w, int(44 * s)], fill=(232, 232, 238))
    for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        cx, cy = int((22 + i * 20) * s), int(22 * s)
        d.ellipse([cx - int(6 * s), cy - int(6 * s), cx + int(6 * s), cy + int(6 * s)], fill=c)
    slug = "".join(ch for ch in name.lower() if ch.isalnum()) or "app"
    d.rounded_rectangle([int(110 * s), int(10 * s), int(620 * s), int(34 * s)], radius=int(12 * s), fill=(255, 255, 255))
    d.text((int(128 * s), int(22 * s)), f"{slug}.demo.app/{page_names[screen].lower().replace(' ', '-')}", font=f("body", 13), fill=MUTED, anchor="lm")
    top = int(44 * s)

    # Sidebar
    side = int(220 * s)
    d.rectangle([0, top, side, h], fill=(250, 250, 252))
    d.line([(side, top), (side, h)], fill=LINE)
    d.rounded_rectangle([int(20 * s), top + int(20 * s), int(52 * s), top + int(52 * s)], radius=int(9 * s), fill=accent)
    d.text((int(36 * s), top + int(36 * s)), name[0].upper(), font=f("display", 18), fill=(255, 255, 255), anchor="mm")
    d.text((int(62 * s), top + int(36 * s)), name[:16], font=f("display", 17), fill=INKD, anchor="lm")
    active = {"dashboard": 0, "records": 1, "settings": len(nav) - 1, "mobile": 0}[screen]
    nav_items = nav if "Settings" in nav else nav[:6] + ["Settings"]
    if screen == "settings":
        active = nav_items.index("Settings")
    for i, label in enumerate(nav_items):
        y = top + int((84 + i * 40) * s)
        if i == active:
            d.rounded_rectangle([int(12 * s), y - int(4 * s), side - int(12 * s), y + int(28 * s)], radius=int(8 * s), fill=accent + (0,) if False else tuple(int(255 - (255 - c) * 0.14) for c in accent))
        d.rounded_rectangle([int(24 * s), y + int(5 * s), int(38 * s), y + int(19 * s)], radius=int(4 * s), fill=accent if i == active else (200, 200, 210))
        d.text((int(48 * s), y + int(12 * s)), label, font=f("display" if i == active else "body", 15), fill=INKD if i == active else MUTED, anchor="lm")

    # Header
    x0, pad = side + int(32 * s), int(32 * s)
    d.text((x0, top + int(28 * s)), page_names[screen], font=f("display", 28), fill=INKD)
    d.text((x0, top + int(66 * s)), {"dashboard": "Overview for the last 30 days", "records": f"{rnd.randint(120, 980)} records · updated just now",
                                    "settings": "Manage your organisation, payments and notifications"}[screen], font=f("body", 15), fill=MUTED)
    bx1 = w - pad
    d.rounded_rectangle([bx1 - int(150 * s), top + int(28 * s), bx1, top + int(64 * s)], radius=int(10 * s), fill=INKD)
    d.text((bx1 - int(75 * s), top + int(46 * s)), {"dashboard": "Export report", "records": "+ New record", "settings": "Save changes"}[screen], font=f("display", 14), fill=(255, 255, 255), anchor="mm")
    y = top + int(110 * s)

    def card(box):
        d.rounded_rectangle(box, radius=int(14 * s), fill=(255, 255, 255), outline=LINE)

    if screen == "dashboard":
        kw = (bx1 - x0 - int(3 * 16 * s)) // 4
        labels = [("Revenue", f"KES {rnd.randint(180, 940)}K"), ("Transactions", f"{rnd.randint(1, 9)},{rnd.randint(100, 999)}"), ("Customers", f"{rnd.randint(300, 2900):,}"), ("Success rate", f"{rnd.randint(94, 99)}.{rnd.randint(1, 9)}%")]
        for i, (lab, val) in enumerate(labels):
            bx = x0 + i * (kw + int(16 * s))
            card([bx, y, bx + kw, y + int(104 * s)])
            d.text((bx + int(18 * s), y + int(18 * s)), lab, font=f("body", 14), fill=MUTED)
            d.text((bx + int(18 * s), y + int(42 * s)), val, font=f("display", 26), fill=INKD)
            up = rnd.randint(2, 24)
            d.text((bx + int(18 * s), y + int(78 * s)), f"▲ {up}% vs last month", font=f("body", 12), fill=(16, 150, 105))
        y += int(124 * s)
        cw = int((bx1 - x0) * 0.62)
        card([x0, y, x0 + cw, h - pad])
        d.text((x0 + int(20 * s), y + int(18 * s)), "Revenue", font=f("display", 17), fill=INKD)
        cx0, cy0, cx1, cy1 = x0 + int(24 * s), y + int(70 * s), x0 + cw - int(24 * s), h - pad - int(40 * s)
        for g in range(4):
            gy = cy0 + (cy1 - cy0) * g / 3
            d.line([(cx0, gy), (cx1, gy)], fill=SOFT, width=1)
        pts, lvl = [], 0.4
        for i in range(10):
            lvl = min(0.9, max(0.15, lvl + rnd.uniform(-0.15, 0.2)))
            pts.append((cx0 + (cx1 - cx0) * i / 9, cy1 - (cy1 - cy0) * lvl))
        pts = _smooth(pts)
        area = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(area).polygon(pts + [(cx1, cy1), (cx0, cy1)], fill=accent + (40,))
        img.paste(Image.alpha_composite(img.convert("RGBA"), area).convert("RGB"))
        d = ImageDraw.Draw(img)
        d.line(pts, fill=accent, width=max(2, int(3 * s)), joint="curve")
        for i, mth in enumerate(["Jun", "Jul", "Aug", "Sep", "Oct", "Nov"]):
            d.text((cx0 + (cx1 - cx0) * i / 5, cy1 + int(12 * s)), mth, font=f("body", 12), fill=MUTED, anchor="ma")
        lx = x0 + cw + int(16 * s)
        card([lx, y, bx1, h - pad])
        d.text((lx + int(20 * s), y + int(18 * s)), "Recent activity", font=f("display", 17), fill=INKD)
        ry = y + int(60 * s)
        for i in range(6):
            if ry > h - pad - int(40 * s):
                break
            person, (st, col) = _PEOPLE[(i + seed) % len(_PEOPLE)], _STATUS[i % len(_STATUS)]
            d.ellipse([lx + int(20 * s), ry, lx + int(50 * s), ry + int(30 * s)], fill=SOFT, outline=LINE)
            d.text((lx + int(35 * s), ry + int(15 * s)), person[0], font=f("display", 13), fill=MUTED, anchor="mm")
            d.text((lx + int(60 * s), ry), person, font=f("display", 14), fill=INKD)
            d.text((lx + int(60 * s), ry + int(18 * s)), f"KES {rnd.randint(500, 25000):,} · {st}", font=f("body", 12), fill=col)
            ry += int(52 * s)
    elif screen == "records":
        card([x0, y, bx1, h - pad])
        d.rounded_rectangle([x0 + int(18 * s), y + int(16 * s), x0 + int(340 * s), y + int(50 * s)], radius=int(9 * s), fill=SOFT, outline=LINE)
        d.text((x0 + int(34 * s), y + int(33 * s)), "Search by name, phone or reference…", font=f("body", 13), fill=MUTED, anchor="lm")
        for i, chip in enumerate(["All", "Paid", "Pending", "Overdue"]):
            cx = x0 + int((360 + i * 92) * s)
            d.rounded_rectangle([cx, y + int(18 * s), cx + int(80 * s), y + int(48 * s)], radius=int(15 * s), fill=INKD if i == 0 else (255, 255, 255), outline=LINE)
            d.text((cx + int(40 * s), y + int(33 * s)), chip, font=f("display", 13), fill=(255, 255, 255) if i == 0 else MUTED, anchor="mm")
        cols = [("Name", 0.0), ("Reference", 0.30), ("Date", 0.50), ("Amount", 0.66), ("Status", 0.84)]
        tx0, tw = x0 + int(20 * s), bx1 - x0 - int(40 * s)
        hy = y + int(74 * s)
        d.rectangle([x0 + 1, hy - int(10 * s), bx1 - 1, hy + int(26 * s)], fill=SOFT)
        for lab, fx in cols:
            d.text((tx0 + tw * fx, hy), lab.upper(), font=f("display", 11), fill=MUTED)
        ry = hy + int(42 * s)
        i = 0
        while ry < h - pad - int(30 * s):
            person, (st, col) = _PEOPLE[(i + seed) % len(_PEOPLE)], _STATUS[(i + seed) % len(_STATUS)]
            d.text((tx0, ry), person, font=f("display", 14), fill=INKD)
            d.text((tx0 + tw * 0.30, ry), f"{name[:3].upper()}-{rnd.randint(10000, 99999)}", font=f("mono", 13), fill=MUTED)
            d.text((tx0 + tw * 0.50, ry), f"{rnd.randint(1, 28)} Nov 2026", font=f("body", 14), fill=MUTED)
            d.text((tx0 + tw * 0.66, ry), f"KES {rnd.randint(500, 48000):,}", font=f("display", 14), fill=INKD)
            pw = d.textlength(st, font=f("display", 12)) + int(20 * s)
            sx = tx0 + tw * 0.84
            d.rounded_rectangle([sx, ry - int(3 * s), sx + pw, ry + int(19 * s)], radius=int(11 * s), fill=tuple(int(255 - (255 - c) * 0.16) for c in col))
            d.text((sx + pw / 2, ry + int(8 * s)), st, font=f("display", 12), fill=col, anchor="mm")
            d.line([(x0 + 1, ry + int(32 * s)), (bx1 - 1, ry + int(32 * s))], fill=SOFT)
            ry += int(50 * s)
            i += 1
    else:  # settings
        lw = int(230 * s)
        card([x0, y, x0 + lw, h - pad])
        for i, sec in enumerate(["Organisation", "Payments", "Notifications", "Users & roles", "Integrations", "Billing"]):
            sy = y + int((20 + i * 42) * s)
            if i == 1:
                d.rounded_rectangle([x0 + int(10 * s), sy - int(6 * s), x0 + lw - int(10 * s), sy + int(28 * s)], radius=int(8 * s), fill=SOFT)
            d.text((x0 + int(22 * s), sy + int(11 * s)), sec, font=f("display" if i == 1 else "body", 15), fill=INKD if i == 1 else MUTED, anchor="lm")
        fx0 = x0 + lw + int(20 * s)
        card([fx0, y, bx1, h - pad])
        d.text((fx0 + int(24 * s), y + int(22 * s)), "Payments", font=f("display", 20), fill=INKD)
        d.text((fx0 + int(24 * s), y + int(52 * s)), "Choose how customers pay you.", font=f("body", 14), fill=MUTED)
        fy = y + int(92 * s)
        for lab, val in [("M-Pesa Paybill / Till", f"{rnd.randint(100000, 999999)}"), ("Business name", name), ("Settlement currency", "KES - Kenyan shilling")]:
            d.text((fx0 + int(24 * s), fy), lab, font=f("display", 13), fill=INKD)
            d.rounded_rectangle([fx0 + int(24 * s), fy + int(22 * s), bx1 - int(24 * s), fy + int(60 * s)], radius=int(9 * s), fill=(255, 255, 255), outline=LINE)
            d.text((fx0 + int(40 * s), fy + int(41 * s)), val, font=f("body", 14), fill=INKD, anchor="lm")
            fy += int(84 * s)
        for i, (lab, on) in enumerate([("Accept card payments", True), ("Send SMS receipts", True), ("Allow partial payments", False)]):
            if fy > h - pad - int(40 * s):
                break
            tx = bx1 - int(24 * s) - int(46 * s)
            d.rounded_rectangle([tx, fy, tx + int(46 * s), fy + int(26 * s)], radius=int(13 * s), fill=accent if on else (215, 215, 222))
            kx = tx + (int(33 * s) if on else int(13 * s))
            d.ellipse([kx - int(10 * s), fy + int(3 * s), kx + int(10 * s), fy + int(23 * s)], fill=(255, 255, 255))
            d.text((fx0 + int(24 * s), fy + int(13 * s)), lab, font=f("body", 15), fill=INKD, anchor="lm")
            fy += int(46 * s)

    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=88, method=6)
    return buf.getvalue()
