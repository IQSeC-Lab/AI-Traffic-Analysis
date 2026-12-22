#!/usr/bin/env python3
"""Cumulative individual-feature and feature-family task fingerprinting.

The experiment uses one execution per MARBLE task and topology.  Complete
task identifiers are separated by five-fold StratifiedGroupKFold.  Individual
features are ranked on each outer training fold by Random Forest impurity
importance.  Feature families are ordered by greedy forward selection using
three-fold grouped cross-validation inside the outer training fold.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-marble-cumulative")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import balanced_accuracy_score, f1_score
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold

from run_incremental_analysis import (
    classifier, feature_columns, feature_family, outer_splits,
)


ROOT = Path(__file__).resolve().parents[2]
ANALYSIS = ROOT / "MARBLE" / "multiagent_task_analysis"
INPUT = ANALYSIS / "results_10categories_one_repeat" / "full_features.csv"
RESULTS = ANALYSIS / "results_cumulative_feature_analysis"
FIGURES = ROOT / "paper" / "figures"
COUNTS = (1, 2, 5, 10, 20, 50, 100, 247)
COLORS = {"graph": "#0072B2", "star": "#D55E00"}
MARKERS = {"graph": "o", "star": "s"}
CACHE_VERSION = 2


def tune(frame: pd.DataFrame, train: np.ndarray, features: list[str],
         fold: int, topology_index: int) -> dict:
    inner = StratifiedGroupKFold(
        n_splits=3, shuffle=True, random_state=4000 + fold
    )
    search = GridSearchCV(
        classifier(5000 + fold, n_jobs=-1),
        {
            "max_depth": [None, 12],
            "min_samples_leaf": [1, 2],
            "max_features": ["sqrt"],
        },
        scoring="balanced_accuracy",
        cv=inner,
        n_jobs=1,
        refit=True,
    )
    search.fit(
        frame.loc[train, features], frame.loc[train, "category"],
        groups=frame.loc[train, "group"],
    )
    return search.best_params_


def evaluate_individual(frame: pd.DataFrame, train: np.ndarray,
                        test: np.ndarray, features: list[str], params: dict,
                        topology: str, fold: int) -> tuple[list[dict], list[str]]:
    ranker = classifier(
        6000 + fold, n_jobs=-1, **params
    ).fit(frame.loc[train, features], frame.loc[train, "category"])
    order = [features[index] for index in np.argsort(-ranker.feature_importances_)]
    rows = []
    for count in COUNTS:
        selected = order[:min(count, len(order))]
        model = classifier(
            7000 + fold, n_jobs=-1, **params
        ).fit(frame.loc[train, selected], frame.loc[train, "category"])
        truth = frame.loc[test, "category"]
        prediction = model.predict(frame.loc[test, selected])
        rows.append({
            "topology": topology,
            "fold": fold,
            "feature_count": len(selected),
            "balanced_accuracy": balanced_accuracy_score(truth, prediction),
            "macro_f1": f1_score(
                truth, prediction, average="macro", zero_division=0
            ),
            "selected_features": json.dumps(selected),
        })
    return rows, order


def inner_family_score(frame: pd.DataFrame, outer_train: np.ndarray,
                       selected: list[str], params: dict,
                       seed: int) -> float:
    training = frame.loc[outer_train].reset_index(drop=True)
    splitter = StratifiedGroupKFold(
        n_splits=3, shuffle=True, random_state=seed
    )
    scores = []
    for inner_fold, (train, validation) in enumerate(splitter.split(
        training, training.category, groups=training.group
    )):
        model = classifier(
            seed + 100 + inner_fold, n_jobs=-1, **params
        ).fit(training.loc[train, selected], training.loc[train, "category"])
        prediction = model.predict(training.loc[validation, selected])
        scores.append(balanced_accuracy_score(
            training.loc[validation, "category"], prediction
        ))
    return float(np.mean(scores))


def evaluate_families(frame: pd.DataFrame, train: np.ndarray,
                      test: np.ndarray, features: list[str], params: dict,
                      topology: str, fold: int) -> tuple[list[dict], list[str]]:
    families: dict[str, list[str]] = {}
    for feature in features:
        families.setdefault(feature_family(feature), []).append(feature)

    remaining = sorted(families)
    selected_families: list[str] = []
    selected_features: list[str] = []
    rows = []
    topology_index = 0 if topology == "graph" else 1
    for step in range(1, len(families) + 1):
        candidates = []
        for candidate_index, candidate in enumerate(remaining):
            names = selected_features + families[candidate]
            score = inner_family_score(
                frame, train, names, params,
                50000 + 10000 * topology_index + 1000 * fold +
                20 * step + candidate_index,
            )
            candidates.append((score, candidate))
        # Stable alphabetical tie breaking makes the experiment reproducible.
        _, chosen = max(candidates, key=lambda item: (item[0], item[1]))
        selected_families.append(chosen)
        selected_features.extend(families[chosen])
        remaining.remove(chosen)

        model = classifier(
            60000 + 10000 * topology_index + 100 * step + fold,
            n_jobs=-1, **params,
        ).fit(frame.loc[train, selected_features],
              frame.loc[train, "category"])
        truth = frame.loc[test, "category"]
        prediction = model.predict(frame.loc[test, selected_features])
        rows.append({
            "topology": topology,
            "fold": fold,
            "family_count": step,
            "added_family": chosen,
            "family_order": json.dumps(selected_families),
            "feature_count": len(selected_features),
            "balanced_accuracy": balanced_accuracy_score(truth, prediction),
            "macro_f1": f1_score(
                truth, prediction, average="macro", zero_division=0
            ),
        })
    return rows, selected_families


def run(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    features = feature_columns(frame)
    individual_rows: list[dict] = []
    family_rows: list[dict] = []
    order_rows: list[dict] = []
    for topology_index, topology in enumerate(("graph", "star")):
        topology_frame = frame[frame.topology == topology].reset_index(drop=True)
        for fold, (train, test) in enumerate(outer_splits(topology_frame)):
            train_groups = set(topology_frame.loc[train, "group"])
            test_groups = set(topology_frame.loc[test, "group"])
            assert train_groups.isdisjoint(test_groups)
            params = tune(topology_frame, train, features, fold, topology_index)
            individual, feature_order = evaluate_individual(
                topology_frame, train, test, features, params, topology, fold
            )
            families, family_order = evaluate_families(
                topology_frame, train, test, features, params, topology, fold
            )
            individual_rows.extend(individual)
            family_rows.extend(families)
            order_rows.append({
                "topology": topology,
                "fold": fold,
                "best_parameters": json.dumps(params, sort_keys=True),
                "feature_order": json.dumps(feature_order),
                "family_order": json.dumps(family_order),
            })
            print(f"completed {topology} fold {fold + 1}/5: "
                  f"{' -> '.join(family_order)}", flush=True)
    return (pd.DataFrame(individual_rows), pd.DataFrame(family_rows),
            pd.DataFrame(order_rows))


def summarize(frame: pd.DataFrame, key: str) -> pd.DataFrame:
    result = (frame.groupby(["topology", key], as_index=False)
              .agg(
                  balanced_accuracy_mean=("balanced_accuracy", "mean"),
                  balanced_accuracy_std=("balanced_accuracy", "std"),
                  macro_f1_mean=("macro_f1", "mean"),
              ))
    result["balanced_accuracy_ci95"] = (
        2.776 * result.balanced_accuracy_std / np.sqrt(5)
    )
    return result


def plot(individual: pd.DataFrame, families: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(7.25, 3.25), sharey=True)
    settings = (
        (axes[0], individual, "feature_count", list(COUNTS),
         [str(value) if value != 247 else "All" for value in COUNTS],
         "(a) Cumulative features", "Number of top-ranked features"),
        (axes[1], families, "family_count", list(range(1, 9)),
         [str(value) for value in range(1, 9)],
         "(b) Cumulative families", "Number of selected families"),
    )
    for ax, data, key, values, labels, title, xlabel in settings:
        x = np.arange(len(values))
        for topology in ("graph", "star"):
            topology_data = (data[data.topology == topology]
                             .set_index(key).loc[values])
            mean = 100 * topology_data.balanced_accuracy_mean.to_numpy()
            ci = 100 * topology_data.balanced_accuracy_ci95.to_numpy()
            ax.errorbar(
                x, mean, yerr=ci, color=COLORS[topology],
                marker=MARKERS[topology], markersize=4.8, linewidth=1.8,
                capsize=2.5, label=topology.title(), zorder=3,
            )
        ax.axhline(10, color="#777777", linestyle="--", linewidth=1.1,
                   label="Chance", zorder=1)
        ax.set_xticks(x, labels)
        ax.set_title(title, fontsize=11, fontweight="bold", pad=5)
        ax.set_xlabel(xlabel, fontsize=9.8)
        ax.set_ylim(5, 101)
        ax.set_yticks([10, 30, 50, 70, 90])
        ax.tick_params(axis="both", labelsize=8.8)
        ax.grid(axis="y", color="#D9D9D9", linewidth=.65, alpha=.8)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("Balanced accuracy (%)", fontsize=10)
    handles, labels = axes[0].get_legend_handles_labels()
    order = [labels.index("Chance"), labels.index("Graph"), labels.index("Star")]
    fig.legend(
        [handles[index] for index in order], [labels[index] for index in order],
        loc="upper center", ncol=3, frameon=False, bbox_to_anchor=(.5, 1.035),
        fontsize=9.2, columnspacing=1.4, handlelength=2.0,
    )
    fig.tight_layout(rect=(0, 0, 1, .91), w_pad=1.15)
    FIGURES.mkdir(parents=True, exist_ok=True)
    for suffix in ("pdf", "png"):
        fig.savefig(FIGURES / f"marble_cumulative_feature_analysis.{suffix}",
                    dpi=400, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    frame = pd.read_csv(INPUT)
    RESULTS.mkdir(parents=True, exist_ok=True)
    individual_path = RESULTS / "cumulative_individual_folds.csv"
    family_path = RESULTS / "cumulative_family_folds.csv"
    order_path = RESULTS / "selection_orders.csv"
    method_path = RESULTS / "method.json"
    cache_valid = False
    if method_path.exists():
        try:
            cache_valid = json.loads(method_path.read_text()).get(
                "cache_version"
            ) == CACHE_VERSION
        except (json.JSONDecodeError, OSError):
            cache_valid = False
    if (cache_valid and individual_path.exists() and family_path.exists()
            and order_path.exists()):
        individual_folds = pd.read_csv(individual_path)
        family_folds = pd.read_csv(family_path)
        orders = pd.read_csv(order_path)
    else:
        individual_folds, family_folds, orders = run(frame)
        individual_folds.to_csv(individual_path, index=False)
        family_folds.to_csv(family_path, index=False)
        orders.to_csv(order_path, index=False)
        method_path.write_text(json.dumps({
            "cache_version": CACHE_VERSION,
            "feature_ranking": "training-fold Random Forest impurity importance",
            "family_ranking": "training-only greedy grouped inner CV",
            "outer_split": "5-fold StratifiedGroupKFold over complete task IDs",
            "random_seed_protocol": "aligned with run_incremental_analysis.py",
        }, indent=2) + "\n")
    individual = summarize(individual_folds, "feature_count")
    families = summarize(family_folds, "family_count")
    individual.to_csv(RESULTS / "cumulative_individual_summary.csv", index=False)
    families.to_csv(RESULTS / "cumulative_family_summary.csv", index=False)
    plot(individual, families)
    print("\nCumulative individual features:\n", individual.to_string(index=False))
    print("\nCumulative feature families:\n", families.to_string(index=False))
    print("\nGreedy family orders:\n",
          orders[["topology", "fold", "family_order"]].to_string(index=False))


if __name__ == "__main__":
    main()
