
import os, sys
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from formx import imaging


def synth(quad, size=(1200, 1600), bg=(205, 195, 170)):
    im = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(im)
    d.polygon([tuple(p) for p in quad], fill=(246, 246, 246))
    q = np.array(quad)
    for t in np.linspace(0.1, 0.9, 12):
        a = q[0] + (q[3] - q[0]) * t + (q[1] - q[0]) * 0.1
        b = q[1] + (q[2] - q[1]) * t - (q[1] - q[0]) * 0.1
        d.line([tuple(a), tuple(b)], fill=(30, 30, 30), width=4)
    return im


def close(found, quad, tol=25):
    found = np.array(found)
    return all(np.min(np.linalg.norm(found - np.array(p), axis=1)) < tol for p in quad)


def test_tilted_page_found():
    quad = [(250, 200), (950, 150), (1020, 1350), (200, 1400)]
    f = imaging.find_page(synth(quad))
    assert f is not None and close(f, quad)


def test_strong_rotation_and_landscape():
    quad = [(300, 500), (1000, 300), (1150, 1000), (450, 1200)]
    f = imaging.find_page(synth(quad))
    assert f is not None and close(f, quad)


def test_no_page_returns_none():
    assert imaging.find_page(Image.new("RGB", (800, 600), (128, 128, 128))) is None


def test_warp_shape_and_mask():
    quad = [(250, 200), (950, 150), (1020, 1350), (200, 1400)]
    im = synth(quad)
    page = imaging.warp_page(im, imaging.find_page(im))
    assert page.size == (imaging.PAGE_W, imaging.PAGE_H)
    masked = imaging.apply_masks(page, {"x": [0.1, 0.1, 0.5, 0.2]})
    a = np.asarray(masked)
    assert a[int(0.15 * imaging.PAGE_H), int(0.3 * imaging.PAGE_W)].sum() == 0
    assert a[int(0.6 * imaging.PAGE_H), int(0.3 * imaging.PAGE_W)].sum() > 0
