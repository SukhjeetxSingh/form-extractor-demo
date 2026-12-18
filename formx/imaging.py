
"""Page detection, perspective correction and identifier masking (numpy/scipy/Pillow only)."""
import io
import numpy as np
from PIL import Image, ImageOps, ImageDraw
from scipy import ndimage as ndi
from scipy.spatial import ConvexHull

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:
    pass

Image.MAX_IMAGE_PIXELS = 250_000_000
PAGE_W, PAGE_H = 1000, 1414
DETECT_MAX = 900


def open_image(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    im.load()
    im = ImageOps.exif_transpose(im)
    if im.mode != "RGB":
        im = im.convert("RGB")
    return im


def _otsu(vals):
    hist, edges = np.histogram(vals, bins=256, range=(0, 255))
    hist = hist.astype(float)
    total = hist.sum()
    if total == 0:
        return 128.0
    centers = (edges[:-1] + edges[1:]) / 2
    w0 = np.cumsum(hist)
    w1 = total - w0
    m0 = np.cumsum(hist * centers) / np.maximum(w0, 1)
    mt = (hist * centers).sum()
    m1 = (mt - np.cumsum(hist * centers)) / np.maximum(w1, 1)
    between = w0 * w1 * (m0 - m1) ** 2
    return float(centers[np.argmax(between)])


def _masks(small: np.ndarray):
    f = small.astype(np.float32)
    gray = f.mean(2)
    mx, mn = f.max(2), f.min(2)
    sat = (mx - mn) / np.maximum(mx, 1)
    out = []
    ok = gray > 50
    for t in (0.04, 0.06, 0.03):
        out.append((f"low_sat_{t}", (sat < t) & ok))
    out.append(("otsu_gray", gray > _otsu(gray)))
    blur = ndi.uniform_filter(gray, size=61)
    out.append(("local_bright", gray > blur + 6))
    return out


def _largest_component(mask):
    mask = ndi.binary_closing(mask, structure=np.ones((9, 9)), iterations=2)
    lab, n = ndi.label(mask)
    if n == 0:
        return None
    sizes = ndi.sum(mask, lab, range(1, n + 1))
    comp = lab == (1 + int(np.argmax(sizes)))
    return ndi.binary_fill_holes(comp)


def _min_area_rect(pts):
    best = None
    for ang in np.arange(0, 90, 0.5):
        t = np.deg2rad(ang)
        R = np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])
        q = pts @ R
        w, h = np.ptp(q[:, 0]), np.ptp(q[:, 1])
        if best is None or w * h < best[0]:
            best = (w * h, ang, R, q.min(0), q.max(0))
    _, ang, R, lo, hi = best
    box = np.array([[lo[0], lo[1]], [hi[0], lo[1]], [hi[0], hi[1]], [lo[0], hi[1]]])
    return box @ R.T, best[0]


def _quad_from_component(comp):
    ys, xs = np.nonzero(comp)
    if len(xs) < 500:
        return None, 0, 0
    pts = np.column_stack([xs, ys]).astype(float)
    step = max(1, len(pts) // 20000)
    pts = pts[::step]
    try:
        hull = ConvexHull(pts)
        hull_pts, hull_area = pts[hull.vertices], hull.volume
    except Exception:
        return None, 0, 0
    box, box_area = _min_area_rect(hull_pts)
    quad = np.array([hull_pts[np.argmin(((hull_pts - c) ** 2).sum(1))] for c in box])
    return quad, hull_area / max(box_area, 1), hull_area


def _order_clockwise_portrait(q):
    c = q.mean(0)
    ang = np.arctan2(q[:, 1] - c[1], q[:, 0] - c[0])
    q = q[np.argsort(ang)]
    s = q.sum(1)
    q = np.roll(q, -int(np.argmin(s)), axis=0)
    e1 = np.linalg.norm(q[1] - q[0])
    e2 = np.linalg.norm(q[2] - q[1])
    if e1 > e2:
        q = np.roll(q, -1, axis=0)
    return q


def find_page(im: Image.Image):
    """Return 4 corners (TL, TR, BR, BL) in original-image pixels, or None."""
    w, h = im.size
    scale = DETECT_MAX / max(w, h)
    small = np.asarray(im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.BILINEAR))
    area_total = small.shape[0] * small.shape[1]
    best, best_score = None, 0
    for _, m in _masks(small):
        comp = _largest_component(m)
        if comp is None:
            continue
        frac = comp.sum() / area_total
        if not 0.15 <= frac <= 0.97:
            continue
        quad, fill, hull_area = _quad_from_component(comp)
        if quad is None or fill < 0.82:
            continue
        e = [np.linalg.norm(quad[i] - quad[(i + 1) % 4]) for i in range(4)]
        if min(e) / max(e) < 0.5:
            continue
        plaus = min(1.0, frac / 0.3) if frac <= 0.7 else max(0.0, (0.95 - frac) / 0.25)
        score = fill * plaus
        if score > best_score:
            best, best_score = quad, score
    if best is None:
        return None
    return _order_clockwise_portrait(best) / scale


def _coeffs(dst, src):
    A, b = [], []
    for (x, y), (X, Y) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -X * x, -X * y]); b.append(X)
        A.append([0, 0, 0, x, y, 1, -Y * x, -Y * y]); b.append(Y)
    return np.linalg.solve(np.array(A, float), np.array(b, float))


def warp_page(im: Image.Image, quad):
    dst = [(0, 0), (PAGE_W, 0), (PAGE_W, PAGE_H), (0, PAGE_H)]
    co = _coeffs(dst, [tuple(p) for p in quad])
    return im.transform((PAGE_W, PAGE_H), Image.PERSPECTIVE, tuple(co), Image.BICUBIC)


def apply_masks(page: Image.Image, boxes: dict) -> Image.Image:
    out = page.copy()
    d = ImageDraw.Draw(out)
    for x0, y0, x1, y1 in boxes.values():
        d.rectangle([x0 * PAGE_W, y0 * PAGE_H, x1 * PAGE_W, y1 * PAGE_H], fill=(0, 0, 0))
    return out


def overlay_boxes(page: Image.Image, boxes: dict) -> Image.Image:
    out = page.copy()
    d = ImageDraw.Draw(out)
    for name, (x0, y0, x1, y1) in boxes.items():
        d.rectangle([x0 * PAGE_W, y0 * PAGE_H, x1 * PAGE_W, y1 * PAGE_H], outline=(255, 0, 0), width=4)
        d.text((x0 * PAGE_W + 6, y0 * PAGE_H + 4), name, fill=(255, 0, 0))
    return out
