"""Helpers to define fixed regions (as page fractions) on a straightened form page."""
from PIL import Image, ImageDraw


def grid(img, step=0.05, out=None):
    """Draws a labelled grid (labels are % of width / height). Returns the PIL image."""
    im = img.convert("RGB").copy() if isinstance(img, Image.Image) else Image.open(img).convert("RGB")
    d = ImageDraw.Draw(im)
    W, H = im.size
    n = int(round(1 / step))
    for k in range(n + 1):
        major = k % 2 == 0
        c = (255, 0, 0) if major else (255, 150, 150)
        x, y = int(W * k * step), int(H * k * step)
        d.line([(x, 0), (x, H)], fill=c, width=1)
        d.line([(0, y), (W, y)], fill=c, width=1)
        if major:
            d.text((x + 2, 2), f"{k * step:.2f}", fill=(0, 0, 255))
            d.text((2, y + 2), f"{k * step:.2f}", fill=(0, 0, 255))
    if out:
        im.save(out)
    return im


def crop(img, box, pad=0.005):
    """box = (x0, y0, x1, y1) as fractions of page width/height."""
    W, H = img.size
    x0, y0, x1, y1 = box
    return img.crop((max(0, int((x0 - pad) * W)), max(0, int((y0 - pad) * H)),
                     min(W, int((x1 + pad) * W)), min(H, int((y1 + pad) * H))))


def preview(img, regions, out=None):
    """Draws named boxes from a dict {name: (x0, y0, x1, y1)} to check them by eye."""
    im = img.convert("RGB").copy()
    d = ImageDraw.Draw(im)
    W, H = im.size
    for name, (x0, y0, x1, y1) in regions.items():
        d.rectangle([x0 * W, y0 * H, x1 * W, y1 * H], outline=(0, 160, 0), width=3)
        d.text((x0 * W + 4, y0 * H + 4), name, fill=(0, 160, 0))
    if out:
        im.save(out)
    return im
