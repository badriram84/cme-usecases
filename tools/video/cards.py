"""Cards rendered with Pillow at 1920x1080. Dark charcoal, white bold title, red accent bar, EXL wordmark."""
from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
BG, WHITE, GREY, RED, PANEL = (34, 36, 40), (255, 255, 255), (190, 194, 200), (214, 40, 40), (52, 55, 61)
MIN_PX = 28
_FONTS = {"b": ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf"],
          "r": ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf"]}


def font(size, bold=False):
    size = max(size, MIN_PX)
    for p in _FONTS["b" if bold else "r"]:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def wrap(d, text, f, width):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + [cur] if cur else lines


def _base(kicker, mark=True):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, H - 24, W, H], fill=RED)
    if mark:
        d.text((W - 60, H - 60), "EXL", font=font(40, True), fill=WHITE, anchor="rb")
    if kicker:
        d.text((90, 70), kicker.upper(), font=font(30, True), fill=GREY)
    return im, d


def _centered(d, text, f, y, width=1600, fill=WHITE, gap=12):
    for ln in wrap(d, text, f, width):
        d.text((W // 2, y), ln, font=f, fill=fill, anchor="mt")
        y += f.size + gap
    return y


def title_card(kicker="", title="", sub=""):
    im, d = _base(kicker)
    y = _centered(d, title, font(84, True), 330 if sub else 420)
    if sub:
        _centered(d, sub, font(40), y + 40, fill=GREY)
    return im


def flash_card(figure, source, kicker="Why it matters"):
    im, d = _base(kicker)
    y = _centered(d, figure, font(76, True), 330, width=1560)
    _centered(d, source, font(34), y + 50, fill=GREY)
    return im


def options_card(kicker, title, options, highlight=1):
    im, d = _base(kicker)
    _centered(d, title, font(52, True), 150, width=1700)
    for i, o in enumerate(options):
        x0 = 120 + i * 880
        d.rounded_rectangle([x0, 400, x0 + 800, 900], 24, fill=PANEL, outline=RED if i == highlight else GREY, width=8 if i == highlight else 2)
        d.text((x0 + 40, 430), o["label"], font=font(36, True), fill=RED if i == highlight else GREY)
        y = 500
        for ln in wrap(d, o["text"], font(40, i == highlight), 720):
            d.text((x0 + 40, y), ln, font=font(40, i == highlight), fill=WHITE)
            y += 54
    return im


def flow_card(kicker, steps, notes=None, marks=()):
    """steps: list of labels shown as boxes in a row; marks: indexes between which a red marker is drawn."""
    im, d = _base(kicker)
    n = len(steps)
    bw, gap = min(250, (W - 160 - 40 * (n - 1)) // n), 40
    x = (W - (n * bw + (n - 1) * gap)) // 2
    f = font(34, True)
    for i, s in enumerate(steps):
        d.rounded_rectangle([x, 380, x + bw, 520], 16, fill=PANEL, outline=WHITE, width=3)
        lines = wrap(d, s, f, bw - 20)
        yy = 450 - (len(lines) * 44) // 2
        for ln in lines:
            d.text((x + bw // 2, yy), ln, font=f, fill=WHITE, anchor="mt")
            yy += 44
        if i < n - 1:
            d.text((x + bw + gap // 2, 450), ">", font=font(40, True), fill=GREY, anchor="mm")
            if i in marks:
                d.ellipse([x + bw + gap // 2 - 14, 556, x + bw + gap // 2 + 14, 584], fill=RED)
        x += bw + gap
    y = 700
    for t in notes or []:
        y = _centered(d, t, font(40), y, width=1600, fill=GREY) + 20
    return im


def end_card(text):
    im, d = _base("", mark=False)
    _centered(d, text, font(60, True), 380)
    d.text((W // 2, 800), "EXL", font=font(120, True), fill=WHITE, anchor="mm")
    return im


def render_scene(s):
    """Return the list of PIL images for a card-like scene (flash scenes give one per flash)."""
    t, k = s["type"], s.get("kicker", "")
    if t == "card":
        return [title_card(k, s["title"], s.get("sub", ""))]
    if t == "flash":
        return [flash_card(f["figure"], f["source"], k or "Why it matters") for f in s["flashes"]]
    if t == "options":
        return [options_card(k, s["title"], s["options"], s.get("highlight", 1))]
    if t == "flow":
        return [flow_card(k, s["steps"], s.get("notes"), s.get("marks", ()))]
    if t == "end":
        return [end_card(s["title"])]
    raise ValueError(t)
