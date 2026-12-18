
import random
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

W, H = 1000, 1400
INK = [(25, 35, 120), (20, 20, 40), (30, 50, 140)]


def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _hand(img, xy, text, rnd, size=34, ink=None):
    """Draw text one character at a time with jitter, tilt and uneven baseline."""
    x, y = xy
    ink = ink or rnd.choice(INK)
    f = _font(size + rnd.randint(-3, 3))
    slope = rnd.uniform(-0.012, 0.012)
    for i, ch in enumerate(str(text)):
        if ch == " ":
            x += size * 0.35
            continue
        tile = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
        d = ImageDraw.Draw(tile)
        d.text((size * 0.4, size * 0.3), ch, font=f, fill=ink + (rnd.randint(170, 235),))
        tile = tile.rotate(rnd.uniform(-14, 14), resample=Image.BICUBIC)
        dy = rnd.uniform(-4, 4) + slope * (x - xy[0])
        img.alpha_composite(tile, (int(x - size * 0.4), int(y + dy - size * 0.3)))
        x += size * rnd.uniform(0.42, 0.62)
    if rnd.random() < 0.18:
        d = ImageDraw.Draw(img)
        d.line([(xy[0], y + size * 0.6), (x, y + size * 0.5 + rnd.uniform(-5, 5))], fill=ink + (150,), width=2)


def make_form(v, seed=0, messy=1.0):
    """Synthetic handwritten-looking form. All content is fictional."""
    rnd = random.Random(seed)
    img = Image.new("RGBA", (W, H), (250, 248, 242, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([30, 30, W - 30, H - 30], outline=(60, 60, 60), width=3)
    d.text((70, 60), "PHYSICAL HISTORY FORM", font=_font(40), fill=(30, 30, 30))
    d.text((70, 112), "Periodical Medical Check Up", font=_font(28), fill=(60, 60, 60))
    d.text((730, 62), "Sr. No.", font=_font(22), fill=(60, 60, 60))

    rows = [
        ("Name", "name", 70, 190, 560), ("EC NO", "ec_no", 640, 190, 300),
        ("Date of Exam", "exam_date", 70, 260, 330), ("Date of Birth", "dob", 430, 260, 300),
        ("Age / Sex", None, 760, 260, 190),
        ("Height (cm)", "height_cm", 70, 340, 200), ("Weight (Kg)", "weight_kg", 300, 340, 200),
        ("B.P.", "bp", 530, 340, 200), ("Pulse", "pulse", 760, 340, 190),
        ("SpO2", "spo2", 70, 420, 200), ("BMI", "bmi", 300, 420, 200),
        ("Cardio Vascular System", "cvs", 70, 520, 500), ("ECG", "ecg", 620, 520, 330),
        ("Respiratory system", "respiratory", 70, 600, 880),
        ("Remarks / Observation", "remarks", 70, 700, 880),
    ]
    for label, key, x, y, w in rows:
        d.text((x, y), label, font=_font(20), fill=(70, 70, 70))
        d.line([(x, y + 62), (x + w, y + 62)], fill=(150, 150, 150), width=1)
        if label == "Age / Sex":
            _hand(img, (x + 4, y + 22), f"{v.get('age', '')} {v.get('sex', '')}", rnd, ink=None)
        elif key and v.get(key):
            _hand(img, (x + 6, y + 24), v[key], rnd, size=int(34 * messy) if messy else 34)

    if v.get("sr_no"):
        d.ellipse([820, 40, 940, 120], outline=(40, 40, 140), width=2)
        _hand(img, (845, 58), v["sr_no"], rnd, size=36)
    d.text((70, 1250), "Signature:", font=_font(20), fill=(70, 70, 70))
    if v.get("signature_present", True):
        pts = [(180 + i * 14, 1255 + rnd.uniform(-14, 14)) for i in range(16)]
        d.line(pts, fill=(25, 35, 120, 220), width=3)

    img = img.convert("RGB")
    noise = Image.effect_noise((W, H), 12).convert("RGB")
    img = ImageChops.blend(img, ImageChops.multiply(img, noise), 0.10)
    img = img.rotate(rnd.uniform(-1.6, 1.6), resample=Image.BICUBIC, fillcolor=(235, 232, 225))
    return img.filter(ImageFilter.GaussianBlur(0.7))
