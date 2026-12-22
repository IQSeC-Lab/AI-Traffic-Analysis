#!/usr/bin/env python3
"""Measure how topology changes observable MARBLE task fingerprints.

All classifier inputs are derived from the anonymized PCAP representation.
Agent identifiers, call counts, and call boundaries are never used. Complete
task identifiers are grouped so that neither topology of a held-out task is
present during training.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-marble-topology")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold


ROOT = Path(__file__).resolve().parents[2]
INPUT = (ROOT / "MARBLE" / "multiagent_task_analysis" /
         "results_10categories_one_repeat" / "full_features.csv")
RESULTS = (ROOT / "MARBLE" / "multiagent_task_analysis" /
           "results_topology_structure")
FIGURES = ROOT / "paper" / "figures"
META = {"capture_id", "category", "task_id", "repetition_id", "topology", "group"}

FEATURE_SETS = {
    "3": ["total_packets", "total_bursts", "idle_time_fraction"],
    "6": [
        "total_packets", "task_duration", "packets_per_second",
        "total_bursts", "burst_bytes_median", "idle_time_fraction",
    ],
    "10": [
        "total_packets", "task_duration", "packets_per_second",
        "direction_changes", "total_bursts", "burst_packets_median",
        "burst_bytes_median", "burst_gap_median", "idle_time_fraction",
        "activity_episode_count",
    ],
}


def classifier(seed: int, **parameters) -> RandomForestClassifier:
    defaults = {
        "n_estimators": 150,
        "class_weight": "balanced",
        "random_state": seed,
        "n_jobs": 1,
        "max_features": "sqrt",
        "min_samples_leaf": 2,
    }
    defaults.update(parameters)
    return RandomForestClassifier(**defaults)


def tune(frame: pd.DataFrame, train: np.ndarray, features: list[str],
         label: str, seed: int) -> dict:
    inner = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=seed)
    search = GridSearchCV(
        classifier(seed),
        {"max_depth": [None, 12], "min_samples_leaf": [1, 2],
         "max_features": ["sqrt"]},
        scoring="balanced_accuracy", cv=inner, n_jobs=1, refit=True,
    )
    search.fit(frame.loc[train, features], frame.loc[train, label],
               groups=frame.loc[train, "group"])
    return search.best_params_


def topology_classification(frame: pd.DataFrame,
                            sets: dict[str, list[str]]) -> pd.DataFrame:
    rows = []
    outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=2026)
    for feature_set, features in sets.items():
        for fold, (train, test) in enumerate(
                outer.split(frame, frame.topology, groups=frame.group)):
            params = tune(frame, train, features, "topology", 3000 + fold)
            model = classifier(4000 + fold, **params).fit(
                frame.loc[train, features], frame.loc[train, "topology"])
            prediction = model.predict(frame.loc[test, features])
            rows.append({
                "experiment": "topology", "feature_set": feature_set,
                "direction": "graph-vs-star", "fold": fold,
                "balanced_accuracy": balanced_accuracy_score(
                    frame.loc[test, "topology"], prediction),
            })
    return pd.DataFrame(rows)


def task_fingerprinting(frame: pd.DataFrame,
                        sets: dict[str, list[str]]) -> pd.DataFrame:
    rows = []
    for feature_set, features in sets.items():
        for source, target in (("graph", "graph"), ("star", "star"),
                               ("graph", "star"), ("star", "graph")):
            source_frame = frame[frame.topology == source].reset_index(drop=True)
            target_frame = frame[frame.topology == target].reset_index(drop=True)
            outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=2026)
            for fold, (train, heldout) in enumerate(
                    outer.split(source_frame, source_frame.category,
                                groups=source_frame.group)):
                train_groups = set(source_frame.loc[train, "group"])
                test_groups = set(source_frame.loc[heldout, "group"])
                train_rows = source_frame.group.isin(train_groups)
                test_rows = target_frame.group.isin(test_groups)
                params = tune(source_frame, train, features, "category", 5000 + fold)
                model = classifier(6000 + fold, **params).fit(
                    source_frame.loc[train_rows, features],
                    source_frame.loc[train_rows, "category"])
                prediction = model.predict(target_frame.loc[test_rows, features])
                rows.append({
                    "experiment": "task", "feature_set": feature_set,
                    "direction": f"{source}-to-{target}", "fold": fold,
                    "balanced_accuracy": balanced_accuracy_score(
                        target_frame.loc[test_rows, "category"], prediction),
                })
    return pd.DataFrame(rows)


def plot(metrics: pd.DataFrame) -> None:
    metrics = metrics.copy()
    metrics["feature_set"] = metrics["feature_set"].astype(str)
    available = set(metrics["feature_set"])
    order = [value for value in ("3", "6", "10", "50", "100", "247")
             if value in available]
    labels = order
    x = np.arange(len(order))
    blue, orange = "#3579A8", "#D97732"
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.size": 12,
        "axes.labelsize": 14,
        "axes.titlesize": 15,
        "xtick.labelsize": 13,
        "ytick.labelsize": 13,
        "legend.fontsize": 11,
    })
    fig, axes = plt.subplots(1, 2, figsize=(10.2, 4.15))

    topology = (metrics[metrics.experiment == "topology"]
                .groupby("feature_set").balanced_accuracy.agg(["mean", "std"])
                .reindex(order))
    axes[0].bar(
        x, topology["mean"], yerr=topology["std"], capsize=4,
        error_kw={"elinewidth": 1.5, "capthick": 1.5},
        color=blue, edgecolor="white", linewidth=.7, alpha=.94, width=.66,
    )
    axes[0].axhline(.5, color="#5F6368", linestyle="--", linewidth=1.4,
                    label="Chance")
    axes[0].set_title("(a) Topology distinguishability", fontweight="semibold",
                      y=1.14, pad=0)
    axes[0].set_ylabel("Balanced accuracy")
    axes[0].legend(frameon=False, loc="upper left", handlelength=1.4,
                   borderaxespad=.35)

    task = metrics[metrics.experiment == "task"].copy()
    task["condition"] = np.where(
        task.direction.isin(["graph-to-graph", "star-to-star"]),
        "Within topology", "Across topologies")
    summary = (task.groupby(["feature_set", "condition"])
               .balanced_accuracy.agg(["mean", "std"]))
    width = .34
    for offset, condition, color in (
            (-width / 2, "Within topology", blue),
            (width / 2, "Across topologies", orange)):
        values = summary.xs(condition, level="condition").reindex(order)
        axes[1].bar(
            x + offset, values["mean"], width, yerr=values["std"],
            capsize=4, error_kw={"elinewidth": 1.5, "capthick": 1.5},
            color=color, edgecolor="white", linewidth=.7, alpha=.94,
            label=condition,
        )
    axes[1].axhline(.1, color="#5F6368", linestyle="--", linewidth=1.4,
                    label="Chance")
    axes[1].set_title("(b) Task-fingerprint transfer", fontweight="semibold",
                      y=1.14, pad=0)
    axes[1].legend(frameon=False, loc="lower center", ncol=3, fontsize=9.5,
                   bbox_to_anchor=(.5, 1.005), handlelength=1.3,
                   columnspacing=.9, borderaxespad=0)

    for axis in axes:
        axis.set_xticks(x, labels)
        axis.set_xlabel("Number of traffic features", labelpad=6)
        axis.set_ylim(0, 1.02)
        axis.set_yticks(np.arange(0, 1.01, .2))
        axis.tick_params(axis="both", width=1.1, length=4.5, pad=5)
        axis.grid(axis="y", color="#B8BDC3", alpha=.42, linewidth=.75)
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)
        axis.spines[["left", "bottom"]].set_linewidth(1.1)
    fig.tight_layout(w_pad=2.1)
    FIGURES.mkdir(parents=True, exist_ok=True)
    for suffix in ("pdf", "png"):
        fig.savefig(FIGURES / f"marble_topology_structure_effect.{suffix}",
                    dpi=400, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    frame = pd.read_csv(INPUT)
    sets = dict(FEATURE_SETS)
    sets["247"] = [column for column in frame.columns if column not in META]
    for name, features in sets.items():
        missing = sorted(set(features) - set(frame.columns))
        if missing:
            raise ValueError(f"Missing features for {name}: {missing}")
    topology = topology_classification(frame, sets)
    task = task_fingerprinting(frame, sets)
    metrics = pd.concat([topology, task], ignore_index=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(RESULTS / "topology_structure_folds.csv", index=False)
    summary = (metrics.groupby(["experiment", "feature_set", "direction"],
                               as_index=False)
               .balanced_accuracy.agg(["mean", "std"]).reset_index())
    summary.to_csv(RESULTS / "topology_structure_summary.csv", index=False)
    plot(metrics)
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
