#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""report.py — render a style profile (palette + tone curves) into one PNG.

Optional helper, only used for visualization. Requires matplotlib.

    python report.py example/style.json -o example/style_report.png
"""

import argparse
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def plot_palette(ax, palette):
    n = len(palette)
    for i, c in enumerate(palette):
        ax.add_patch(plt.Rectangle((i, 0), 1, 1, color=c["hex"]))
        ax.text(i + 0.5, 1.08, c["hex"], ha="center", va="bottom", fontsize=10,
                fontfamily="monospace")
        ax.text(i + 0.5, -0.12, f"{c['share']*100:.0f}%", ha="center", va="top",
                fontsize=9, color="#555")
    ax.set_xlim(0, n)
    ax.set_ylim(-0.2, 1.3)
    ax.axis("off")
    ax.set_title("Dominant palette", fontsize=12, pad=10)


def plot_curves(ax, curves):
    x = np.arange(256)
    ax.plot(x, x, color="#888", linestyle="--", linewidth=1, label="identity (no change)")
    for name, color in zip("RGB", ["#e5484d", "#30a46c", "#2f6fed"]):
        ax.plot(x, curves[name], color=color, linewidth=2, label=f"{name} channel")
    ax.set_xlim(0, 255)
    ax.set_ylim(0, 255)
    ax.set_xlabel("Input level")
    ax.set_ylabel("Output level")
    ax.set_title("Tone curves (per-channel inverse-CDF)", fontsize=12)
    ax.legend(loc="upper left", fontsize=9)
    ax.grid(alpha=0.25)


def main():
    p = argparse.ArgumentParser(description="Render a style profile into a PNG report.")
    p.add_argument("profile", help="path to style.json")
    p.add_argument("-o", "--out", default="style_report.png")
    args = p.parse_args()

    with open(args.profile, encoding="utf-8") as f:
        profile = json.load(f)

    print("channel means (R,G,B):", [round(profile["channel_means"][c], 1) for c in "RGB"])
    print("lab mean (L,a,b):", [round(v, 2) for v in profile["lab_stats"]["mean"]])

    fig, axes = plt.subplots(2, 1, figsize=(9, 8), gridspec_kw={"height_ratios": [1, 2.2]})
    plot_palette(axes[0], profile["palette"])
    plot_curves(axes[1], profile["tone_curves"])
    fig.tight_layout()
    fig.savefig(args.out, dpi=130)
    print(f"saved -> {args.out}")


if __name__ == "__main__":
    main()
