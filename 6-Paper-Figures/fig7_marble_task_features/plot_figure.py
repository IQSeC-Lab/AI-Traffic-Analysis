#!/usr/bin/env python3
"""Top-10 Random Forest importance and MARBLE task-space visualization."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-marble-top10-rf")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Patch
from matplotlib.lines import Line2D
from sklearn.impute import SimpleImputer
from sklearn.manifold import TSNE
from sklearn.metrics import balanced_accuracy_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from run_incremental_analysis import classifier, feature_columns, outer_splits


ROOT = Path(__file__).resolve().parents[2]
ANALYSIS = ROOT / "MARBLE" / "multiagent_task_analysis"
INPUT = ANALYSIS / "results_10categories_one_repeat" / "full_features.csv"
PARAMETERS = (ANALYSIS / "results_cumulative_feature_analysis" /
              "selection_orders.csv")
RESULTS = ANALYSIS / "results_top10_rf_importance"
FIGURES = ROOT / "paper" / "figures"
FOREST_REPEATS = 10
TOP_K = 10
COLORS = {"graph": "#0072B2", "star": "#D55E00"}
FILLS = {"graph": "#D9EEF8", "star": "#FBE1CF"}
CATEGORIES = [
    "bargaining", "bugfix", "coding", "database", "debate",
    "deep_research", "legal_review", "medical_diagnosis", "research",
    "swe_bench",
]
CATEGORY_ID = {category: index for index, category in enumerate(CATEGORIES, 1)}
TSNE_SEED = 42
TSNE_PERPLEXITY = 25.0
WORKFLOW_TOP_K = 100
WORKFLOW_COUNTS = (10, 50, 100, 134)


def parameter_map() -> dict[tuple[str, int], dict]:
    frame = pd.read_csv(PARAMETERS)
    return {
        (row.topology, int(row.fold)): json.loads(row.best_parameters)
        for row in frame.itertuples(index=False)
    }


def evaluate(frame: pd.DataFrame) -> pd.DataFrame:
    features = feature_columns(frame)
    parameters = parameter_map()
    rows = []
    for topology_index, topology in enumerate(("graph", "star")):
        topology_frame = frame[frame.topology == topology].reset_index(drop=True)
        for fold, (train, _) in enumerate(outer_splits(topology_frame)):
            for repeat in range(FOREST_REPEATS):
                model = classifier(
                    91000 + 10000 * topology_index + 100 * fold + repeat,
                    n_jobs=-1, **parameters[(topology, fold)],
                ).fit(topology_frame.loc[train, features],
                      topology_frame.loc[train, "category"])
                for feature, value in zip(features, model.feature_importances_):
                    rows.append({
                        "topology": topology, "fold": fold, "repeat": repeat,
                        "feature": feature, "importance": float(value),
                    })
            print(f"completed {topology} fold {fold + 1}/5", flush=True)
    return pd.DataFrame(rows)


def is_workflow_feature(name: str) -> bool:
    """Select timing and coordination features rather than response volume."""
    exact = {
        "task_duration", "direction_changes",
        "total_bursts", "incoming_bursts", "outgoing_bursts",
        "incoming_burst_fraction", "outgoing_burst_fraction",
        "idle_gap_count", "idle_time_total", "idle_time_fraction",
        "idle_gap_max", "activity_episode_count",
        "first30_incoming_packets", "first30_outgoing_packets",
        "last30_incoming_packets", "last30_outgoing_packets",
    }
    prefixes = (
        "iat_", "incoming_iat_", "outgoing_iat_",
        "one_second_packet_count_",
        "burst_packets_", "incoming_burst_packets_",
        "outgoing_burst_packets_",
        "burst_duration_", "incoming_burst_duration_",
        "outgoing_burst_duration_", "burst_gap_",
        "activity_episode_packets_", "activity_episode_duration_",
        "activity_episode_incoming_fraction_",
        "progress_packet_fraction_",
    )
    return name in exact or name.startswith(prefixes)


def workflow_features(frame: pd.DataFrame) -> list[str]:
    selected = [
        name for name in feature_columns(frame) if is_workflow_feature(name)
    ]
    if len(selected) != 134:
        raise ValueError(
            f"Expected 134 workflow features, found {len(selected)}"
        )
    return selected


def evaluate_workflow(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rank and evaluate workflow-only features using training folds only."""
    features = workflow_features(frame)
    parameters = parameter_map()
    importance_rows: list[dict] = []
    accuracy_rows: list[dict] = []
    for topology_index, topology in enumerate(("graph", "star")):
        topology_frame = frame[frame.topology == topology].reset_index(drop=True)
        for fold, (train, test) in enumerate(outer_splits(topology_frame)):
            repeat_importances = []
            for repeat in range(FOREST_REPEATS):
                model = classifier(
                    31000 + 10000 * topology_index + 100 * fold + repeat,
                    n_jobs=-1, **parameters[(topology, fold)],
                ).fit(
                    topology_frame.loc[train, features],
                    topology_frame.loc[train, "category"],
                )
                repeat_importances.append(model.feature_importances_)
                for feature, value in zip(features, model.feature_importances_):
                    importance_rows.append({
                        "topology": topology,
                        "fold": fold,
                        "repeat": repeat,
                        "feature": feature,
                        "importance": float(value),
                    })
            mean_importance = np.mean(repeat_importances, axis=0)
            order = np.argsort(-mean_importance)
            for count in WORKFLOW_COUNTS:
                names = [features[index] for index in order[:count]]
                model = classifier(
                    41000 + 1000 * topology_index + 10 * fold + count,
                    n_jobs=-1, **parameters[(topology, fold)],
                ).fit(
                    topology_frame.loc[train, names],
                    topology_frame.loc[train, "category"],
                )
                prediction = model.predict(topology_frame.loc[test, names])
                accuracy_rows.append({
                    "topology": topology,
                    "fold": fold,
                    "feature_count": count,
                    "balanced_accuracy": balanced_accuracy_score(
                        topology_frame.loc[test, "category"], prediction
                    ),
                })
            print(
                f"completed workflow {topology} fold {fold + 1}/5",
                flush=True,
            )
    return pd.DataFrame(importance_rows), pd.DataFrame(accuracy_rows)


def rank(raw: pd.DataFrame) -> pd.DataFrame:
    summary = (raw.groupby(["topology", "feature"], as_index=False)
               .importance.agg(["mean", "median", "std"]).reset_index())
    ranked = []
    for topology in ("graph", "star"):
        data = (summary[summary.topology == topology]
                .sort_values(["mean", "median", "feature"],
                             ascending=[False, False, True])
                .head(TOP_K).copy())
        data["rank"] = np.arange(1, TOP_K + 1)
        ranked.append(data)
    return pd.concat(ranked, ignore_index=True)


def consensus_features(raw: pd.DataFrame,
                       count: int = WORKFLOW_TOP_K) -> list[str]:
    """Rank workflow features across both topologies and all training folds."""
    return (
        raw.groupby("feature").importance.mean()
        .sort_values(ascending=False)
        .head(count)
        .index.tolist()
    )


def task_embedding(frame: pd.DataFrame,
                   features: list[str]) -> np.ndarray:
    """Embed graph and star traces using workflow-only features."""
    values = make_pipeline(
        SimpleImputer(strategy="median"),
        StandardScaler(),
    ).fit_transform(frame[features].replace([np.inf, -np.inf], np.nan))
    return TSNE(
        n_components=2,
        perplexity=TSNE_PERPLEXITY,
        init="pca",
        learning_rate="auto",
        max_iter=1500,
        random_state=TSNE_SEED,
    ).fit_transform(values)


def plot(raw: pd.DataFrame, ranked: pd.DataFrame,
         frame: pd.DataFrame,
         workflow_raw: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    frame = (
        frame.sort_values(["topology", "category", "task_id"])
        .reset_index(drop=True)
    )
    if len(frame) != 300:
        raise ValueError(f"Expected 300 MARBLE task traces, found {len(frame)}")
    if set(frame["category"]) != set(CATEGORIES):
        raise ValueError("Unexpected MARBLE task-category set")
    embedding_features = consensus_features(workflow_raw)
    coordinates = task_embedding(frame, embedding_features)

    fig, (ax, tsne_ax) = plt.subplots(
        1, 2, figsize=(7.35, 3.70),
        gridspec_kw={"width_ratios": [1.02, 1.0]},
    )
    x = np.arange(1, TOP_K + 1)
    width = .28
    for topology, offset in (("graph", -width / 1.7),
                             ("star", width / 1.7)):
        ranking = ranked[ranked.topology == topology].sort_values("rank")
        values = [
            raw[(raw.topology == topology) & (raw.feature == feature)]
            .importance.to_numpy()
            for feature in ranking.feature
        ]
        boxes = ax.boxplot(
            values, positions=x + offset, widths=width,
            patch_artist=True, showfliers=True, whis=1.5,
            manage_ticks=False,
            boxprops={"linewidth": 1.05, "edgecolor": COLORS[topology]},
            whiskerprops={"linewidth": .95, "color": COLORS[topology]},
            capprops={"linewidth": .95, "color": COLORS[topology]},
            medianprops={"linewidth": 1.35, "color": "#222222"},
            flierprops={"marker": "+", "markersize": 3.5,
                        "markeredgecolor": COLORS[topology], "alpha": .65},
        )
        for box in boxes["boxes"]:
            box.set_facecolor(FILLS[topology])
        ax.scatter(
            x + offset, [np.mean(value) for value in values],
            s=11, color=COLORS[topology], zorder=4,
        )
    ax.set_xticks(x)
    ax.set_xlabel("Feature rank", fontsize=15.0)
    ax.set_ylabel("Feature importance", fontsize=15.0)
    ax.tick_params(axis="both", labelsize=13.4)
    ax.grid(axis="y", color="#D9D9D9", linewidth=.6, alpha=.75)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_title("(a) Feature importance", fontsize=15.2, pad=4)
    ax.legend(
        handles=[
            Patch(facecolor=FILLS["graph"], edgecolor=COLORS["graph"],
                  label="Graph"),
            Patch(facecolor=FILLS["star"], edgecolor=COLORS["star"],
                  label="Star"),
        ],
        frameon=False, ncol=2, loc="upper right", fontsize=11.5,
    )

    category_colors = plt.get_cmap("tab10").colors
    for topology, marker in (("graph", "o"), ("star", "^")):
        for category, category_id in CATEGORY_ID.items():
            selected = (
                frame["topology"].eq(topology)
                & frame["category"].eq(category)
            ).to_numpy()
            tsne_ax.scatter(
                coordinates[selected, 0],
                coordinates[selected, 1],
                s=24,
                marker=marker,
                color=category_colors[category_id - 1],
                edgecolor="#222222",
                linewidth=.35,
                alpha=.80,
                rasterized=True,
            )
    tsne_ax.set_title(
        "(b) Top-100 workflow features", fontsize=15.2, pad=4, loc="left"
    )
    tsne_ax.set_xlabel("t-SNE 1", fontsize=15.0)
    tsne_ax.set_ylabel("t-SNE 2", fontsize=15.0, labelpad=1)
    tsne_ax.tick_params(axis="both", labelsize=13.4)
    tsne_ax.grid(color="#D9D9D9", linewidth=.5, alpha=.40)
    tsne_ax.spines[["top", "right"]].set_visible(False)
    tsne_ax.legend(
        handles=[
            Line2D([0], [0], marker="o", linestyle="none",
                   markerfacecolor="#777777", markeredgecolor="#222222",
                   markersize=5.2, label="Graph"),
            Line2D([0], [0], marker="^", linestyle="none",
                   markerfacecolor="#777777", markeredgecolor="#222222",
                   markersize=5.4, label="Star"),
        ],
        frameon=False, ncol=2, loc="upper right",
        bbox_to_anchor=(1.0, 1.10), fontsize=11.5,
        handletextpad=.35, columnspacing=.8,
    )

    category_handles = [
        Line2D(
            [0], [0], marker="o", linestyle="none",
            markerfacecolor=category_colors[index - 1],
            markeredgecolor="#222222", markeredgewidth=.35,
            markersize=5.0, label=f"T{index}",
        )
        for index in range(1, 11)
    ]
    fig.legend(
        handles=category_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, -0.005),
        ncol=10,
        frameon=False,
        fontsize=11.2,
        handletextpad=.2,
        columnspacing=.55,
    )
    fig.subplots_adjust(
        left=.085, right=.992, top=.82, bottom=.23, wspace=.28
    )
    FIGURES.mkdir(parents=True, exist_ok=True)
    for suffix in ("pdf", "png"):
        fig.savefig(FIGURES / f"marble_top10_rf_feature_importance.{suffix}",
                    dpi=400, bbox_inches="tight")
    plt.close(fig)
    embedded = frame[
        ["capture_id", "category", "task_id", "repetition_id", "topology"]
    ].copy()
    embedded["category_id"] = embedded["category"].map(CATEGORY_ID)
    embedded[["tsne_1", "tsne_2"]] = coordinates
    return embedded, embedding_features


def main() -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    raw_path = RESULTS / "rf_importance_repeats.csv"
    raw = pd.read_csv(raw_path) if raw_path.exists() else evaluate(pd.read_csv(INPUT))
    if not raw_path.exists():
        raw.to_csv(raw_path, index=False)
    ranked = rank(raw)
    ranked.to_csv(RESULTS / "top10_feature_rank_mapping.csv", index=False)
    frame = pd.read_csv(INPUT)
    workflow_raw_path = RESULTS / "workflow_rf_importance_repeats.csv"
    workflow_accuracy_path = RESULTS / "workflow_feature_accuracy.csv"
    if workflow_raw_path.exists() and workflow_accuracy_path.exists():
        workflow_raw = pd.read_csv(workflow_raw_path)
        workflow_accuracy = pd.read_csv(workflow_accuracy_path)
    else:
        workflow_raw, workflow_accuracy = evaluate_workflow(frame)
        workflow_raw.to_csv(workflow_raw_path, index=False)
        workflow_accuracy.to_csv(workflow_accuracy_path, index=False)
    embedded, embedding_features = plot(
        raw, ranked, frame, workflow_raw
    )
    embedded.to_csv(RESULTS / "tsne_coordinates.csv", index=False)
    (RESULTS / "tsne_method.json").write_text(json.dumps({
        "input": str(INPUT.resolve()),
        "samples": int(len(frame)),
        "available_feature_count": int(len(feature_columns(frame))),
        "workflow_candidate_count": int(len(workflow_features(frame))),
        "embedding_feature_count": int(len(embedding_features)),
        "embedding_features": embedding_features,
        "feature_selection": (
            "highest mean workflow-only Random Forest impurity importance "
            "across graph and star training-fold models"
        ),
        "categories": CATEGORY_ID,
        "embedding_scope": "joint graph-and-star embedding",
        "preprocessing": ["median imputation", "standard scaling"],
        "tsne": {
            "perplexity": TSNE_PERPLEXITY,
            "init": "pca",
            "learning_rate": "auto",
            "max_iter": 1500,
            "random_state": TSNE_SEED,
        },
    }, indent=2))
    print(ranked[["topology", "rank", "feature", "mean"]].to_string(index=False))


if __name__ == "__main__":
    main()
