#!/usr/bin/env python3
"""Ten-category task fingerprinting with nested up-to-k agent visibility.

One successful repetition is retained for every task instance and topology.
For each capture, one deterministic ordering of attributable agents is drawn;
the k-agent view is then the prefix of that same ordering. Consequently, the
traffic visible at k is a strict subset of the traffic visible at k+1 whenever
the execution contains at least k+1 agents.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-marble-nested-visibility")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold

from run_incremental_analysis import (
    META, assign_agents, classifier, feature_columns, features_from_arrays,
    read_packets,
)


ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "MARBLE" / "captures_marble_incremental" / "dataset_index.csv"
RESULTS = ROOT / "MARBLE" / "multiagent_task_analysis" / "results_10categories_nested_visibility_one_repeat"
FIGURES = ROOT / "paper" / "figures"
CACHE = RESULTS / "nested_agent_features.csv"
COUNTS = (1, 2, 3, 4)
COLORS = {"graph": "#2B8CBE", "star": "#E67E22"}


def one_repeat_index() -> pd.DataFrame:
    frame = pd.read_csv(INDEX)
    frame = frame[
        frame.llm_pcap.notna() & frame.agent_calls_json.notna() &
        (frame.llm_packets > 0)
    ].copy()
    return (frame.sort_values("repetition_id")
            .groupby(["topology", "category", "task_id"], as_index=False,
                     group_keys=False).head(1).reset_index(drop=True))


def extract_nested_views() -> pd.DataFrame:
    rows = []
    index = one_repeat_index()
    for number, record in enumerate(index.to_dict("records")):
        pcap = Path(record["llm_pcap"])
        calls_path = Path(record["agent_calls_json"])
        if not pcap.exists() or not calls_path.exists():
            continue
        times, directions, sizes, _ = read_packets(pcap)
        calls = json.loads(calls_path.read_text())
        assigned = assign_agents(times, calls)
        agents = np.asarray(sorted(set(assigned) - {""}), dtype=object)
        if agents.size == 0:
            continue
        # One ordering per capture; all k conditions use prefixes of it.
        rng = np.random.default_rng(32026 + number)
        ordering = rng.permutation(agents)
        base = {
            "capture_id": pcap.stem,
            "category": record["category"],
            "task_id": int(record["task_id"]),
            "repetition_id": int(record["repetition_id"]),
            "topology": record["topology"],
            "group": f"{record['category']}:{int(record['task_id']):02d}",
            "total_agents": int(agents.size),
        }
        for target in COUNTS:
            actual = min(target, agents.size)
            visible_agents = ordering[:actual]
            visible = np.isin(assigned, visible_agents)
            rows.append({
                **base,
                "target_agent_count": target,
                "actual_visible_agents": int(actual),
                **features_from_arrays(times[visible], directions[visible], sizes[visible]),
            })
        if (number + 1) % 50 == 0:
            print(f"extracted {number + 1}/{len(index)} captures", flush=True)
    frame = pd.DataFrame(rows)
    RESULTS.mkdir(parents=True, exist_ok=True)
    frame.to_csv(CACHE, index=False)
    return frame


def input_features(frame: pd.DataFrame) -> list[str]:
    metadata = META | {"total_agents", "target_agent_count", "actual_visible_agents"}
    return [column for column in frame.columns if column not in metadata]


def evaluate(frame: pd.DataFrame) -> pd.DataFrame:
    names = input_features(frame)
    rows = []
    for topology in ("graph", "star"):
        topology_frame = frame[frame.topology == topology].copy()
        # Every count must use exactly the same executions.
        complete = (topology_frame.groupby("capture_id").target_agent_count.nunique()
                    .loc[lambda series: series == len(COUNTS)].index)
        topology_frame = topology_frame[topology_frame.capture_id.isin(complete)]
        reference = (topology_frame[topology_frame.target_agent_count == 1]
                     .reset_index(drop=True))
        outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=2026)
        for fold, (train_idx, test_idx) in enumerate(
            outer.split(reference, reference.category, groups=reference.group)
        ):
            train_groups = set(reference.loc[train_idx, "group"])
            test_groups = set(reference.loc[test_idx, "group"])
            for count in COUNTS:
                subset = topology_frame[
                    topology_frame.target_agent_count == count
                ].reset_index(drop=True)
                train = subset.group.isin(train_groups)
                test = subset.group.isin(test_groups)
                inner = StratifiedGroupKFold(
                    n_splits=3, shuffle=True,
                    random_state=5000 + 100 * count + fold,
                )
                search = GridSearchCV(
                    classifier(6000 + 100 * count + fold),
                    {
                        "max_depth": [None, 12],
                        "min_samples_leaf": [1, 2],
                        "max_features": ["sqrt"],
                    },
                    scoring="balanced_accuracy", cv=inner, n_jobs=1, refit=True,
                )
                search.fit(
                    subset.loc[train, names], subset.loc[train, "category"],
                    groups=subset.loc[train, "group"],
                )
                predictions = search.predict(subset.loc[test, names])
                truth = subset.loc[test, "category"]
                rows.append({
                    "topology": topology,
                    "fold": fold,
                    "target_agent_count": count,
                    "balanced_accuracy": balanced_accuracy_score(truth, predictions),
                    "accuracy": accuracy_score(truth, predictions),
                    "macro_f1": f1_score(truth, predictions, average="macro", zero_division=0),
                    "test_tasks": int(subset.loc[test, "group"].nunique()),
                    "test_captures": int(test.sum()),
                    "mean_actual_visible_agents": float(
                        subset.loc[test, "actual_visible_agents"].mean()),
                    "best_parameters": json.dumps(search.best_params_, sort_keys=True),
                })
                print(f"{topology} fold {fold + 1}/5, up to {count} agents", flush=True)
    result = pd.DataFrame(rows)
    result.to_csv(RESULTS / "nested_visibility_folds.csv", index=False)
    return result


def summarize_and_plot(result: pd.DataFrame) -> None:
    summary = (result.groupby(["topology", "target_agent_count"], as_index=False)
               .agg(
                   balanced_accuracy_mean=("balanced_accuracy", "mean"),
                   balanced_accuracy_std=("balanced_accuracy", "std"),
                   macro_f1_mean=("macro_f1", "mean"),
                   actual_agents_mean=("mean_actual_visible_agents", "mean"),
               ))
    summary.to_csv(RESULTS / "nested_visibility_summary.csv", index=False)

    fig, ax = plt.subplots(figsize=(6.6, 4.2))
    x = np.arange(len(COUNTS))
    width = .36
    for offset, topology in ((-.5, "graph"), (.5, "star")):
        data = summary[summary.topology == topology].set_index("target_agent_count").loc[list(COUNTS)]
        ax.bar(
            x + offset * width, data.balanced_accuracy_mean, width,
            yerr=data.balanced_accuracy_std, capsize=4,
            color=COLORS[topology], label=topology.title(), alpha=.96,
        )
    ax.axhline(.10, color="#777777", linestyle="--", linewidth=1.2,
               label="Chance")
    ax.set_xticks(x, [str(count) for count in COUNTS])
    ax.set_xlabel("Up to $k$ visible agents", fontsize=13)
    ax.set_ylabel("Balanced accuracy", fontsize=13)
    ax.set_ylim(.05, 1.02)
    ax.tick_params(axis="both", labelsize=11)
    ax.grid(axis="y", alpha=.22)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, ncol=3, loc="upper center",
              bbox_to_anchor=(.5, 1.14), fontsize=10.5)
    fig.tight_layout()
    FIGURES.mkdir(parents=True, exist_ok=True)
    for suffix in ("png", "pdf"):
        fig.savefig(FIGURES / f"marble_10category_nested_agent_visibility.{suffix}",
                    dpi=400, bbox_inches="tight")
    plt.close(fig)
    print("\n", summary.to_string(index=False))


def main() -> None:
    frame = pd.read_csv(CACHE) if CACHE.exists() else extract_nested_views()
    result = evaluate(frame)
    summarize_and_plot(result)


if __name__ == "__main__":
    main()
