#!/usr/bin/env python3
"""Evaluate one clean-trained model-fingerprinting attack under distribution shift.

The experiment is restricted to the eight logic-puzzle prompts available in
all data sources.  Four prompt-grouped folds are used.  In each fold a Random
Forest is fit only to clean, normal-prompt traffic from six prompts and then
tested on the two held-out prompts under clean, crafted, temperature-shifted,
and offline network-perturbed conditions.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-robustness-comparison")

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "common"))
import base_features as BASE  # noqa: E402
import extract_features as EXTRA  # noqa: E402


def extract_raw_features(path: str | Path) -> dict[str, object]:
    """The paper's feature definitions for one packet list (from MaLLM's
    network_robustness/raw_adapter.py)."""
    path = Path(path)
    base = BASE.parse_one(str(path))
    extra = EXTRA.parse_extra_path(path)
    if base is None or extra is None:
        raise ValueError(f"{path}: insufficient attributable TCP data")
    result = dict(base)
    result.update({key: value for key, value in extra.items() if key != "filename"})
    result["trace"] = str(path)
    return result


# Written by crafted_features.py (step 1 of Fig. 9(a)).
MATCHED = HERE / "work" / "crafted_matched"
NORMAL_FEATURES = MATCHED / "normal_matched_features.csv"
CRAFTED_FEATURES = MATCHED / "crafted_matched_features.csv"
FEATURE_NAMES = MATCHED / "feature_names.txt"
# The paper's network-condition sweep is not part of the released dataset or
# of Fig. 9; it is used only when this file exists.
NETWORK_FEATURES = HERE / "work" / "network_features.csv"
OUTPUT = HERE / "work" / "robustness"

# Folder of the dataset's raw/ folder; set with --raw-root.
RAW_ROOT = Path(".")
TEMPERATURE_DIRS = {
    "Temperature 0.3": "raw-temp03",
    "Temperature 0.5": "raw-temp05",
    "Temperature 0.7": "raw-temp07",
    "Temperature 1.5": "raw-temp15",
}

PROMPTS = list(range(1, 9))
PROMPT_PAIRS = ([1, 2], [3, 4], [5, 6], [7, 8])
SEED = 2026


def load_temperature(condition: str, directory: Path) -> pd.DataFrame:
    """Extract the same paper features from C5/P41--P48 temperature traces."""
    rows: list[dict[str, object]] = []
    for model in range(1, 11):
        for global_prompt in range(41, 49):
            path = directory / f"M{model}-C5-P{global_prompt}-S001.txt"
            if not path.exists():
                raise FileNotFoundError(path)
            row = extract_raw_features(path)
            row["condition"] = condition
            row["prompt_id"] = global_prompt - 40
            row["model_id"] = model
            row["sample_id"] = 1
            rows.append(row)
    return (pd.DataFrame(rows).replace([np.inf, -np.inf], np.nan)
            .fillna(0.0))


def load_network() -> pd.DataFrame:
    """Load the existing one-at-a-time offline network-condition sweep."""
    frame = pd.read_csv(NETWORK_FEATURES)
    frame = frame.loc[(frame.category == 5)
                      & frame.prompt_id.between(41, 48)
                      & (frame.condition != "original")].copy()
    frame["prompt_id"] = frame.prompt_id.astype(int) - 40
    frame["model_id"] = frame.model_id.astype(int)
    frame["sample_id"] = frame.sample_id.astype(int)
    return frame.replace([np.inf, -np.inf], np.nan).fillna(0.0)


def condition_group(condition: str) -> str:
    if condition == "Clean normal":
        return "Baseline"
    if condition == "Crafted prompts":
        return "Prompt crafting"
    if condition.startswith("Temperature"):
        return "Temperature"
    return "Network"


def network_label(slug: str) -> tuple[str, str, float | str]:
    pattern = re.compile(
        r"rtt-(?P<rtt>[\dp]+)ms_jitter-(?P<jitter>[\dp]+)ms_"
        r"loss-(?P<loss>[\dp]+)pct_bw-(?P<bandwidth>[\w]+)kbps_"
        r"reorder-(?P<reorder>[\dp]+)pct"
    )
    match = pattern.fullmatch(slug)
    if match is None:
        return slug, "unknown", ""
    values = match.groupdict()
    numeric = {key: float(value.replace("p", "."))
               for key, value in values.items() if key != "bandwidth"}
    bandwidth = values["bandwidth"]
    if all(value == 0 for value in numeric.values()) and bandwidth == "unlimited":
        return "Network: no impairment", "none", 0
    if numeric["rtt"]:
        value = numeric["rtt"]
        return f"Network: RTT {value:g} ms", "RTT (ms)", value
    if numeric["jitter"]:
        value = numeric["jitter"]
        return f"Network: jitter {value:g} ms", "Jitter (ms)", value
    if numeric["loss"]:
        value = numeric["loss"]
        return f"Network: loss {value:g}%", "Loss (%)", value
    if numeric["reorder"]:
        value = numeric["reorder"]
        return f"Network: reordering {value:g}%", "Reordering (%)", value
    value = float(bandwidth.replace("p", "."))
    return f"Network: bandwidth {value:g} kbps", "Bandwidth (kbps)", value


def main() -> None:
    global RAW_ROOT
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-root", type=Path, required=True,
                        help="the user-llm/raw folder of the dataset (with raw-temp03, ...)")
    RAW_ROOT = parser.parse_args().raw_root.resolve()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    normal = pd.read_csv(NORMAL_FEATURES).rename(
        columns={"condition": "source_condition"}).copy()
    crafted = pd.read_csv(CRAFTED_FEATURES).rename(
        columns={"condition": "source_condition"}).copy()
    normal = normal.assign(condition="Clean normal").copy()
    crafted = crafted.assign(condition="Crafted prompts").copy()

    conditions: dict[str, pd.DataFrame] = {
        "Clean normal": normal,
        "Crafted prompts": crafted,
    }
    for name, directory in TEMPERATURE_DIRS.items():
        conditions[name] = load_temperature(name, RAW_ROOT / directory)

    if NETWORK_FEATURES.exists():
        network = load_network()
    else:
        network = pd.DataFrame(columns=["condition"])
    for slug, frame in network.groupby("condition", sort=True):
        label, _, _ = network_label(str(slug))
        selected = frame.copy()
        selected["condition"] = label
        conditions[label] = selected

    features = [line.strip() for line in FEATURE_NAMES.read_text().splitlines()
                if line.strip()]
    for name, frame in conditions.items():
        missing = sorted(set(features) - set(frame.columns))
        if missing:
            raise ValueError(f"{name}: missing feature columns {missing}")
        frame[features] = frame[features].apply(pd.to_numeric, errors="coerce")
        frame[features] = frame[features].replace(
            [np.inf, -np.inf], np.nan).fillna(0.0)

    rows: list[dict[str, object]] = []
    predictions: list[dict[str, object]] = []
    for fold, held_out in enumerate(PROMPT_PAIRS, 1):
        training_prompts = sorted(set(PROMPTS) - set(held_out))
        training = normal.loc[normal.prompt_id.isin(training_prompts)]
        classifier = RandomForestClassifier(
            n_estimators=500,
            max_depth=15,
            max_features="sqrt",
            class_weight="balanced",
            n_jobs=-1,
            random_state=SEED + fold,
        )
        classifier.fit(training[features], training.model_id.astype(int))

        for condition, frame in conditions.items():
            testing = frame.loc[frame.prompt_id.isin(held_out)].copy()
            if testing.empty:
                raise ValueError(f"{condition}: no traces for held-out prompts {held_out}")
            truth = testing.model_id.astype(int).to_numpy()
            predicted = classifier.predict(testing[features]).astype(int)
            rows.append({
                "fold": fold,
                "held_out_prompts": ",".join(map(str, held_out)),
                "condition": condition,
                "group": condition_group(condition),
                "training_traces": len(training),
                "testing_traces": len(testing),
                "accuracy": accuracy_score(truth, predicted),
                "balanced_accuracy": balanced_accuracy_score(truth, predicted),
                "macro_f1": f1_score(truth, predicted, average="macro",
                                     zero_division=0),
            })
            for (_, trace), actual, prediction in zip(
                    testing.iterrows(), truth, predicted):
                predictions.append({
                    "fold": fold,
                    "condition": condition,
                    "prompt_id": int(trace.prompt_id),
                    "sample_id": int(trace.sample_id),
                    "true_model": int(actual),
                    "predicted_model": int(prediction),
                })

    folds = pd.DataFrame(rows)
    baselines = (folds.loc[folds.condition == "Clean normal", ["fold", "accuracy"]]
                 .rename(columns={"accuracy": "baseline_accuracy"}))
    folds = folds.merge(baselines, on="fold", validate="many_to_one")
    folds["degradation_pp"] = 100 * (
        folds.baseline_accuracy - folds.accuracy)
    folds.to_csv(OUTPUT / "robustness_metrics_folds.csv", index=False)
    pd.DataFrame(predictions).to_csv(
        OUTPUT / "robustness_predictions.csv", index=False)

    summary = (folds.groupby(["group", "condition"], sort=False)
               .agg(accuracy_mean=("accuracy", "mean"),
                    accuracy_std=("accuracy", "std"),
                    balanced_accuracy_mean=("balanced_accuracy", "mean"),
                    macro_f1_mean=("macro_f1", "mean"),
                    degradation_pp=("degradation_pp", "mean"),
                    test_traces=("testing_traces", "sum"))
               .reset_index())
    summary["network_variable"] = pd.Series(
        [None] * len(summary), index=summary.index, dtype="object")
    summary["network_value"] = pd.Series(
        [None] * len(summary), index=summary.index, dtype="object")
    for index, row in summary.loc[summary.group == "Network"].iterrows():
        _, variable, value = network_label(next(
            slug for slug in network.condition.unique()
            if network_label(str(slug))[0] == row.condition))
        summary.at[index, "network_variable"] = variable
        summary.at[index, "network_value"] = value

    group_order = {"Baseline": 0, "Prompt crafting": 1,
                   "Temperature": 2, "Network": 3}
    summary["_group_order"] = summary.group.map(group_order)
    summary = summary.sort_values(
        ["_group_order", "network_variable", "network_value", "condition"],
        kind="stable").drop(columns="_group_order")
    summary.to_csv(OUTPUT / "robustness_summary.csv", index=False)

    compact = summary[["group", "condition", "accuracy_mean",
                       "accuracy_std", "degradation_pp"]].copy()
    compact["accuracy_mean"] *= 100
    compact["accuracy_std"] *= 100
    compact.to_csv(OUTPUT / "robustness_paper_table.csv", index=False)
    latex_lines = [
        r"\begin{table*}[t]",
        r"\centering",
        r"\caption{Robustness of LLM-model fingerprinting to prompt, decoding, and network shifts. The Random Forest is trained only on clean normal-prompt traffic. Values report mean test accuracy across four held-out-prompt folds; $\Delta$ is the paired decrease from clean accuracy.}",
        r"\label{tab:fingerprinting-robustness}",
        r"\scriptsize",
        r"\begin{tabular}{llcc}",
        r"\toprule",
        r"Shift & Test condition & Accuracy (\%) & $\Delta$ (pp) \\",
        r"\midrule",
    ]
    previous_group = None
    for row in compact.itertuples(index=False):
        if previous_group is not None and row.group != previous_group:
            latex_lines.append(r"\midrule")
        group = str(row.group).replace("%", r"\%")
        condition = str(row.condition).replace("Network: ", "").replace("%", r"\%")
        latex_lines.append(
            f"{group} & {condition} & "
            f"{row.accuracy_mean:.1f} $\\pm$ {row.accuracy_std:.1f} & "
            f"{row.degradation_pp:+.1f} \\\\"
        )
        previous_group = row.group
    latex_lines.extend([
        r"\bottomrule",
        r"\end{tabular}",
        r"\end{table*}",
        "",
    ])
    (OUTPUT / "robustness_paper_table.tex").write_text(
        "\n".join(latex_lines))
    print(compact.to_string(index=False, formatters={
        "accuracy_mean": "{:.1f}".format,
        "accuracy_std": "{:.1f}".format,
        "degradation_pp": "{:+.1f}".format,
    }))
    print(f"\nFeatures: {len(features)}; results: {OUTPUT}")


if __name__ == "__main__":
    main()
