#!/usr/bin/env python3
"""Compact INFOCOM figure for topology transfer and partial visibility."""

from pathlib import Path
import os

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-marble-transfer-visibility")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
ANALYSIS = ROOT / "MARBLE" / "multiagent_task_analysis"
TRANSFER = (ANALYSIS / "results_topology_structure" /
            "topology_structure_averaged_folds.csv")
VISIBILITY = (ANALYSIS / "results_10categories_repeated_agent_visibility" /
              "repeated_visibility_summary.csv")
FIGURES = ROOT / "paper" / "figures"

BLUE = "#1877A9"
ORANGE = "#D76200"
GRAY = "#555555"
FEATURE_ORDER = ("3", "6", "10", "50", "100", "247")
FEATURE_LABELS = ("3", "6", "10", "50", "100", "All")
AGENT_COUNTS = (1, 2, 3, 4)


def transfer_summary(frame: pd.DataFrame) -> pd.DataFrame:
    task = frame[frame["experiment"] == "task"].copy()
    task["condition"] = np.where(
        task["direction"].isin(("graph-to-graph", "star-to-star")),
        "Within topology", "Across topologies",
    )
    return (task.groupby(["feature_set", "condition"], as_index=False)
            ["balanced_accuracy"].agg(["mean", "std"]).reset_index())


def style_axis(ax: plt.Axes) -> None:
    ax.set_ylim(5, 100)
    ax.set_yticks((10, 30, 50, 70, 90))
    ax.axhline(10, color=GRAY, linestyle="--", linewidth=1.25, zorder=1)
    ax.grid(axis="y", color="#C9CDD1", linewidth=.7, alpha=.65)
    ax.set_axisbelow(True)
    ax.tick_params(axis="both", labelsize=13, width=1.1, length=4, pad=3)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_linewidth(1.1)


def main() -> None:
    transfer = transfer_summary(pd.read_csv(TRANSFER))
    visibility = pd.read_csv(VISIBILITY)

    plt.rcParams.update({"font.family": "sans-serif"})
    fig, axes = plt.subplots(1, 2, figsize=(7.05, 3.35), sharey=True)
    width = .34

    x = np.arange(len(FEATURE_ORDER))
    for offset, condition, color in (
        (-width / 2, "Within topology", BLUE),
        (width / 2, "Across topologies", ORANGE),
    ):
        data = (transfer[transfer["condition"] == condition]
                .assign(feature_set=lambda value: value["feature_set"].astype(str))
                .set_index("feature_set").loc[list(FEATURE_ORDER)])
        axes[0].bar(
            x + offset, 100 * data["mean"], width,
            yerr=100 * data["std"], capsize=2.5,
            error_kw={"elinewidth": 1.05, "capthick": 1.05},
            color=color, edgecolor="white", linewidth=.45,
            label=condition, zorder=3,
        )
    axes[0].set_xticks(x, FEATURE_LABELS)
    axes[0].set_xlabel("Traffic features", fontsize=14.5, labelpad=5)
    axes[0].set_ylabel("Balanced accuracy (%)", fontsize=14.5, labelpad=5)
    axes[0].set_title("(a) Topology transfer", fontsize=15,
                      fontweight="semibold", pad=7)
    axes[0].legend(frameon=False, fontsize=10.8, loc="upper left",
                   handlelength=1.3, labelspacing=.25, borderaxespad=.35)

    x = np.arange(len(AGENT_COUNTS))
    for offset, topology, color in (
        (-width / 2, "graph", BLUE),
        (width / 2, "star", ORANGE),
    ):
        data = (visibility[visibility["topology"] == topology]
                .set_index("target_agent_count").loc[list(AGENT_COUNTS)])
        axes[1].bar(
            x + offset, 100 * data["balanced_accuracy_mean"], width,
            yerr=100 * data["balanced_accuracy_std"], capsize=2.5,
            error_kw={"elinewidth": 1.05, "capthick": 1.05},
            color=color, edgecolor="white", linewidth=.45,
            label=topology.title(), zorder=3,
        )
    axes[1].set_xticks(x, [str(value) for value in AGENT_COUNTS])
    axes[1].set_xlabel("Observed agents ($k$)", fontsize=14.5, labelpad=5)
    axes[1].set_title("(b) Agent visibility", fontsize=15,
                      fontweight="semibold", pad=7)
    axes[1].legend(frameon=False, fontsize=11.2, loc="upper left", ncol=2,
                   handlelength=1.3, columnspacing=.8, borderaxespad=.35)

    for ax in axes:
        style_axis(ax)

    fig.tight_layout(w_pad=.8)
    FIGURES.mkdir(parents=True, exist_ok=True)
    for suffix in ("pdf", "png"):
        fig.savefig(
            FIGURES / f"marble_topology_transfer_agent_visibility.{suffix}",
            dpi=400, bbox_inches="tight",
        )
    plt.close(fig)


if __name__ == "__main__":
    main()
