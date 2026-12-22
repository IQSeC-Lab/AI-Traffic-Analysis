#!/usr/bin/env python3
"""Average topology effects over repeated traffic-feature subsets.

For each feature count (3, 6, and 10), twenty feature subsets are sampled
independently of the labels from the complete PCAP-derived representation.
Every subset is evaluated over the same task-disjoint folds, and a new Random
Forest is trained for each subset, fold, direction, and prediction task.
"""

from __future__ import annotations

from pathlib import Path
import time

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import balanced_accuracy_score
from sklearn.model_selection import StratifiedGroupKFold

from analyze_topology_structure import INPUT, META, RESULTS, plot


COUNTS = (3, 6, 10, 50, 100)
SUBSETS_PER_COUNT = 20
RANDOM_SEED = 2026


def classifier(seed: int) -> RandomForestClassifier:
    return RandomForestClassifier(
        n_estimators=150,
        class_weight="balanced",
        random_state=seed,
        n_jobs=1,
        max_features="sqrt",
        min_samples_leaf=2,
    )


def sample_feature_sets(features: list[str]) -> list[tuple[str, int, list[str]]]:
    rng = np.random.default_rng(RANDOM_SEED)
    sampled: list[tuple[str, int, list[str]]] = []
    for count in COUNTS:
        seen: set[tuple[str, ...]] = set()
        while len(seen) < SUBSETS_PER_COUNT:
            selection = tuple(sorted(rng.choice(features, count, replace=False)))
            seen.add(selection)
        for subset_id, selection in enumerate(sorted(seen)):
            sampled.append((str(count), subset_id, list(selection)))
    sampled.append((str(len(features)), 0, features))
    return sampled


def evaluate_topology(frame: pd.DataFrame, feature_sets) -> list[dict]:
    rows: list[dict] = []
    outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=RANDOM_SEED)
    splits = list(outer.split(frame, frame.topology, groups=frame.group))
    for feature_count, subset_id, features in feature_sets:
        for fold, (train, test) in enumerate(splits):
            seed = 10_000 + 100 * int(feature_count) + 10 * subset_id + fold
            model = classifier(seed).fit(
                frame.loc[train, features], frame.loc[train, "topology"])
            prediction = model.predict(frame.loc[test, features])
            rows.append({
                "experiment": "topology",
                "feature_set": feature_count,
                "subset_id": subset_id,
                "direction": "graph-vs-star",
                "fold": fold,
                "balanced_accuracy": balanced_accuracy_score(
                    frame.loc[test, "topology"], prediction),
            })
        if subset_id == SUBSETS_PER_COUNT - 1 or feature_count == "247":
            print(f"Topology classification complete for {feature_count} features",
                  flush=True)
    return rows


def evaluate_tasks(frame: pd.DataFrame, feature_sets) -> list[dict]:
    rows: list[dict] = []
    for source, target in (("graph", "graph"), ("star", "star"),
                           ("graph", "star"), ("star", "graph")):
        source_frame = frame[frame.topology == source].reset_index(drop=True)
        target_frame = frame[frame.topology == target].reset_index(drop=True)
        outer = StratifiedGroupKFold(n_splits=5, shuffle=True,
                                     random_state=RANDOM_SEED)
        splits = list(outer.split(source_frame, source_frame.category,
                                  groups=source_frame.group))
        for feature_count, subset_id, features in feature_sets:
            for fold, (train, heldout) in enumerate(splits):
                train_groups = set(source_frame.loc[train, "group"])
                test_groups = set(source_frame.loc[heldout, "group"])
                train_rows = source_frame.group.isin(train_groups)
                test_rows = target_frame.group.isin(test_groups)
                direction_seed = 0 if source == target else 50_000
                source_seed = 0 if source == "graph" else 25_000
                seed = (100_000 + direction_seed + source_seed +
                        100 * int(feature_count) + 10 * subset_id + fold)
                model = classifier(seed).fit(
                    source_frame.loc[train_rows, features],
                    source_frame.loc[train_rows, "category"])
                prediction = model.predict(target_frame.loc[test_rows, features])
                rows.append({
                    "experiment": "task",
                    "feature_set": feature_count,
                    "subset_id": subset_id,
                    "direction": f"{source}-to-{target}",
                    "fold": fold,
                    "balanced_accuracy": balanced_accuracy_score(
                        target_frame.loc[test_rows, "category"], prediction),
                })
            if subset_id == SUBSETS_PER_COUNT - 1 or feature_count == "247":
                print(f"Task classification {source}->{target} complete for "
                      f"{feature_count} features", flush=True)
    return rows


def main() -> None:
    started = time.perf_counter()
    frame = pd.read_csv(INPUT)
    all_features = [column for column in frame.columns if column not in META]
    feature_sets = sample_feature_sets(all_features)
    sampled_count = sum(1 for _, _, features in feature_sets
                        if len(features) != len(all_features))
    total_fits = len(feature_sets) * 25
    print(f"Evaluating {sampled_count} sampled feature subsets plus the complete "
          f"set; {total_fits} Random Forest fits", flush=True)
    catalog_rows = [
        {"feature_count": count, "subset_id": subset_id,
         "features": ";".join(features)}
        for count, subset_id, features in feature_sets
    ]
    rows = evaluate_topology(frame, feature_sets)
    rows.extend(evaluate_tasks(frame, feature_sets))
    metrics = pd.DataFrame(rows)

    RESULTS.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(catalog_rows).to_csv(
        RESULTS / "averaged_feature_subsets.csv", index=False)
    metrics.to_csv(RESULTS / "topology_structure_averaged_folds.csv", index=False)
    summary = (metrics.groupby(["experiment", "feature_set", "direction"],
                               as_index=False)
               .balanced_accuracy.agg(["mean", "std", "count"]).reset_index())
    summary.to_csv(RESULTS / "topology_structure_averaged_summary.csv", index=False)
    plot(metrics)
    print(summary.to_string(index=False))
    print(f"Completed in {time.perf_counter() - started:.1f} seconds", flush=True)


if __name__ == "__main__":
    main()
