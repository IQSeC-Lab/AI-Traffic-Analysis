#!/usr/bin/env python3
"""Robust partial-agent visibility across repeated nested agent choices."""

from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-marble-repeated-visibility")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score
from sklearn.model_selection import StratifiedGroupKFold

from run_incremental_analysis import (
    META, assign_agents, classifier, features_from_arrays, read_packets,
)


ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "MARBLE" / "captures_marble_incremental" / "dataset_index.csv"
BASE_RESULTS = ROOT / "MARBLE" / "multiagent_task_analysis" / "results_10categories_nested_visibility_one_repeat"
RESULTS = ROOT / "MARBLE" / "multiagent_task_analysis" / "results_10categories_repeated_agent_visibility"
FIGURES = ROOT / "paper" / "figures"
CACHE = RESULTS / "repeated_nested_agent_features.csv"
COUNTS = (1, 2, 3, 4)
SUBSET_REPEATS = 10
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


def extract_views() -> pd.DataFrame:
    index = one_repeat_index()
    rows = []
    for capture_number, record in enumerate(index.to_dict("records")):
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
        base = {
            "capture_id": pcap.stem,
            "category": record["category"],
            "task_id": int(record["task_id"]),
            "repetition_id": int(record["repetition_id"]),
            "topology": record["topology"],
            "group": f"{record['category']}:{int(record['task_id']):02d}",
            "total_agents": int(agents.size),
        }
        for subset_repeat in range(SUBSET_REPEATS):
            rng = np.random.default_rng(
                42026 + 1009 * capture_number + 7919 * subset_repeat
            )
            ordering = rng.permutation(agents)
            for target in COUNTS:
                actual = min(target, agents.size)
                selected = ordering[:actual]
                visible = np.isin(assigned, selected)
                rows.append({
                    **base,
                    "subset_repeat": subset_repeat,
                    "target_agent_count": target,
                    "actual_visible_agents": int(actual),
                    "selected_agents": "+".join(selected.tolist()),
                    "visible_packet_fraction": float(visible.mean()),
                    **features_from_arrays(
                        times[visible], directions[visible], sizes[visible]
                    ),
                })
        if (capture_number + 1) % 50 == 0:
            print(f"extracted {capture_number + 1}/{len(index)} captures", flush=True)
    frame = pd.DataFrame(rows)
    RESULTS.mkdir(parents=True, exist_ok=True)
    frame.to_csv(CACHE, index=False)
    return frame


def feature_names(frame: pd.DataFrame) -> list[str]:
    extra_meta = {
        "total_agents", "subset_repeat", "target_agent_count",
        "actual_visible_agents", "selected_agents", "visible_packet_fraction",
    }
    return [column for column in frame.columns if column not in META | extra_meta]


def parameter_map() -> dict[tuple[str, int, int], dict]:
    folds = pd.read_csv(BASE_RESULTS / "nested_visibility_folds.csv")
    return {
        (row.topology, int(row.fold), int(row.target_agent_count)):
            json.loads(row.best_parameters)
        for row in folds.itertuples(index=False)
    }


def evaluate(frame: pd.DataFrame) -> pd.DataFrame:
    names = feature_names(frame)
    parameters = parameter_map()
    rows = []
    for topology in ("graph", "star"):
        topology_frame = frame[frame.topology == topology]
        reference = (topology_frame[
            (topology_frame.subset_repeat == 0) &
            (topology_frame.target_agent_count == 1)
        ].reset_index(drop=True))
        outer = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=2026)
        splits = list(outer.split(
            reference, reference.category, groups=reference.group
        ))
        for subset_repeat in range(SUBSET_REPEATS):
            repeated = topology_frame[
                topology_frame.subset_repeat == subset_repeat
            ]
            for fold, (train_index, test_index) in enumerate(splits):
                train_groups = set(reference.loc[train_index, "group"])
                test_groups = set(reference.loc[test_index, "group"])
                for count in COUNTS:
                    subset = repeated[
                        repeated.target_agent_count == count
                    ].reset_index(drop=True)
                    train = subset.group.isin(train_groups)
                    test = subset.group.isin(test_groups)
                    model = classifier(
                        52026 + 1000 * subset_repeat + 100 * count + fold,
                        **parameters[(topology, fold, count)],
                    )
                    model.fit(subset.loc[train, names], subset.loc[train, "category"])
                    prediction = model.predict(subset.loc[test, names])
                    truth = subset.loc[test, "category"]
                    rows.append({
                        "topology": topology,
                        "subset_repeat": subset_repeat,
                        "fold": fold,
                        "target_agent_count": count,
                        "balanced_accuracy": balanced_accuracy_score(truth, prediction),
                        "accuracy": accuracy_score(truth, prediction),
                        "macro_f1": f1_score(
                            truth, prediction, average="macro", zero_division=0
                        ),
                        "mean_actual_visible_agents": float(
                            subset.loc[test, "actual_visible_agents"].mean()
                        ),
                        "mean_visible_packet_fraction": float(
                            subset.loc[test, "visible_packet_fraction"].mean()
                        ),
                    })
            print(f"completed {topology} subset assignment {subset_repeat + 1}/{SUBSET_REPEATS}",
                  flush=True)
    result = pd.DataFrame(rows)
    result.to_csv(RESULTS / "repeated_visibility_runs.csv", index=False)
    return result


def summarize_and_plot(result: pd.DataFrame) -> None:
    # First average folds within each agent assignment. Variation across these
    # ten means measures sensitivity to which agents are observed.
    repeated = (result.groupby(
        ["topology", "subset_repeat", "target_agent_count"], as_index=False
    ).agg(
        balanced_accuracy=("balanced_accuracy", "mean"),
        macro_f1=("macro_f1", "mean"),
        actual_agents=("mean_actual_visible_agents", "mean"),
        packet_fraction=("mean_visible_packet_fraction", "mean"),
    ))
    summary = (repeated.groupby(
        ["topology", "target_agent_count"], as_index=False
    ).agg(
        balanced_accuracy_mean=("balanced_accuracy", "mean"),
        balanced_accuracy_std=("balanced_accuracy", "std"),
        macro_f1_mean=("macro_f1", "mean"),
        actual_agents_mean=("actual_agents", "mean"),
        packet_fraction_mean=("packet_fraction", "mean"),
    ))
    repeated.to_csv(RESULTS / "repeated_visibility_assignment_means.csv", index=False)
    summary.to_csv(RESULTS / "repeated_visibility_summary.csv", index=False)

    fig, ax = plt.subplots(figsize=(6.7, 4.25))
    x = np.arange(len(COUNTS))
    width = .36
    for offset, topology in ((-.5, "graph"), (.5, "star")):
        data = (summary[summary.topology == topology]
                .set_index("target_agent_count").loc[list(COUNTS)])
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
        fig.savefig(
            FIGURES / f"marble_10category_repeated_agent_visibility.{suffix}",
            dpi=400, bbox_inches="tight",
        )
    plt.close(fig)
    print("\n", summary.to_string(index=False))


def main() -> None:
    frame = pd.read_csv(CACHE) if CACHE.exists() else extract_views()
    result = evaluate(frame)
    summarize_and_plot(result)


if __name__ == "__main__":
    main()
