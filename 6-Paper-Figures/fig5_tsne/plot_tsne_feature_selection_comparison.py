#!/usr/bin/env python3
"""All-feature t-SNE views for both attacks (model and prompt-category).

Panel (a) uses the full 168-feature model-fingerprinting representation;
panel (b) uses the full 22-feature response-only category representation.

This is a descriptive visualization. Feature selection is supervised, so the
figure must not be interpreted as an independent estimate of attack accuracy.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.manifold import TSNE
from sklearn.metrics import silhouette_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


HERE = Path(__file__).resolve().parent
# Step 1 (common/extract_user_llm_features.py) writes the feature table here.
DEFAULT_FEATURES = HERE.parent / "features" / "user_llm_engineered_features_r100.csv"
# The order of the 168 model features and of the 22 response features, as
# used for the paper's figure (only the order is read, not any values).
DEFAULT_MODEL_RANKING = HERE / "model_feature_order.csv"
DEFAULT_CATEGORY_RANKING = HERE / "category_response_feature_order.csv"
DEFAULT_OUTPUT = HERE / "output"
OUTPUT_STEM = "user_llm_tsne_feature_selection_comparison"
RESULTS = HERE / "work"
SEED = 42


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare all-feature and top-ten-feature t-SNE embeddings."
    )
    parser.add_argument("--features", type=Path, default=DEFAULT_FEATURES)
    parser.add_argument("--model-ranking", type=Path, default=DEFAULT_MODEL_RANKING)
    parser.add_argument(
        "--category-ranking", type=Path, default=DEFAULT_CATEGORY_RANKING
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--perplexity", type=float, default=30.0)
    return parser.parse_args()


def ranked_features(path: Path) -> list[str]:
    ranking = pd.read_csv(path).sort_values("rank")
    if ranking["feature"].duplicated().any():
        raise ValueError(f"Duplicate features in ranking: {path}")
    return ranking["feature"].tolist()


def controlled_samples(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    # Same prompt for all ten models; retain all available repetitions.
    model = frame.loc[
        (frame["category"] == 6) & (frame["prompt_id"] == 51)
    ].copy()

    # Same model for all six categories; retain ten repetitions per prompt.
    category = frame.loc[
        (frame["model_id"] == 1) & (frame["sample_id"] <= 10)
    ].copy()

    if model["model_id"].nunique() != 10:
        raise ValueError("Model view does not contain all ten LLMs.")
    if category["category"].nunique() != 6:
        raise ValueError("Category view does not contain all six categories.")
    return model, category


def embed(
    frame: pd.DataFrame, features: list[str], perplexity: float
) -> tuple[np.ndarray, float]:
    missing = sorted(set(features) - set(frame.columns))
    if missing:
        raise ValueError(f"Missing ranked features: {missing}")
    values = make_pipeline(
        SimpleImputer(strategy="median"),
        StandardScaler(),
    ).fit_transform(frame[features])
    coordinates = TSNE(
        n_components=2,
        perplexity=perplexity,
        init="pca",
        learning_rate="auto",
        max_iter=1500,
        random_state=SEED,
    ).fit_transform(values)
    return coordinates, float(silhouette_score(values, frame["_label"]))


def draw(
    ax: plt.Axes,
    coordinates: np.ndarray,
    labels: np.ndarray,
    title: str,
    show_y_label: bool,
) -> None:
    classes = sorted(np.unique(labels))
    colors = plt.get_cmap("tab10").colors
    for index, label in enumerate(classes):
        selected = labels == label
        ax.scatter(
            coordinates[selected, 0],
            coordinates[selected, 1],
            s=15,
            color=colors[index % len(colors)],
            edgecolor="black",
            linewidth=0.22,
            alpha=0.76,
            rasterized=True,
        )
    ax.set_title(title, fontsize=13.5, pad=3)
    ax.set_xlabel("t-SNE 1", fontsize=12.5)
    if show_y_label:
        ax.set_ylabel("t-SNE 2", fontsize=12.5)
    ax.tick_params(labelsize=11.5)
    ax.grid(alpha=0.15, linewidth=0.45)

def legend_handles(labels: np.ndarray, prefix: str) -> list[Line2D]:
    classes = sorted(np.unique(labels))
    colors = plt.get_cmap("tab10").colors
    return [
        Line2D(
            [0],
            [0],
            marker="o",
            linestyle="none",
            markerfacecolor=colors[index % len(colors)],
            markeredgecolor="black",
            markeredgewidth=0.25,
            markersize=4.4,
            label=f"{prefix}{label}",
        )
        for index, label in enumerate(classes)
    ]


def main() -> None:
    args = arguments()
    frame = (
        pd.read_csv(args.features)
        .replace([np.inf, -np.inf], np.nan)
        .fillna(0.0)
    )
    model_features = ranked_features(args.model_ranking)
    category_ranking = ranked_features(args.category_ranking)
    # Model fingerprinting uses the established 168-feature representation.
    # Prompt-category fingerprinting is deliberately restricted to the 22
    # strict LLM-to-user response features, ordered by the M1 training-fold
    # consensus ranking produced by the all-repetition evaluation.
    category_features = category_ranking
    if len(category_features) != 22:
        raise ValueError(
            "Expected 22 response-only category features, found "
            f"{len(category_features)}")
    model, category = controlled_samples(frame)
    model["_label"] = model["model_id"].astype(int)
    category["_label"] = category["category"].astype(int)

    configurations = [
        ("model_all", model, model_features, "(a) Model Fingerprinting", "M", 5),
        (
            "category_all",
            category,
            category_features,
            "(b) Prompt Category Fingerprinting",
            "C",
            3,
        ),
    ]

    embeddings: dict[str, np.ndarray] = {}
    silhouettes: dict[str, float] = {}
    for name, subset, features, _title, _prefix, _columns in configurations:
        embeddings[name], silhouettes[name] = embed(
            subset, features, args.perplexity
        )

    plt.rcParams.update({
        "font.family": "sans-serif",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })
    fig, axes = plt.subplots(1, 2, figsize=(7.15, 3.35))
    for index, (
        name,
        subset,
        _features,
        title,
        prefix,
        columns,
    ) in enumerate(configurations):
        draw(
            axes.flat[index],
            embeddings[name],
            subset["_label"].to_numpy(),
            title,
            show_y_label=index == 0,
        )
    fig.legend(
        handles=legend_handles(model["_label"].to_numpy(), "M"),
        loc="lower center",
        bbox_to_anchor=(0.5, 0.11),
        ncol=10,
        frameon=False,
        fontsize=11.5,
        handletextpad=0.15,
        columnspacing=0.5,
    )
    fig.legend(
        handles=legend_handles(category["_label"].to_numpy(), "C"),
        loc="lower center",
        bbox_to_anchor=(0.5, 0.02),
        ncol=6,
        frameon=False,
        fontsize=12.5,
        handletextpad=0.2,
        columnspacing=0.8,
    )
    fig.subplots_adjust(
        left=0.09, right=0.99, top=0.88, bottom=0.36, wspace=0.20
    )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    for extension in ("pdf", "png"):
        fig.savefig(
            args.output_dir / f"{OUTPUT_STEM}.{extension}",
            dpi=400,
            bbox_inches="tight",
        )
        fig.savefig(
            RESULTS / f"{OUTPUT_STEM}.{extension}",
            dpi=400,
            bbox_inches="tight",
        )
    plt.close(fig)

    coordinate_rows = []
    for name, subset, features, _title, _prefix, _columns in configurations:
        rows = subset[
            ["filename", "model_id", "category", "prompt_id", "sample_id"]
        ].copy()
        rows.insert(0, "view", name)
        rows["feature_count"] = len(features)
        rows[["tsne_1", "tsne_2"]] = embeddings[name]
        coordinate_rows.append(rows)
    pd.concat(coordinate_rows, ignore_index=True).to_csv(
        RESULTS / "tsne_coordinates.csv", index=False
    )

    method = {
        "input": str(args.features),
        "model": {
            "control": "C6-P51",
            "all_feature_count": len(model_features),
            "samples": len(model),
        },
        "category": {
            "control": "M1; repetitions S001-S010 for every prompt",
            "traffic_view": "strict LLM-to-user response only",
            "all_feature_count": len(category_features),
            "samples": len(category),
        },
        "silhouette_in_standardized_input_space": silhouettes,
        "preprocessing": ["median imputation", "standard scaling"],
        "tsne": {
            "perplexity": args.perplexity,
            "init": "pca",
            "learning_rate": "auto",
            "max_iter": 1500,
            "random_state": SEED,
        },
        "interpretation": (
            "Descriptive supervised feature-selection comparison; not an "
            "independent estimate of classifier performance."
        ),
    }
    with (RESULTS / "method.json").open("w") as handle:
        json.dump(method, handle, indent=2)

    print(f"Model features: all={len(model_features)}")
    print(f"Category features: all={len(category_features)}")
    print("Silhouette scores in standardized input space:")
    for name, score in silhouettes.items():
        print(f"  {name}: {score:.4f}")
    print(args.output_dir / f"{OUTPUT_STEM}.pdf")


if __name__ == "__main__":
    main()
