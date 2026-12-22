#!/usr/bin/env python3
"""Combined user--LLM traffic-characteristics figure for the paper."""

from pathlib import Path
import os

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-user-llm-combined")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np

import plot_category_response_cadence as cadence
import plot_representative_signatures as signatures


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "paper" / "figures"


def cadence_values():
    repetitions = {}
    for path in sorted(cadence.RAW.glob(f"M{cadence.MODEL}-C*-P*-S*.txt")):
        match = cadence.NAME_RE.match(path.name)
        if not match:
            continue
        value = cadence.median_response_iat(path)
        if value is not None and value > 0:
            key = (int(match.group(1)), int(match.group(2)))
            repetitions.setdefault(key, []).append(value)

    result = []
    for category in range(1, 7):
        result.append(
            np.asarray(
                [
                    np.median(samples)
                    for (cat, _), samples in repetitions.items()
                    if cat == category
                ]
            )
        )
    return result


def response_packet_series():
    grouped = {model: [] for model in signatures.MODEL_NAMES}
    for path in sorted(
        signatures.RAW.glob(f"M*-C6-P{signatures.PROMPT}-S*.txt")
    ):
        match = signatures.NAME_RE.match(path.name)
        if not match:
            continue
        trace = signatures.read_trace(path)
        if trace is not None:
            grouped[int(match.group(1))].append((path, trace))

    selected = {
        model: signatures.representative(items) for model, items in grouped.items()
    }
    xmax = int(np.ceil(max(item[1][0][-1] for item in selected.values())))
    edges = np.arange(0, xmax + signatures.WINDOW, signatures.WINDOW)
    centers = edges[:-1] + signatures.WINDOW / 2
    result = {}
    for model, (_, (times, _, _)) in selected.items():
        result[model], _ = np.histogram(times, bins=edges)
    return centers, result, xmax


def main():
    values = cadence_values()
    centers, packet_series, xmax = response_packet_series()

    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.size": 7,
            "axes.labelsize": 13,
            "axes.titlesize": 11,
            "xtick.labelsize": 12,
            "ytick.labelsize": 12,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )

    fig, (ax_cadence, ax_temporal) = plt.subplots(
        1,
        2,
        figsize=(7.16, 2.72),
        gridspec_kw={"width_ratios": [0.90, 1.40], "wspace": 0.24},
    )

    positions = np.arange(1, 7)
    violins = ax_cadence.violinplot(
        values,
        positions=positions,
        widths=0.62,
        showmeans=False,
        showmedians=False,
        showextrema=False,
    )
    for body, color in zip(violins["bodies"], cadence.COLORS):
        body.set_facecolor(color)
        body.set_edgecolor(color)
        body.set_alpha(0.22)
    boxes = ax_cadence.boxplot(
        values,
        positions=positions,
        widths=0.20,
        patch_artist=True,
        showfliers=False,
        medianprops={"color": "black", "linewidth": 1.1},
        whiskerprops={"color": "#444444", "linewidth": 0.8},
        capprops={"color": "#444444", "linewidth": 0.8},
    )
    for box, color in zip(boxes["boxes"], cadence.COLORS):
        box.set_facecolor(color)
        box.set_alpha(0.68)
        box.set_edgecolor(color)
    rng = np.random.default_rng(2026)
    for index, (category_values, color) in enumerate(
        zip(values, cadence.COLORS), 1
    ):
        jitter = rng.uniform(-0.065, 0.065, len(category_values))
        ax_cadence.scatter(
            index + jitter,
            category_values,
            s=9,
            color=color,
            edgecolor="white",
            linewidth=0.35,
            zorder=3,
        )
    ax_cadence.set_xticks(positions, [f"C{i}" for i in positions])
    ax_cadence.set_xlabel("Prompt category")
    ax_cadence.set_ylabel("Response gap (ms)")
    ax_cadence.set_title("(a) Prompt-category cadence", pad=4)
    ax_cadence.grid(axis="y", alpha=0.22)
    ax_cadence.spines[["top", "right"]].set_visible(False)

    colors = plt.get_cmap("tab10").colors
    handles = []
    for index, model in enumerate(sorted(packet_series)):
        color = colors[index]
        ax_temporal.step(
            centers,
            packet_series[model],
            where="mid",
            color=color,
            linewidth=1.15,
            alpha=0.95,
        )
        handles.append(
            Line2D([0], [0], color=color, linewidth=1.3, label=f"M{model}")
        )
    ax_temporal.set_xlim(0, 70)
    ax_temporal.set_ylim(bottom=0)
    ax_temporal.set_xlabel("Time since final request (s)")
    ax_temporal.set_ylabel("Response packets / 1 s")
    ax_temporal.set_title("(b) Model response signatures", pad=4)
    ax_temporal.grid(alpha=0.22)
    ax_temporal.spines[["top", "right"]].set_visible(False)
    ax_temporal.legend(
        handles=handles,
        loc="upper right",
        ncol=2,
        frameon=True,
        framealpha=0.88,
        facecolor="white",
        edgecolor="none",
        fontsize=8.7,
        handlelength=1.8,
        columnspacing=0.9,
        borderpad=0.35,
    )

    fig.subplots_adjust(left=0.09, right=0.995, bottom=0.20, top=0.92)
    OUT.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "pdf"):
        fig.savefig(
            OUT / f"user_llm_traffic_characteristics_combined.{extension}",
            dpi=500,
            bbox_inches="tight",
            pad_inches=0.025,
        )
    plt.close(fig)


if __name__ == "__main__":
    main()
