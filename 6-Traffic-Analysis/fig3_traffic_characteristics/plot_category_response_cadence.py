#!/usr/bin/env python3
"""Response-packet timing by prompt category for one fixed LLM."""

from pathlib import Path
import os
import re

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-category-cadence")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "MaLLM" / "raw_data"
OUT = ROOT / "paper" / "figures"
MODEL = 1
NAME_RE = re.compile(r"M1-C(\d+)-P(\d+)-S\d+\.txt$")
COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9"]


def median_response_iat(path: Path):
    timestamps = []
    with path.open() as handle:
        for line in handle:
            if line.startswith("#"):
                continue
            fields = line.rstrip().split("\t")
            if len(fields) < 7:
                continue
            try:
                timestamp, frame_size = float(fields[1]), int(fields[4])
            except ValueError:
                continue
            if fields[5] == "TCP" and frame_size > 74 and fields[2].endswith(".2"):
                timestamps.append(timestamp)
    if len(timestamps) < 2:
        return None
    return float(np.median(np.diff(np.sort(timestamps))) * 1000.0)


def main():
    repetitions = {}
    for path in sorted(RAW.glob(f"M{MODEL}-C*-P*-S*.txt")):
        match = NAME_RE.match(path.name)
        if not match:
            continue
        value = median_response_iat(path)
        if value is not None and value > 0:
            key = (int(match.group(1)), int(match.group(2)))
            repetitions.setdefault(key, []).append(value)

    # One value per distinct prompt: median response gap over its repetitions.
    values = []
    for category in range(1, 7):
        category_values = [
            np.median(samples) for (cat, _), samples in repetitions.items()
            if cat == category
        ]
        values.append(np.asarray(category_values))

    fig, ax = plt.subplots(figsize=(8.8, 5.8))
    violins = ax.violinplot(values, positions=np.arange(1, 7), widths=.78,
                            showmeans=False, showmedians=False, showextrema=False)
    for body, color in zip(violins["bodies"], COLORS):
        body.set_facecolor(color); body.set_edgecolor(color); body.set_alpha(.22)
    boxes = ax.boxplot(values, positions=np.arange(1, 7), widths=.25,
                       patch_artist=True, showfliers=False,
                       medianprops={"color": "black", "linewidth": 1.6},
                       whiskerprops={"color": "#444"}, capprops={"color": "#444"})
    for box, color in zip(boxes["boxes"], COLORS):
        box.set_facecolor(color); box.set_alpha(.68); box.set_edgecolor(color)
    rng = np.random.default_rng(2026)
    for index, (category_values, color) in enumerate(zip(values, COLORS), 1):
        jitter = rng.uniform(-.075, .075, len(category_values))
        ax.scatter(index + jitter, category_values, s=21, color=color,
                   edgecolor="white", linewidth=.45, zorder=3)
    ax.set_xlabel("Prompt category", fontsize=20)
    ax.set_ylabel("Response gap (ms)", fontsize=20)
    ax.set_xticks(range(1, 7), [f"C{i}" for i in range(1, 7)])
    ax.tick_params(axis="both", labelsize=18)
    ax.grid(axis="y", alpha=.23)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    OUT.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"user_llm_category_response_cadence.{ext}", dpi=400,
                    bbox_inches="tight")
        fig.savefig(OUT / f"user_llm_category_response_cadence_compact.{ext}",
                    dpi=400, bbox_inches="tight")
    plt.close(fig)
    print({f"C{i}": {"prompts": len(v), "median_ms": float(np.median(v))}
           for i, v in enumerate(values, 1)})


if __name__ == "__main__":
    main()
