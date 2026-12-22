#!/usr/bin/env python3
"""Evaluate model-fingerprinting scalability with one matched protocol.

All candidate models come from the same scalability capture batch and execute
the same ten code-generation prompts with ten repetitions.  The experiment
uses the paper's 168-feature representation, 500-tree Random Forest, and five
prompt-grouped folds used by the ten-model evaluation.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-user-llm-scalability")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, balanced_accuracy_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import Pipeline


HERE = Path(__file__).resolve().parent
ENGINEERED_FEATURES = HERE / "work" / "scalability_engineered_features.csv"
FEATURE_CATALOG = HERE.parent / "common" / "feature_catalog.csv"
LEGACY_FEATURES = HERE / "work" / "scalability_35features"
RESULTS = HERE / "work" / "results"
FIGURES = HERE / "output"

SEED = 2026
MODEL_COUNTS = (5, 10, 15, 20)
SUBSET_REPEATS = 20
N_FOLDS = 5
N_TREES = 500


def load_matched_data() -> pd.DataFrame:
    if not ENGINEERED_FEATURES.exists():
        raise FileNotFoundError(
            f"{ENGINEERED_FEATURES} is missing; run extract_matched_features.py"
        )
    frame = pd.read_csv(ENGINEERED_FEATURES)
    feature_names = pd.read_csv(FEATURE_CATALOG)["feature"].tolist()
    missing = sorted(set(feature_names) - set(frame.columns))
    if missing:
        raise ValueError(f"Missing matched features: {missing}")
    frame = frame.loc[frame["category"].astype(int) == 2].copy()
    frame["model_id"] = frame["model_id"].astype(int)
    frame["prompt_id"] = frame["prompt_id"].astype(int)
    frame["repetition_id"] = frame["sample_id"].astype(int)
    frame["source"] = "scalability"
    frame["features"] = list(
        frame[feature_names].apply(pd.to_numeric, errors="coerce").to_numpy(float)
    )
    counts = frame.groupby(["model_id", "prompt_id"]).size()
    if not (counts == 10).all() or len(counts) != 200:
        raise ValueError("The matched dataset is not balanced at 10 repetitions per cell")
    if frame.duplicated(["model_id", "prompt_id", "repetition_id"]).any():
        raise ValueError("Duplicate trace identity detected")
    return frame


def load_35feature_data() -> pd.DataFrame:
    """Load the legacy 35-feature representation for the same 2,000 traces."""
    rows: list[dict[str, object]] = []
    for model in range(1, 21):
        for prompt in range(1, 11):
            for repetition in range(1, 11):
                path = LEGACY_FEATURES / (
                    f"M{model}-C2-P{prompt}-S{repetition:03d}.json"
                )
                with path.open() as handle:
                    payload = json.load(handle)
                values = np.asarray(payload[0]["features"], dtype=float)
                if len(values) != 35:
                    raise ValueError(f"Expected 35 features in {path}")
                rows.append({
                    "model_id": model,
                    "prompt_id": prompt,
                    "repetition_id": repetition,
                    "source": "scalability",
                    "features": values,
                })
    return pd.DataFrame(rows)


def model_subsets(models: np.ndarray) -> dict[int, list[tuple[int, ...]]]:
    rng = np.random.default_rng(SEED)
    output: dict[int, list[tuple[int, ...]]] = {}
    for count in MODEL_COUNTS:
        if count == len(models):
            output[count] = [tuple(models)] * SUBSET_REPEATS
            continue
        seen: set[tuple[int, ...]] = set()
        while len(seen) < SUBSET_REPEATS:
            seen.add(tuple(sorted(rng.choice(models, count, replace=False).tolist())))
        output[count] = sorted(seen)
    return output


def prompt_folds(frame: pd.DataFrame) -> list[tuple[set[int], set[int]]]:
    splitter = StratifiedGroupKFold(
        n_splits=N_FOLDS, shuffle=True, random_state=SEED
    )
    labels = frame.model_id.to_numpy()
    prompts = frame.prompt_id.to_numpy()
    folds = []
    for train, test in splitter.split(frame, labels, groups=prompts):
        folds.append((set(prompts[train].tolist()), set(prompts[test].tolist())))
    return folds


def evaluate(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    models = np.sort(frame.model_id.unique())
    prompts = np.sort(frame.prompt_id.unique())
    subsets = model_subsets(models)
    folds = prompt_folds(frame)
    feature_matrix = np.vstack(frame.features.to_numpy())
    labels = frame.model_id.to_numpy()
    prompt_labels = frame.prompt_id.to_numpy()
    rows: list[dict] = []

    for count in MODEL_COUNTS:
        for subset_repeat, selected in enumerate(subsets[count]):
            selected_mask = np.isin(labels, selected)
            for fold, (training_prompts, testing_prompts) in enumerate(folds):
                train = (selected_mask & np.isin(prompt_labels,
                                                  list(training_prompts)))
                test = (selected_mask & np.isin(prompt_labels,
                                                 list(testing_prompts)))
                overlap = set(prompt_labels[train]) & set(prompt_labels[test])
                if overlap:
                    raise AssertionError(f"Prompt leakage in fold {fold}: {overlap}")
                classifier = Pipeline(
                    [
                        ("imputer", SimpleImputer(
                            strategy="constant", fill_value=0.0
                        )),
                        ("classifier", RandomForestClassifier(
                            n_estimators=N_TREES,
                            criterion="gini",
                            max_features="sqrt",
                            max_depth=None,
                            min_samples_leaf=1,
                            min_samples_split=2,
                            bootstrap=True,
                            class_weight="balanced",
                            random_state=(SEED + 10000 * count +
                                          100 * subset_repeat + fold),
                            n_jobs=-1,
                        )),
                    ]
                )
                classifier.fit(feature_matrix[train], labels[train])
                predicted = classifier.predict(feature_matrix[test])
                rows.append({
                    "model_count": count,
                    "subset_repeat": subset_repeat,
                    "fold": fold,
                    "models": ";".join(f"M{value}" for value in selected),
                    "training_prompts": ";".join(map(str, sorted(training_prompts))),
                    "testing_prompts": ";".join(map(str, sorted(testing_prompts))),
                    "train_samples": int(train.sum()),
                    "test_samples": int(test.sum()),
                    "accuracy": accuracy_score(labels[test], predicted),
                    "balanced_accuracy": balanced_accuracy_score(
                        labels[test], predicted
                    ),
                })
        print(f"Completed {count}-model condition", flush=True)

    folds_frame = pd.DataFrame(rows)
    run_means = (folds_frame.groupby(
        ["model_count", "subset_repeat", "models"], as_index=False
    ).agg(
        accuracy=("accuracy", "mean"),
        balanced_accuracy=("balanced_accuracy", "mean"),
    ))
    summary = (run_means.groupby("model_count", as_index=False).agg(
        accuracy_mean=("accuracy", "mean"),
        accuracy_std=("accuracy", "std"),
        balanced_accuracy_mean=("balanced_accuracy", "mean"),
        balanced_accuracy_std=("balanced_accuracy", "std"),
        runs=("accuracy", "size"),
    ))
    summary["accuracy_ci95"] = (
        1.96 * summary.accuracy_std / np.sqrt(summary.runs)
    )
    summary["chance_accuracy"] = 1.0 / summary.model_count
    return folds_frame, run_means.merge(summary, on="model_count", how="left")


def make_summary(run_results: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "model_count", "accuracy_mean", "accuracy_std", "accuracy_ci95",
        "balanced_accuracy_mean", "balanced_accuracy_std", "runs",
        "chance_accuracy",
    ]
    return run_results[columns].drop_duplicates().sort_values("model_count")


def plot(
    summary: pd.DataFrame,
    robustness: pd.DataFrame | None = None,
    legacy: pd.DataFrame | None = None,
) -> None:
    """Plot scalability alone or the paper's combined scalability/robustness figure."""
    if robustness is not None:
        plot_combined(summary, robustness, legacy)
        return

    x = summary.model_count.to_numpy()
    mean = 100 * summary.accuracy_mean.to_numpy()
    ci = 100 * summary.accuracy_ci95.to_numpy()
    chance = 100 * summary.chance_accuracy.to_numpy()

    fig, ax = plt.subplots(figsize=(4.25, 3.15))
    ax.errorbar(
        x, mean, yerr=ci, color="#1676A7", marker="o", markersize=7,
        linewidth=2.2, capsize=4, capthick=1.4,
        label="168 engineered features",
    )
    if legacy is not None:
        ax.errorbar(
            legacy.model_count, 100 * legacy.accuracy_mean,
            yerr=100 * legacy.accuracy_ci95,
            color="#D97706", marker="D", markersize=5.5,
            linewidth=1.9, capsize=3.5, capthick=1.2,
            label="35 basic features",
        )
    ax.plot(
        x, chance, color="#666666", marker="s", markersize=4.5,
        linewidth=1.4, linestyle="--", label="Random guessing",
    )
    for x_value, y_value in zip(x, mean):
        ax.annotate(
            f"{y_value:.1f}", (x_value, y_value), xytext=(0, 7),
            textcoords="offset points", ha="center", fontsize=10.5,
        )
    ax.set_xlabel("Number of LLM models", fontsize=15)
    ax.set_ylabel("Accuracy (%)", fontsize=15)
    ax.set_xticks(x)
    ax.set_ylim(0, min(100, max(mean + ci) + 12))
    ax.tick_params(axis="both", labelsize=13, width=1.1, length=4)
    ax.grid(axis="y", color="#C9CDD1", alpha=.65, linewidth=.75)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_linewidth(1.1)
    ax.legend(frameon=False, fontsize=11.5, loc="best")
    fig.tight_layout()
    FIGURES.mkdir(parents=True, exist_ok=True)
    for suffix in ("pdf", "png"):
        fig.savefig(
            FIGURES / f"user_llm_model_scalability.{suffix}",
            dpi=400, bbox_inches="tight",
        )
    plt.close(fig)


def plot_combined(
    summary: pd.DataFrame,
    robustness: pd.DataFrame,
    legacy: pd.DataFrame | None = None,
) -> None:
    """Combine candidate-set scalability and robustness in a shallow figure."""
    scalability_x = summary.model_count.to_numpy()
    scalability_mean = 100 * summary.accuracy_mean.to_numpy()
    scalability_ci = 100 * summary.accuracy_ci95.to_numpy()
    chance = 100 * summary.chance_accuracy.to_numpy()

    # The paper's panel (a): accuracy reduction relative to clean normal
    # prompts, for prompt reformulation (crafted prompts) and the
    # temperatures shown in the paper.
    conditions = [
        "Crafted prompts",
        "Temperature 0.3",
        "Temperature 0.5",
        "Temperature 1.5",
    ]
    short_labels = [
        "Reformulation",
        "Temp. 0.3",
        "Temp. 0.5",
        "Temp. 1.5",
    ]
    robustness = robustness.set_index("condition").loc[conditions].reset_index()
    robust_mean = robustness.accuracy_mean.to_numpy()
    robust_std = robustness.accuracy_std.to_numpy()
    degradation = robustness.degradation_pp.to_numpy()

    plt.rcParams.update({
        "font.family": "serif",
        "font.size": 14,
        "axes.labelsize": 15,
        "xtick.labelsize": 13.5,
        "ytick.labelsize": 13.5,
        "legend.fontsize": 13,
    })
    fig, (robust_ax, scale_ax) = plt.subplots(
        1, 2, figsize=(7.5, 2.85),
        gridspec_kw={"width_ratios": [1.0, 1.18], "wspace": 0.47},
    )

    # (b) Candidate-set scalability.
    scale_ax.errorbar(
        scalability_x, scalability_mean, yerr=scalability_ci,
        color="#176B87", marker="o", markersize=5.7, linewidth=2.0,
        capsize=3.2, capthick=1.2, label="168 engineered features",
    )
    if legacy is not None:
        scale_ax.errorbar(
            legacy.model_count, 100 * legacy.accuracy_mean,
            yerr=100 * legacy.accuracy_ci95,
            color="#D97706", marker="D", markersize=4.7,
            linewidth=1.8, capsize=2.8, capthick=1.1,
            label="35 basic features",
        )
    scale_ax.plot(
        scalability_x, chance, color="#707070", marker="s", markersize=3.8,
        linewidth=1.3, linestyle="--", label="Random guessing",
    )
    for index, (x_value, y_value) in enumerate(
        zip(scalability_x, scalability_mean)
    ):
        offset = (8, 5.5) if index == 0 else (0, 5.5)
        scale_ax.annotate(
            f"{y_value:.1f}", (x_value, y_value), xytext=offset,
            textcoords="offset points",
            ha="left" if index == 0 else "center", fontsize=12.3,
        )
    scale_ax.set_xlabel("Number of candidate LLMs")
    scale_ax.set_ylabel("Fingerprinting Accuracy (%)", labelpad=0)
    scale_ax.set_xticks(scalability_x)
    scale_ax.set_ylim(0, 125)
    scale_ax.set_yticks([0, 25, 50, 75, 100, 125])
    scale_ax.legend(
        frameon=False, loc="center", bbox_to_anchor=(0.61, 0.35),
        ncol=1, labelspacing=0.25, handlelength=1.4, fontsize=9.6,
    )
    scale_ax.set_title("(b) Scalability", fontsize=12.5, pad=5)
    handles, labels = scale_ax.get_legend_handles_labels()
    order = [labels.index(name) for name in
             ("Random guessing", "168 engineered features", "35 basic features")
             if name in labels]
    scale_ax.legend(
        [handles[i] for i in order], [labels[i] for i in order],
        frameon=False, loc="center", bbox_to_anchor=(0.61, 0.35),
        ncol=1, labelspacing=0.25, handlelength=1.4, fontsize=9.6,
    )

    # (a) Countermeasures: horizontal bars of the mean accuracy reduction
    # (percentage points) across the four prompt-grouped folds.
    y = np.arange(len(short_labels))[::-1]
    colors = ["#CC7A2F"] + ["#6B7280"] * (len(short_labels) - 1)
    robust_ax.barh(y, degradation, height=0.55, color=colors)
    for y_value, value in zip(y, degradation):
        robust_ax.annotate(
            f"-{value:.1f} pp", (value, y_value), xytext=(3, 0),
            textcoords="offset points", va="center", ha="left",
            fontsize=12.5,
        )
    robust_ax.set_yticks(y, short_labels, fontsize=15)
    robust_ax.set_xlabel("Accuracy Reduction (pp)")
    robust_ax.set_xlim(0, 38)
    robust_ax.set_xticks([0, 10, 20, 30])
    robust_ax.set_title("(a) Countermeasures", fontsize=12.5, pad=5)

    for axis in (robust_ax, scale_ax):
        axis.grid(axis="y", color="#D1D5DB", alpha=0.58, linewidth=0.7)
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)
        axis.spines[["left", "bottom"]].set_linewidth(1.0)
        axis.tick_params(width=1.0, length=3.5)

    fig.subplots_adjust(left=0.083, right=0.985, bottom=0.22, top=0.89)
    FIGURES.mkdir(parents=True, exist_ok=True)
    for suffix in ("pdf", "png"):
        fig.savefig(
            FIGURES / f"user_llm_scalability_robustness.{suffix}",
            dpi=400, bbox_inches="tight",
        )
    plt.close(fig)


def main() -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    frame = load_matched_data()
    audit = (frame.groupby(["source", "model_id"], as_index=False).agg(
        samples=("prompt_id", "size"),
        prompts=("prompt_id", "nunique"),
        repetitions=("repetition_id", "nunique"),
    ))
    audit.to_csv(RESULTS / "dataset_audit.csv", index=False)
    folds, runs = evaluate(frame)
    summary = make_summary(runs)
    folds.to_csv(RESULTS / "scalability_fold_metrics.csv", index=False)
    runs.to_csv(RESULTS / "scalability_run_metrics.csv", index=False)
    summary.to_csv(RESULTS / "scalability_summary.csv", index=False)
    legacy_folds, legacy_runs = evaluate(load_35feature_data())
    legacy_summary = make_summary(legacy_runs)
    legacy_folds.to_csv(
        RESULTS / "scalability_35feature_fold_metrics.csv", index=False
    )
    legacy_runs.to_csv(
        RESULTS / "scalability_35feature_run_metrics.csv", index=False
    )
    legacy_summary.to_csv(
        RESULTS / "scalability_35feature_summary.csv", index=False
    )
    plot(summary, legacy=legacy_summary)
    print("\nDataset audit:\n", audit.to_string(index=False))
    print("\nScalability summary:\n", summary.to_string(index=False))


if __name__ == "__main__":
    main()
