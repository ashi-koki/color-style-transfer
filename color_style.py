#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
color_style.py — extract a color style (palette + tone curves) from a reference
image and apply it to any other image.

Dependencies: Pillow + numpy only (no scipy / sklearn / matplotlib needed).

Usage:
    # 1) Extract a style profile from a reference image
    python color_style.py extract example/source.jpg -o example/style.json

    # 2) Apply that style to a new image (default: `lab` — see METHODS below)
    python color_style.py apply example/test.jpg example/style.json -o out.jpg

    # 3) One-step shortcut: extract + apply
    python color_style.py transfer example/source.jpg example/test.jpg -o out.jpg

    # 4) Just print the dominant palette
    python color_style.py palette example/source.jpg --colors 6

METHODS (--method):
    lab     (default)  Luminance histogram matching + chroma (a,b) mean/std in
             Lab space. Smooth, avoids the color fringing/speckles that can come
             from matching R/G/B independently. Recommended for most images.
    curves  Exact per-channel R/G/B histogram matching. Most faithful to the
             reference's per-channel tone curves, but can produce colored
             speckles along high-contrast edges.
    stats   Pure Reinhard transfer (match mean/std of L,a,b). Softest.

OPTIONAL PARAMETERS:
    --strength  0.0~1.0   Blend toward the result (1.0 = full). Default 1.0.
    --harmonize 0~100     Percentage. After styling, gently pull every color
             toward its nearest palette color (edge-preserving) to reduce harsh
             color contrast between large blocks. 0 = off (default).

As a library:
    import color_style as cs
    profile = cs.extract_profile("example/source.jpg")
    cs.apply_profile("example/test.jpg", profile, "out.jpg",
                     method="lab", strength=1.0, harmonize=0.0)
"""

import argparse
import json
import os

import numpy as np
from PIL import Image, ImageFilter

CHANNELS = "RGB"


# --------------------------------------------------------------------------- #
# Basic I/O
# --------------------------------------------------------------------------- #
def load_rgb(path):
    """Open any image and return it as an RGB-mode PIL image."""
    with Image.open(path) as im:
        return im.convert("RGB")


def to_array(im):
    """PIL RGB image -> float32 ndarray of shape (H, W, 3), values 0..255."""
    return np.asarray(im, dtype=np.float32)


# --------------------------------------------------------------------------- #
# 1) Palette: dominant colors via K-Means
# --------------------------------------------------------------------------- #
def _kmeans(pixels, k, rng, max_iter=50):
    """K-Means on (N,3) float32 pixels. K-Means++ init. Returns (centroids, labels)."""
    n = pixels.shape[0]
    centroids = [pixels[rng.integers(0, n)]]
    for _ in range(1, k):
        d2 = ((pixels[:, None, :] - np.array(centroids)[None, :, :]) ** 2).sum(axis=2).min(axis=1)
        p = d2 / (d2.sum() + 1e-12)
        centroids.append(pixels[rng.choice(n, p=p)])
    centroids = np.array(centroids, dtype=np.float32)

    labels = np.zeros(n, dtype=np.int64)
    for _ in range(max_iter):
        d2 = ((pixels[:, None, :] - centroids[None, :, :]) ** 2).sum(axis=2)
        new_labels = d2.argmin(axis=1)
        for j in range(k):
            mask = new_labels == j
            if mask.any():
                centroids[j] = pixels[mask].mean(axis=0)
        if (new_labels == labels).all():
            break
        labels = new_labels
    return centroids, labels


def extract_palette(arr, k=6, seed=0):
    """Return the dominant palette, sorted by share: [{'hex','rgb','share'}, ...]."""
    flat = arr.reshape(-1, 3)
    max_pix = 20000
    if flat.shape[0] > max_pix:
        idx = np.linspace(0, flat.shape[0] - 1, max_pix).astype(int)
        flat = flat[idx]
    rng = np.random.default_rng(seed)
    cents, labels = _kmeans(flat, k, rng)
    counts = np.bincount(labels, minlength=k).astype(np.float64)
    order = np.argsort(-counts)

    palette = []
    for c, p in zip(cents[order], counts[order] / counts.sum()):
        rgb = np.clip(np.round(c).astype(int), 0, 255)
        palette.append({
            "hex": "#{:02X}{:02X}{:02X}".format(*rgb),
            "rgb": rgb.tolist(),
            "share": round(float(p), 4),
        })
    return palette


# --------------------------------------------------------------------------- #
# 2) Tone curves: per-channel inverse-CDF LUTs used for histogram matching
# --------------------------------------------------------------------------- #
def _inverse_cdf(cdf_norm, n=256):
    """Inverse of a normalized CDF: inv[q] = smallest level with cdf >= q/(n-1)."""
    inv = np.empty(n, dtype=np.float64)
    levels = np.arange(n, dtype=np.float64)
    for q in range(n):
        t = q / (n - 1.0)
        j = np.searchsorted(cdf_norm, t, side="left")
        inv[q] = levels[min(int(j), n - 1)]
    return inv


def extract_tone_curves(arr):
    """Return (tone_curves, cdfs). tone_curves[c] is a 256-entry color curve for R/G/B."""
    curves, cdfs = {}, {}
    for i, name in enumerate(CHANNELS):
        ch = arr[..., i].ravel().astype(np.uint8)
        hist = np.bincount(ch, minlength=256).astype(np.float64)
        cdf = np.cumsum(hist)
        cdf_norm = cdf / cdf[-1] if cdf[-1] > 0 else np.ones(256)
        curves[name] = _inverse_cdf(cdf_norm).tolist()
        cdfs[name] = cdf_norm.tolist()
    return curves, cdfs


def _extract_l_curve(arr):
    """Luminance (Lab L) inverse CDF, used by the `lab` method."""
    L = _rgb_to_lab(arr / 255.0)[..., 0]                      # 0..100
    Li = np.clip(np.round(L / 100.0 * 255.0).astype(np.uint8), 0, 255)
    hist = np.bincount(Li.ravel(), minlength=256).astype(np.float64)
    cdf = np.cumsum(hist)
    cdf_norm = cdf / cdf[-1] if cdf[-1] > 0 else np.ones(256)
    return _inverse_cdf(cdf_norm).tolist()


# --------------------------------------------------------------------------- #
# 3) Lab color-space helpers
# --------------------------------------------------------------------------- #
_SRGB2XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                      [0.2126729, 0.7151522, 0.0721750],
                      [0.0193339, 0.1191920, 0.9503041]])
_XYZ2SRGB = np.array([[3.2404542, -1.5371385, -0.4985314],
                      [-0.9692660, 1.8760108, 0.0415560],
                      [0.0556434, -0.2040259, 1.0572252]])
_WHITE = np.array([0.95047, 1.0, 1.08883])


def _rgb_to_lab(rgb01):
    """rgb01: (..., 3) in 0..1 -> Lab."""
    lin = np.where(rgb01 > 0.04045, ((rgb01 + 0.055) / 1.055) ** 2.4, rgb01 / 12.92)
    xyz = lin @ _SRGB2XYZ.T / _WHITE
    d = 6.0 / 29.0
    f = np.where(xyz > d ** 3, np.cbrt(xyz), xyz / (3 * d * d) + 4.0 / 29.0)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def _lab_to_rgb(lab):
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    d = 6.0 / 29.0
    finv = lambda t: np.where(t > d, t ** 3, 3 * d * d * (t - 4.0 / 29.0))
    xyz = np.stack([finv(fx), finv(fy), finv(fz)], axis=-1) * _WHITE
    rgb = xyz @ _XYZ2SRGB.T
    rgb = np.clip(rgb, 0, 1)
    return np.where(rgb > 0.0031308, 1.055 * rgb ** (1 / 2.4) - 0.055, 12.92 * rgb)


def lab_stats(arr):
    lab = _rgb_to_lab(arr.reshape(-1, 3) / 255.0)
    return {"mean": lab.mean(axis=0).tolist(), "std": lab.std(axis=0).tolist()}


# --------------------------------------------------------------------------- #
# Extract / apply
# --------------------------------------------------------------------------- #
def extract_profile(ref_path, k=6, seed=0):
    """Extract the full style profile (palette + tone curves + Lab stats)."""
    im = load_rgb(ref_path)
    arr = to_array(im)
    curves, _ = extract_tone_curves(arr)
    curves["L"] = _extract_l_curve(arr)
    means = {c: float(arr[..., i].mean()) for i, c in enumerate(CHANNELS)}
    return {
        "reference": os.path.basename(ref_path),
        "size": list(im.size),
        "palette": extract_palette(arr, k=k, seed=seed),
        "tone_curves": curves,
        "channel_means": means,
        "lab_stats": lab_stats(arr),
    }


def _apply_curves(src, profile):
    """Per-channel RGB histogram matching (most faithful, can produce speckles)."""
    curves = profile["tone_curves"]
    out = np.empty_like(src)
    for i, name in enumerate(CHANNELS):
        ch = src[..., i].astype(np.uint8)
        hist = np.bincount(ch.ravel(), minlength=256).astype(np.float64)
        cdf = np.cumsum(hist)
        cdf_norm = cdf / cdf[-1] if cdf[-1] > 0 else np.ones(256)
        rank = cdf_norm[ch]                                 # per-pixel percentile 0..1
        inv = np.asarray(curves[name], dtype=np.float64)    # ref inverse CDF (curve)
        idx = np.clip(np.round(rank * 255).astype(np.int64), 0, 255)
        out[..., i] = inv[idx]
    return out


def _apply_stats(src, profile):
    """Reinhard transfer: match Lab mean/std for L, a and b."""
    stats = profile["lab_stats"]
    ref_mean = np.asarray(stats["mean"])
    ref_std = np.asarray(stats["std"])
    lab = _rgb_to_lab(src / 255.0)
    src_mean = lab.mean(axis=(0, 1))
    src_std = lab.std(axis=(0, 1))
    ratio = np.divide(ref_std, src_std, out=np.ones_like(ref_std), where=src_std > 1e-4)
    lab_t = (lab - src_mean) * ratio + ref_mean
    return _lab_to_rgb(lab_t) * 255.0


def _apply_lab(src, profile):
    """Luminance histogram matching + chroma (a,b) Reinhard transfer. Speckle-free."""
    curves = profile["tone_curves"]
    stats = profile["lab_stats"]
    ref_mean = np.asarray(stats["mean"])
    ref_std = np.asarray(stats["std"])

    lab = _rgb_to_lab(src / 255.0)
    out = lab.copy()

    # Luminance: histogram matching (transfers the tone curve)
    if "L" in curves:
        L = lab[..., 0]
        Li = np.clip(np.round(L / 100.0 * 255.0).astype(np.uint8), 0, 255)
        hist = np.bincount(Li.ravel(), minlength=256).astype(np.float64)
        cdf = np.cumsum(hist)
        cdf_norm = cdf / cdf[-1] if cdf[-1] > 0 else np.ones(256)
        rank = cdf_norm[Li]
        l_curve = np.asarray(curves["L"], dtype=np.float64)
        idx = np.clip(np.round(rank * 255).astype(np.int64), 0, 255)
        out[..., 0] = l_curve[idx] / 255.0 * 100.0
    else:
        out[..., 0] = (lab[..., 0] - lab[..., 0].mean()) * (
            ref_std[0] / lab[..., 0].std()) + ref_mean[0]

    # Chroma: Reinhard mean/std on a and b (transfers the color cast, e.g. cyan)
    for i in (1, 2):
        ch = lab[..., i]
        ratio = ref_std[i] / (ch.std() + 1e-4)
        out[..., i] = (ch - ch.mean()) * ratio + ref_mean[i]

    return _lab_to_rgb(out) * 255.0


def _harmonize(src_rgb, profile, strength):
    """Pull every color toward its nearest palette color (edge-preserving).

    Reduces harsh contrast between large color blocks by snapping colors toward
    the style's own colors, while smoothing the pull field so adjacent regions
    stay locally plausible (no hard posterize).
    """
    if strength <= 0:
        return src_rgb
    pal = np.array([c["rgb"] for c in profile.get("palette", [])], dtype=np.float32)
    if len(pal) == 0:
        return src_rgb

    pal_lab = _rgb_to_lab(pal / 255.0)
    src_lab = _rgb_to_lab(src_rgb / 255.0)
    h, w = src_lab.shape[:2]

    flat = src_lab.reshape(-1, 3).astype(np.float32)
    d2 = ((flat[:, None, :] - pal_lab[None, :, :]) ** 2).sum(-1)
    target_lab = pal_lab[d2.argmin(-1)].reshape(h, w, 3)

    # Smooth the pull field at low resolution (fast) then upsample, so the
    # palette assignment changes gradually across regions rather than abruptly.
    target_rgb = np.clip(_lab_to_rgb(target_lab) * 255.0, 0, 255).astype(np.uint8)
    big = max(h, w)
    scale = 512.0 / big if big > 512 else 1.0
    sh, sw = int(round(h * scale)), int(round(w * scale))
    small = Image.fromarray(target_rgb).resize((sw, sh), Image.LANCZOS)
    radius = max(1.0, (min(h, w) / 120.0) * scale)
    small = small.filter(ImageFilter.GaussianBlur(radius))
    blurred_rgb = np.asarray(small.resize((w, h), Image.BILINEAR), dtype=np.float32) / 255.0
    target_lab_smooth = _rgb_to_lab(blurred_rgb)

    out_lab = src_lab + strength * (target_lab_smooth - src_lab)
    return np.clip(_lab_to_rgb(out_lab) * 255.0, 0, 255)


def apply_profile(src_path, profile, dst_path, method="lab", strength=1.0, harmonize=0.0):
    """Apply a style profile to an image and save it.

    method: 'lab' (default) | 'curves' | 'stats'
    strength: 0..1  (blend with the original)
    harmonize: 0..1  (palette pull strength; CLI passes this as 0..100)
    """
    src = to_array(load_rgb(src_path))
    if method == "lab":
        out = _apply_lab(src, profile)
    elif method == "curves":
        out = _apply_curves(src, profile)
    elif method == "stats":
        out = _apply_stats(src, profile)
    else:
        raise ValueError(f"unknown method: {method} (use 'lab', 'curves' or 'stats')")

    if harmonize > 0:
        out = _harmonize(out, profile, harmonize)
    if strength < 1.0:
        out = src * (1 - strength) + out * strength
    out = np.clip(out, 0, 255).astype(np.uint8)
    Image.fromarray(out, "RGB").save(dst_path)
    return dst_path


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _cmd_extract(args):
    profile = extract_profile(args.ref, k=args.colors)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)
    print(f"Style profile -> {args.out}")
    print("Palette (by share):")
    for c in profile["palette"]:
        print(f"  {c['hex']}  {c['rgb']}  {c['share']*100:.1f}%")


def _cmd_apply(args):
    with open(args.profile, encoding="utf-8") as f:
        profile = json.load(f)
    apply_profile(args.src, profile, args.out, method=args.method,
                  strength=args.strength, harmonize=args.harmonize / 100.0)
    print(f"Styled -> {args.out}  (method={args.method}, strength={args.strength}, "
          f"harmonize={args.harmonize}%)")


def _cmd_transfer(args):
    profile = extract_profile(args.ref, k=args.colors)
    apply_profile(args.input, profile, args.out, method=args.method,
                  strength=args.strength, harmonize=args.harmonize / 100.0)
    print(f"Styled -> {args.out}  (ref={args.ref}, method={args.method}, "
          f"harmonize={args.harmonize}%)")


def _cmd_palette(args):
    profile = extract_profile(args.ref, k=args.colors)
    for c in profile["palette"]:
        print(f"{c['hex']}  {c['rgb']}  {c['share']*100:.1f}%")


def _add_apply_args(p):
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--method", choices=["lab", "curves", "stats"], default="lab")
    p.add_argument("--strength", type=float, default=1.0)
    p.add_argument("--harmonize", type=float, default=0.0,
                   help="0-100 (percent). Pull colors toward the nearest palette color.")


def main():
    p = argparse.ArgumentParser(
        description="Extract a color style (palette + tone curves) and apply it to any image."
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("extract", help="extract a style profile from a reference image")
    e.add_argument("ref")
    e.add_argument("-o", "--out", default="style.json")
    e.add_argument("--colors", type=int, default=6)
    e.set_defaults(func=_cmd_extract)

    a = sub.add_parser("apply", help="apply a style profile to a target image")
    a.add_argument("src")
    a.add_argument("profile")
    _add_apply_args(a)
    a.set_defaults(func=_cmd_apply)

    t = sub.add_parser("transfer", help="extract + apply in one step")
    t.add_argument("ref")
    t.add_argument("input")
    _add_apply_args(t)
    t.add_argument("--colors", type=int, default=6)
    t.set_defaults(func=_cmd_transfer)

    pl = sub.add_parser("palette", help="print the dominant palette")
    pl.add_argument("ref")
    pl.add_argument("--colors", type=int, default=6)
    pl.set_defaults(func=_cmd_palette)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
