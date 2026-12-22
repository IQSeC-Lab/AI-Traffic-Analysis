#!/usr/bin/env python3
"""Leakage-safe MARBLE task fingerprinting on the incremental dataset.

The classifier sees only timing, direction, and encrypted TCP payload sizes.
Task repetitions are grouped by (category, task_id), so no repetition or
partial-agent view of a held-out task can appear in training.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-marble-incremental")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scapy.all import PcapReader, TCP
from sklearn.ensemble import RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INDEX = ROOT / "MARBLE" / "captures_marble_incremental" / "dataset_index.csv"
DEFAULT_RESULTS = ROOT / "MARBLE" / "multiagent_task_analysis" / "results"
DEFAULT_FIGURES = ROOT / "paper" / "figures"
SERVICE_PORT = 11443
IDLE_THRESHOLD = 1.0
SUMMARY_NAMES = ("mean", "std", "min", "q25", "median", "q75", "max")
META = {
    "capture_id", "category", "task_id", "repetition_id", "topology",
    "group", "target_fraction", "actual_fraction", "view_id",
    "visible_agents", "total_agents", "attributed_packet_fraction",
    "visibility_mode", "target_agent_count", "actual_visible_agents",
}
# Zero denotes an explicit one-agent view; the other values denote the target
# fraction of the agents observed in that execution.
TARGET_FRACTIONS = (0.00, 0.25, 0.50, 0.75, 1.00)
TARGET_AGENT_COUNTS = (1, 2, 3, 4)


def safe_stats(values: np.ndarray, prefix: str) -> dict[str, float]:
    values = np.asarray(values, dtype=float)
    if values.size == 0:
        return {f"{prefix}_{name}": 0.0 for name in SUMMARY_NAMES}
    return {
        f"{prefix}_mean": float(np.mean(values)),
        f"{prefix}_std": float(np.std(values)),
        f"{prefix}_min": float(np.min(values)),
        f"{prefix}_q25": float(np.quantile(values, 0.25)),
        f"{prefix}_median": float(np.median(values)),
        f"{prefix}_q75": float(np.quantile(values, 0.75)),
        f"{prefix}_max": float(np.max(values)),
    }


def is_tls_control(payload: bytes) -> bool:
    if len(payload) < 5:
        return False
    length = int.from_bytes(payload[3:5], "big")
    return payload[0] in {20, 21, 22} and payload[1] == 3 and payload[2] <= 4 and length <= 18432


def read_packets(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, int]]:
    kept: list[tuple[float, int, int]] = []
    seen: set[tuple[int, int, int, int, bytes]] = set()
    counts = {"raw": 0, "application": 0, "retransmission": 0, "control": 0}
    with PcapReader(str(path)) as reader:
        for packet in reader:
            counts["raw"] += 1
            if TCP not in packet:
                continue
            tcp = packet[TCP]
            if tcp.dport == SERVICE_PORT:
                direction = 1
            elif tcp.sport == SERVICE_PORT:
                direction = -1
            else:
                continue
            payload = bytes(tcp.payload)
            if not payload or int(tcp.flags) & 0x07:
                counts["control"] += 1
                continue
            key = (int(tcp.sport), int(tcp.dport), int(tcp.seq), len(payload), payload)
            if key in seen:
                counts["retransmission"] += 1
                continue
            seen.add(key)
            if is_tls_control(payload):
                counts["control"] += 1
                continue
            kept.append((float(packet.time), direction, len(payload)))
    if not kept:
        raise ValueError(f"No encrypted application packets in {path}")
    kept.sort(key=lambda item: item[0])
    array = np.asarray(kept, dtype=float)
    counts["application"] = len(array)
    return array[:, 0], array[:, 1].astype(int), array[:, 2], counts


def contiguous_groups(directions: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    starts = np.r_[0, np.flatnonzero(np.diff(directions) != 0) + 1]
    return starts, np.r_[starts[1:], len(directions)]


def features_from_arrays(absolute_times: np.ndarray, directions: np.ndarray,
                         sizes: np.ndarray) -> dict[str, float]:
    absolute_times = np.asarray(absolute_times, float)
    directions = np.asarray(directions, int)
    sizes = np.asarray(sizes, float)
    order = np.argsort(absolute_times, kind="stable")
    timestamps = absolute_times[order] - absolute_times[order][0]
    directions, sizes = directions[order], sizes[order]
    incoming, outgoing = directions == -1, directions == 1
    duration = float(timestamps[-1]) if len(timestamps) > 1 else 0.0
    total_bytes = float(sizes.sum())
    in_bytes, out_bytes = float(sizes[incoming].sum()), float(sizes[outgoing].sum())
    f: dict[str, float] = {
        "total_packets": float(len(sizes)),
        "incoming_packets": float(incoming.sum()),
        "outgoing_packets": float(outgoing.sum()),
        "incoming_packet_fraction": float(incoming.mean()),
        "outgoing_packet_fraction": float(outgoing.mean()),
        "total_bytes": total_bytes,
        "incoming_bytes": in_bytes,
        "outgoing_bytes": out_bytes,
        "incoming_byte_fraction": in_bytes / max(total_bytes, 1.0),
        "outgoing_byte_fraction": out_bytes / max(total_bytes, 1.0),
        "incoming_outgoing_byte_ratio": in_bytes / max(out_bytes, 1.0),
        "task_duration": duration,
        "packets_per_second": len(sizes) / duration if duration else 0.0,
        "bytes_per_second": total_bytes / duration if duration else 0.0,
        "direction_changes": float(np.sum(np.diff(directions) != 0)),
    }
    for prefix, values in (
        ("packet_size", sizes),
        ("incoming_packet_size", sizes[incoming]),
        ("outgoing_packet_size", sizes[outgoing]),
        ("iat", np.diff(timestamps)),
        ("incoming_iat", np.diff(timestamps[incoming])),
        ("outgoing_iat", np.diff(timestamps[outgoing])),
    ):
        f.update(safe_stats(values, prefix))

    second = np.floor(timestamps).astype(int)
    f.update(safe_stats(np.bincount(second).astype(float), "one_second_packet_count"))
    f.update(safe_stats(np.bincount(second, weights=sizes).astype(float), "one_second_byte_count"))

    starts, ends = contiguous_groups(directions)
    burst_dir = directions[starts]
    burst_packets = (ends - starts).astype(float)
    burst_bytes = np.asarray([sizes[a:b].sum() for a, b in zip(starts, ends)])
    burst_duration = np.asarray([timestamps[b - 1] - timestamps[a] for a, b in zip(starts, ends)])
    f.update({
        "total_bursts": float(len(starts)),
        "incoming_bursts": float(np.sum(burst_dir == -1)),
        "outgoing_bursts": float(np.sum(burst_dir == 1)),
        "incoming_burst_fraction": float(np.mean(burst_dir == -1)),
        "outgoing_burst_fraction": float(np.mean(burst_dir == 1)),
    })
    for stem, values in (("burst_packets", burst_packets),
                         ("burst_bytes", burst_bytes),
                         ("burst_duration", burst_duration)):
        f.update(safe_stats(values, stem))
        f.update(safe_stats(values[burst_dir == -1], f"incoming_{stem}"))
        f.update(safe_stats(values[burst_dir == 1], f"outgoing_{stem}"))
    gaps = timestamps[starts[1:]] - timestamps[ends[:-1] - 1]
    f.update(safe_stats(gaps, "burst_gap"))

    iats = np.diff(timestamps)
    idle = iats[iats > IDLE_THRESHOLD]
    f.update({
        "idle_gap_count": float(len(idle)),
        "idle_time_total": float(idle.sum()),
        "idle_time_fraction": float(idle.sum() / duration) if duration else 0.0,
        "idle_gap_max": float(idle.max()) if len(idle) else 0.0,
    })
    episode_starts = np.r_[0, np.flatnonzero(iats > IDLE_THRESHOLD) + 1]
    episode_ends = np.r_[episode_starts[1:], len(timestamps)]
    episode_packets = (episode_ends - episode_starts).astype(float)
    episode_bytes = np.asarray([sizes[a:b].sum() for a, b in zip(episode_starts, episode_ends)])
    episode_duration = np.asarray([timestamps[b - 1] - timestamps[a] for a, b in zip(episode_starts, episode_ends)])
    episode_incoming = np.asarray([incoming[a:b].mean() for a, b in zip(episode_starts, episode_ends)])
    f["activity_episode_count"] = float(len(episode_starts))
    for stem, values in (("activity_episode_packets", episode_packets),
                         ("activity_episode_bytes", episode_bytes),
                         ("activity_episode_duration", episode_duration),
                         ("activity_episode_incoming_fraction", episode_incoming)):
        f.update(safe_stats(values, stem))

    section = np.minimum((timestamps / max(duration, 1e-12) * 20).astype(int), 19)
    packet_sections = np.bincount(section, minlength=20) / len(sizes)
    in_sections = np.bincount(section[incoming], weights=sizes[incoming], minlength=20) / max(in_bytes, 1.0)
    out_sections = np.bincount(section[outgoing], weights=sizes[outgoing], minlength=20) / max(out_bytes, 1.0)
    for index in range(20):
        f[f"progress_packet_fraction_{index + 1:02d}"] = float(packet_sections[index])
        f[f"progress_incoming_byte_fraction_{index + 1:02d}"] = float(in_sections[index])
        f[f"progress_outgoing_byte_fraction_{index + 1:02d}"] = float(out_sections[index])
    for label, selection in (("first30", slice(None, 30)), ("last30", slice(-30, None))):
        f[f"{label}_incoming_packets"] = float(incoming[selection].sum())
        f[f"{label}_outgoing_packets"] = float(outgoing[selection].sum())
        f[f"{label}_incoming_bytes"] = float(sizes[selection][incoming[selection]].sum())
        f[f"{label}_outgoing_bytes"] = float(sizes[selection][outgoing[selection]].sum())
    return f


def assign_agents(timestamps: np.ndarray, calls: list[dict]) -> np.ndarray:
    assigned = np.full(len(timestamps), "", dtype=object)
    for call in sorted(calls, key=lambda item: item["call_start"]):
        mask = ((assigned == "") & (timestamps >= float(call["call_start"]))
                & (timestamps <= float(call["call_end"])))
        assigned[mask] = str(call["agent_id"])
    return assigned


def sampled_subsets(agents: list[str], k: int, seed: int, count: int = 3) -> list[tuple[str, ...]]:
    if k >= len(agents):
        return [tuple(agents)]
    rng = np.random.default_rng(seed)
    maximum = math.comb(len(agents), k)
    wanted = min(count, maximum)
    choices: set[tuple[str, ...]] = set()
    while len(choices) < wanted:
        choices.add(tuple(sorted(rng.choice(agents, size=k, replace=False).tolist())))
    return sorted(choices)


def extract(index_path: Path, results: Path, one_repeat: bool = False) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    index = pd.read_csv(index_path)
    index = index[index.llm_pcap.notna() & index.agent_calls_json.notna() & (index.llm_packets > 0)].copy()
    if one_repeat:
        # Use the lowest available successful repetition for every task and
        # topology. This gives exactly one capture per distinct task.
        index = (index.sort_values("repetition_id")
                 .groupby(["topology", "category", "task_id"], as_index=False,
                          group_keys=False).head(1).reset_index(drop=True))
    full_rows, partial_rows, audit_rows = [], [], []
    for capture_number, record in enumerate(index.to_dict("records")):
        pcap, calls_path = Path(record["llm_pcap"]), Path(record["agent_calls_json"])
        if not pcap.exists() or not calls_path.exists():
            continue
        calls = json.loads(calls_path.read_text())
        timestamps, directions, sizes, cleaning = read_packets(pcap)
        capture_id = pcap.stem
        group = f"{record['category']}:{int(record['task_id']):02d}"
        base = {
            "capture_id": capture_id, "category": record["category"],
            "task_id": int(record["task_id"]), "repetition_id": int(record["repetition_id"]),
            "topology": record["topology"], "group": group,
        }
        full_rows.append({**base, **features_from_arrays(timestamps, directions, sizes)})
        assigned = assign_agents(timestamps, calls) if calls else np.full(len(timestamps), "", dtype=object)
        agents = sorted(set(assigned) - {""})
        attributed = assigned != ""
        audit_rows.append({
            **base, **cleaning, "logged_calls": len(calls), "attributed_agents": len(agents),
            "attributed_packets": int(attributed.sum()),
            "attributed_packet_fraction": float(attributed.mean()),
        })
        if not agents:
            continue
        for target in TARGET_FRACTIONS:
            k = 1 if target == 0 else max(1, min(len(agents), math.ceil(target * len(agents))))
            for view_id, subset in enumerate(sampled_subsets(agents, k, 2026 + 97 * capture_number + int(target * 100))):
                visible = np.isin(assigned, subset)
                if not visible.any():
                    continue
                partial_rows.append({
                    **base, "target_fraction": target, "actual_fraction": k / len(agents),
                    "view_id": view_id, "visible_agents": k, "total_agents": len(agents),
                    "visibility_mode": "fraction", "target_agent_count": 0,
                    "attributed_packet_fraction": float(attributed.mean()),
                    **features_from_arrays(timestamps[visible], directions[visible], sizes[visible]),
                })
        for target_count in TARGET_AGENT_COUNTS:
            # Keep the same task executions at every visibility level. When
            # fewer than target_count agents are attributable, use the full
            # available set; the fourth condition is therefore "up to four".
            actual_count = min(target_count, len(agents))
            subsets = sampled_subsets(
                agents, actual_count,
                12026 + 97 * capture_number + target_count,
            )
            for view_id, subset in enumerate(subsets):
                visible = np.isin(assigned, subset)
                partial_rows.append({
                    **base, "target_fraction": -1.0,
                    "actual_fraction": actual_count / len(agents),
                    "view_id": view_id, "visible_agents": target_count,
                    "actual_visible_agents": actual_count,
                    "total_agents": len(agents), "visibility_mode": "count",
                    "target_agent_count": target_count,
                    "attributed_packet_fraction": float(attributed.mean()),
                    **features_from_arrays(timestamps[visible], directions[visible], sizes[visible]),
                })
        if (capture_number + 1) % 50 == 0:
            print(f"extracted {capture_number + 1}/{len(index)} captures", flush=True)
    full, partial, audit = pd.DataFrame(full_rows), pd.DataFrame(partial_rows), pd.DataFrame(audit_rows)
    results.mkdir(parents=True, exist_ok=True)
    full.to_csv(results / "full_features.csv", index=False)
    partial.to_csv(results / "partial_agent_features.csv", index=False)
    audit.to_csv(results / "dataset_audit.csv", index=False)
    return full, partial, audit


def feature_columns(frame: pd.DataFrame) -> list[str]:
    return [column for column in frame.columns if column not in META]


def classifier(seed: int, **parameters) -> RandomForestClassifier:
    defaults = dict(n_estimators=150, class_weight="balanced", n_jobs=1,
                    random_state=seed, max_features="sqrt", min_samples_leaf=2)
    defaults.update(parameters)
    return RandomForestClassifier(**defaults)


def outer_splits(frame: pd.DataFrame, seed: int = 2026):
    splitter = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=seed)
    return list(splitter.split(frame, frame.category, groups=frame.group))


def evaluate_full(full: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, list[dict]]]:
    all_features = feature_columns(full)
    baseline = [name for name in (
        "total_packets", "incoming_packets", "outgoing_packets", "total_bytes",
        "incoming_bytes", "outgoing_bytes", "task_duration",
    ) if name in all_features]
    metric_rows, importance_rows = [], []
    fold_parameters: dict[str, list[dict]] = {}
    for topology in ("graph", "star"):
        frame = full[full.topology == topology].reset_index(drop=True)
        fold_parameters[topology] = []
        for fold, (train, test) in enumerate(outer_splits(frame)):
            inner = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=4000 + fold)
            search = GridSearchCV(
                classifier(5000 + fold),
                {"max_depth": [None, 12], "min_samples_leaf": [1, 2],
                 "max_features": ["sqrt"]},
                scoring="balanced_accuracy", cv=inner, n_jobs=1, refit=True,
            )
            search.fit(frame.loc[train, all_features], frame.loc[train, "category"],
                       groups=frame.loc[train, "group"])
            params = search.best_params_
            fold_parameters[topology].append(params)
            ranker = classifier(6000 + fold, **params).fit(
                frame.loc[train, all_features], frame.loc[train, "category"])
            top20 = [all_features[i] for i in np.argsort(-ranker.feature_importances_)[:20]]
            for set_name, names in (("Volume only", baseline), ("Top 20", top20),
                                    ("All engineered", all_features)):
                model = classifier(7000 + fold, **params).fit(
                    frame.loc[train, names], frame.loc[train, "category"])
                pred = model.predict(frame.loc[test, names])
                metric_rows.append({
                    "topology": topology, "fold": fold, "feature_set": set_name,
                    "accuracy": accuracy_score(frame.loc[test, "category"], pred),
                    "balanced_accuracy": balanced_accuracy_score(frame.loc[test, "category"], pred),
                    "macro_f1": f1_score(frame.loc[test, "category"], pred, average="macro", zero_division=0),
                    "test_tasks": frame.loc[test, "group"].nunique(), "test_captures": len(test),
                })
                if set_name == "All engineered":
                    pi = permutation_importance(
                        model, frame.loc[test, names], frame.loc[test, "category"],
                        scoring="balanced_accuracy", n_repeats=5,
                        random_state=8000 + fold, n_jobs=1,
                    )
                    for name, mean, std in zip(names, pi.importances_mean, pi.importances_std):
                        importance_rows.append({"topology": topology, "fold": fold,
                                                "feature": name, "importance": mean,
                                                "importance_std": std})
            print(f"completed {topology} outer fold {fold + 1}/5", flush=True)
    return pd.DataFrame(metric_rows), pd.DataFrame(importance_rows), fold_parameters


def evaluate_partial(full: pd.DataFrame, partial: pd.DataFrame,
                     fold_parameters: dict[str, list[dict]]) -> pd.DataFrame:
    names = feature_columns(partial)
    rows = []
    for topology in ("graph", "star"):
        reference = full[full.topology == topology].reset_index(drop=True)
        views = partial[(partial.topology == topology)
                        & (partial.visibility_mode == "fraction")].reset_index(drop=True)
        for fold, (train, test) in enumerate(outer_splits(reference)):
            train_groups = set(reference.loc[train, "group"])
            test_groups = set(reference.loc[test, "group"])
            assert train_groups.isdisjoint(test_groups)
            params = fold_parameters[topology][fold]
            for fraction in TARGET_FRACTIONS:
                subset = views[views.target_fraction == fraction]
                train_rows = subset.group.isin(train_groups)
                test_rows = subset.group.isin(test_groups)
                model = classifier(9000 + fold, **params).fit(
                    subset.loc[train_rows, names], subset.loc[train_rows, "category"])
                pred = model.predict(subset.loc[test_rows, names])
                rows.append({
                    "topology": topology, "fold": fold, "visible_fraction": fraction,
                    "accuracy": accuracy_score(subset.loc[test_rows, "category"], pred),
                    "balanced_accuracy": balanced_accuracy_score(subset.loc[test_rows, "category"], pred),
                    "macro_f1": f1_score(subset.loc[test_rows, "category"], pred, average="macro", zero_division=0),
                    "test_tasks": len(test_groups), "test_views": int(test_rows.sum()),
                })
    return pd.DataFrame(rows)


def evaluate_agent_counts(full: pd.DataFrame, partial: pd.DataFrame,
                          fold_parameters: dict[str, list[dict]]) -> pd.DataFrame:
    """Evaluate traces containing traffic from exactly 1, 2, or 3 agents."""
    names = feature_columns(partial)
    rows = []
    for topology in ("graph", "star"):
        reference = full[full.topology == topology].reset_index(drop=True)
        views = partial[(partial.topology == topology)
                        & (partial.visibility_mode == "count")].reset_index(drop=True)
        for fold, (train, test) in enumerate(outer_splits(reference)):
            train_groups = set(reference.loc[train, "group"])
            test_groups = set(reference.loc[test, "group"])
            params = fold_parameters[topology][fold]
            for count in TARGET_AGENT_COUNTS:
                subset = views[views.target_agent_count == count]
                train_rows = subset.group.isin(train_groups)
                test_rows = subset.group.isin(test_groups)
                model = classifier(9500 + fold + count, **params).fit(
                    subset.loc[train_rows, names], subset.loc[train_rows, "category"])
                pred = model.predict(subset.loc[test_rows, names])
                rows.append({
                    "topology": topology, "fold": fold,
                    "visible_agents": count,
                    "accuracy": accuracy_score(subset.loc[test_rows, "category"], pred),
                    "balanced_accuracy": balanced_accuracy_score(
                        subset.loc[test_rows, "category"], pred),
                    "macro_f1": f1_score(subset.loc[test_rows, "category"], pred,
                                         average="macro", zero_division=0),
                    "test_tasks": subset.loc[test_rows, "group"].nunique(),
                    "test_views": int(test_rows.sum()),
                })
    return pd.DataFrame(rows)


def feature_family(name: str) -> str:
    if name.startswith(("first30_", "last30_")):
        return "Early/late"
    if name.startswith("progress_"):
        return "Progress"
    if "activity_episode" in name or name.startswith("idle_"):
        return "Idle/episodes"
    if "burst" in name:
        return "Bursts"
    if "packet_size" in name:
        return "Packet size"
    if "one_second" in name or "per_second" in name:
        return "Rate"
    if "iat" in name or name == "task_duration":
        return "Timing"
    return "Volume/direction"


def evaluate_families(full: pd.DataFrame, fold_parameters: dict[str, list[dict]]) -> pd.DataFrame:
    names = feature_columns(full)
    families: dict[str, list[str]] = {}
    for name in names:
        families.setdefault(feature_family(name), []).append(name)
    rows = []
    for topology in ("graph", "star"):
        frame = full[full.topology == topology].reset_index(drop=True)
        for fold, (train, test) in enumerate(outer_splits(frame)):
            params = fold_parameters[topology][fold]
            for family, selected in families.items():
                model = classifier(10000 + fold, **params).fit(
                    frame.loc[train, selected], frame.loc[train, "category"])
                pred = model.predict(frame.loc[test, selected])
                rows.append({
                    "topology": topology, "fold": fold, "family": family,
                    "balanced_accuracy": balanced_accuracy_score(frame.loc[test, "category"], pred),
                    "macro_f1": f1_score(frame.loc[test, "category"], pred, average="macro", zero_division=0),
                    "feature_count": len(selected),
                })
    return pd.DataFrame(rows)


def evaluate_cross_topology(full: pd.DataFrame,
                            fold_parameters: dict[str, list[dict]]) -> pd.DataFrame:
    names = feature_columns(full)
    rows = []
    for source, target in (("graph", "star"), ("star", "graph")):
        source_frame = full[full.topology == source].reset_index(drop=True)
        target_frame = full[full.topology == target].reset_index(drop=True)
        for fold, (train, heldout) in enumerate(outer_splits(source_frame)):
            train_groups = set(source_frame.loc[train, "group"])
            test_groups = set(source_frame.loc[heldout, "group"])
            train_rows = source_frame.group.isin(train_groups)
            test_rows = target_frame.group.isin(test_groups)
            model = classifier(11000 + fold, **fold_parameters[source][fold]).fit(
                source_frame.loc[train_rows, names], source_frame.loc[train_rows, "category"])
            pred = model.predict(target_frame.loc[test_rows, names])
            rows.append({
                "train_topology": source, "test_topology": target, "fold": fold,
                "accuracy": accuracy_score(target_frame.loc[test_rows, "category"], pred),
                "balanced_accuracy": balanced_accuracy_score(target_frame.loc[test_rows, "category"], pred),
                "macro_f1": f1_score(target_frame.loc[test_rows, "category"], pred, average="macro", zero_division=0),
                "test_tasks": len(test_groups), "test_captures": int(test_rows.sum()),
            })
    return pd.DataFrame(rows)


def plot_results(metrics: pd.DataFrame, agent_counts: pd.DataFrame, output: Path,
                 chance: float,
                 stem: str = "marble_incremental_task_fingerprinting") -> None:
    output.mkdir(parents=True, exist_ok=True)
    colors = {"graph": "#0072B2", "star": "#D55E00"}
    fig, axes = plt.subplots(1, 2, figsize=(9.2, 4.0))
    sets = ["Volume only", "Top 20", "All engineered"]
    x = np.arange(len(sets)); width = 0.34
    for offset, topology in zip((-width / 2, width / 2), ("graph", "star")):
        data = metrics[metrics.topology == topology].groupby("feature_set").balanced_accuracy.agg(["mean", "std"])
        axes[0].bar(x + offset, [data.loc[s, "mean"] for s in sets], width,
                    yerr=[data.loc[s, "std"] for s in sets], capsize=3,
                    color=colors[topology], alpha=.85, label=topology.capitalize())
    axes[0].set_xticks(x, ["Volume", "Top 20", "All"], fontsize=11)
    axes[0].set_xlabel("Feature set", fontsize=12)
    axes[0].set_ylabel("Balanced accuracy", fontsize=12)
    axes[0].set_title("(a) Feature engineering", fontsize=12)
    visibility_x = np.arange(len(TARGET_AGENT_COUNTS))
    for offset, topology in zip((-width / 2, width / 2), ("graph", "star")):
        data = (agent_counts[agent_counts.topology == topology]
                .groupby("visible_agents").balanced_accuracy.agg(["mean", "std"])
                .reindex(TARGET_AGENT_COUNTS))
        axes[1].bar(visibility_x + offset, data["mean"], width,
                    yerr=data["std"], capsize=3, color=colors[topology],
                    alpha=.85, label=topology.capitalize())
    axes[1].set_xlabel("Number of visible agents", fontsize=12)
    axes[1].set_ylabel("Balanced accuracy", fontsize=12)
    axes[1].set_title("(b) Partial agent visibility", fontsize=12)
    axes[1].set_xticks(visibility_x, [str(value) for value in TARGET_AGENT_COUNTS])
    for ax in axes:
        ax.axhline(chance, color="#777777", linestyle="--", linewidth=1,
                   label="Chance" if ax is axes[1] else None)
        ax.set_ylim(max(0.0, chance - .05), 1.02); ax.grid(axis="y", alpha=.25)
        ax.spines[["top", "right"]].set_visible(False); ax.tick_params(labelsize=10)
    handles, labels = axes[1].get_legend_handles_labels()
    order = [labels.index("Chance"), labels.index("Graph"), labels.index("Star")]
    fig.legend([handles[index] for index in order],
               [labels[index] for index in order], frameon=False,
               fontsize=10, loc="upper center", ncol=3,
               bbox_to_anchor=(.5, .995))
    fig.tight_layout(rect=(0, 0, 1, .90))
    for suffix in ("pdf", "png"):
        fig.savefig(output / f"{stem}.{suffix}", dpi=400, bbox_inches="tight")
    plt.close(fig)


def plot_agent_count_bars(agent_counts: pd.DataFrame, output: Path,
                          chance: float,
                          stem: str = "marble_visible_agent_count_bars") -> None:
    """Standalone grouped bars for nested up-to-k visible-agent traces."""
    output.mkdir(parents=True, exist_ok=True)
    colors = {"graph": "#0072B2", "star": "#D55E00"}
    counts = np.asarray(TARGET_AGENT_COUNTS)
    x = np.arange(len(counts))
    width = 0.34
    fig, ax = plt.subplots(figsize=(5.2, 3.8))
    for offset, topology in zip((-width / 2, width / 2), ("graph", "star")):
        data = (agent_counts[agent_counts.topology == topology]
                .groupby("visible_agents").balanced_accuracy.agg(["mean", "std"])
                .reindex(counts))
        ax.bar(x + offset, data["mean"], width, yerr=data["std"], capsize=4,
               color=colors[topology], alpha=.88, label=topology.capitalize())
    ax.axhline(chance, color="#777777", linestyle="--", linewidth=1.2,
               label="Chance")
    ax.set_xticks(x, [str(count) for count in counts])
    ax.set_xlabel("Number of visible agents", fontsize=14)
    ax.set_ylabel("Balanced accuracy", fontsize=14)
    ax.set_ylim(max(0.0, chance - .05), 1.02)
    ax.tick_params(axis="both", labelsize=12)
    ax.grid(axis="y", alpha=.25)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=10, loc="lower center", ncol=3,
              bbox_to_anchor=(.5, 1.01))
    fig.tight_layout()
    for suffix in ("pdf", "png"):
        fig.savefig(output / f"{stem}.{suffix}", dpi=400, bbox_inches="tight")
    plt.close(fig)


def plot_importance(importances: pd.DataFrame, output: Path,
                    stem: str = "marble_incremental_feature_importance") -> pd.DataFrame:
    summary = (importances.groupby(["topology", "feature"], as_index=False)
               .agg(mean_importance=("importance", "mean"),
                    std_importance=("importance", "std")))
    fig, axes = plt.subplots(1, 2, figsize=(9.2, 5.0), sharex=False)
    colors = {"graph": "#0072B2", "star": "#D55E00"}
    for ax, topology in zip(axes, ("graph", "star")):
        top = summary[summary.topology == topology].nlargest(10, "mean_importance").sort_values("mean_importance")
        labels = [name.replace("_", " ") for name in top.feature]
        ax.barh(range(len(top)), top.mean_importance, xerr=top.std_importance,
                color=colors[topology], alpha=.85, capsize=2)
        ax.set_yticks(range(len(top)), labels, fontsize=8)
        ax.set_xlabel("Decrease in balanced accuracy", fontsize=10)
        ax.set_title(f"{topology.capitalize()} topology", fontsize=11)
        ax.grid(axis="x", alpha=.22); ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    for suffix in ("pdf", "png"):
        fig.savefig(output / f"{stem}.{suffix}", dpi=400, bbox_inches="tight")
    plt.close(fig)
    return summary


def plot_families(families: pd.DataFrame, output: Path, chance: float,
                  stem: str = "marble_incremental_feature_families") -> pd.DataFrame:
    summary = (families.groupby(["topology", "family"], as_index=False)
               .agg(mean=("balanced_accuracy", "mean"), std=("balanced_accuracy", "std"),
                    feature_count=("feature_count", "first")))
    order = summary.groupby("family")["mean"].mean().sort_values().index.tolist()
    fig, axes = plt.subplots(1, 2, figsize=(9.2, 4.4), sharey=True)
    colors = {"graph": "#0072B2", "star": "#D55E00"}
    for ax, topology in zip(axes, ("graph", "star")):
        data = summary[summary.topology == topology].set_index("family").loc[order]
        ax.barh(range(len(order)), data["mean"], xerr=data["std"],
                color=colors[topology], alpha=.85, capsize=2)
        ax.set_yticks(range(len(order)), order, fontsize=9)
        ax.set_xlabel("Balanced accuracy", fontsize=10)
        ax.set_title(f"{topology.capitalize()} topology", fontsize=11)
        ax.axvline(chance, color="#777", linestyle="--", linewidth=1)
        ax.set_xlim(max(0.0, chance - .05), 1.02); ax.grid(axis="x", alpha=.22)
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    for suffix in ("pdf", "png"):
        fig.savefig(output / f"{stem}.{suffix}", dpi=400, bbox_inches="tight")
    plt.close(fig)
    return summary


def write_summaries(metrics: pd.DataFrame, partial: pd.DataFrame,
                    agent_counts: pd.DataFrame,
                    families: pd.DataFrame, cross: pd.DataFrame,
                    audit: pd.DataFrame, results: Path) -> None:
    main = (metrics.groupby(["topology", "feature_set"], as_index=False)
            .agg(balanced_accuracy_mean=("balanced_accuracy", "mean"),
                 balanced_accuracy_std=("balanced_accuracy", "std"),
                 macro_f1_mean=("macro_f1", "mean"), macro_f1_std=("macro_f1", "std")))
    visibility = (partial.groupby(["topology", "visible_fraction"], as_index=False)
                  .agg(balanced_accuracy_mean=("balanced_accuracy", "mean"),
                       balanced_accuracy_std=("balanced_accuracy", "std"),
                       macro_f1_mean=("macro_f1", "mean"), macro_f1_std=("macro_f1", "std")))
    main.to_csv(results / "task_fingerprinting_summary.csv", index=False)
    visibility.to_csv(results / "partial_visibility_summary.csv", index=False)
    count_summary = (agent_counts.groupby(["topology", "visible_agents"], as_index=False)
                     .agg(balanced_accuracy_mean=("balanced_accuracy", "mean"),
                          balanced_accuracy_std=("balanced_accuracy", "std"),
                          macro_f1_mean=("macro_f1", "mean"),
                          macro_f1_std=("macro_f1", "std")))
    count_summary.to_csv(results / "visible_agent_count_summary.csv", index=False)
    family_summary = (families.groupby(["topology", "family"], as_index=False)
                      .agg(balanced_accuracy_mean=("balanced_accuracy", "mean"),
                           balanced_accuracy_std=("balanced_accuracy", "std"),
                           macro_f1_mean=("macro_f1", "mean")))
    cross_summary = (cross.groupby(["train_topology", "test_topology"], as_index=False)
                     .agg(balanced_accuracy_mean=("balanced_accuracy", "mean"),
                          balanced_accuracy_std=("balanced_accuracy", "std"),
                          macro_f1_mean=("macro_f1", "mean")))
    family_summary.to_csv(results / "feature_family_summary.csv", index=False)
    cross_summary.to_csv(results / "cross_topology_summary.csv", index=False)
    audit_summary = {
        "captures": int(len(audit)),
        "partial_visibility_captures": int((audit.attributed_agents > 0).sum()),
        "graph_captures": int((audit.topology == "graph").sum()),
        "star_captures": int((audit.topology == "star").sum()),
        "unique_tasks_per_topology": audit.groupby("topology").group.nunique().to_dict(),
        "median_attributed_packet_fraction": float(audit.loc[audit.attributed_agents > 0, "attributed_packet_fraction"].median()),
    }
    (results / "audit_summary.json").write_text(json.dumps(audit_summary, indent=2) + "\n")
    print("\nMain task fingerprinting:\n", main.to_string(index=False))
    print("\nPartial visibility:\n", visibility.to_string(index=False))
    print("\nExact visible-agent counts:\n", count_summary.to_string(index=False))
    print("\nCross-topology transfer:\n", cross_summary.to_string(index=False))
    print("\nFeature families:\n", family_summary.to_string(index=False))
    print("\nAudit:\n", json.dumps(audit_summary, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--figures", type=Path, default=DEFAULT_FIGURES)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--one-repeat", action="store_true",
                        help="use only the lowest available successful repetition per task/topology")
    args = parser.parse_args()
    args.results.mkdir(parents=True, exist_ok=True)
    cached = [args.results / name for name in ("full_features.csv", "partial_agent_features.csv", "dataset_audit.csv")]
    if args.rebuild or not all(path.exists() for path in cached):
        full, partial, audit = extract(args.index, args.results, one_repeat=args.one_repeat)
    else:
        full, partial, audit = (pd.read_csv(path) for path in cached)
    chance = 1.0 / full.category.nunique()
    full[["capture_id", "category", "task_id", "repetition_id", "topology", "group"]].to_csv(
        args.results / "experiment_capture_snapshot.csv", index=False)
    metrics, importance, parameters = evaluate_full(full)
    partial_metrics = evaluate_partial(full, partial, parameters)
    agent_count_metrics = evaluate_agent_counts(full, partial, parameters)
    family_metrics = evaluate_families(full, parameters)
    cross_metrics = evaluate_cross_topology(full, parameters)
    metrics.to_csv(args.results / "task_fingerprinting_folds.csv", index=False)
    importance.to_csv(args.results / "permutation_importance_folds.csv", index=False)
    partial_metrics.to_csv(args.results / "partial_visibility_folds.csv", index=False)
    agent_count_metrics.to_csv(args.results / "visible_agent_count_folds.csv", index=False)
    family_metrics.to_csv(args.results / "feature_family_folds.csv", index=False)
    cross_metrics.to_csv(args.results / "cross_topology_folds.csv", index=False)
    category_tag = f"{full.category.nunique()}category"
    prefix = (f"marble_{category_tag}_one_repeat" if args.one_repeat
              else f"marble_{category_tag}_incremental")
    plot_results(metrics, agent_count_metrics, args.figures, chance,
                 f"{prefix}_task_fingerprinting")
    plot_agent_count_bars(agent_count_metrics, args.figures, chance,
                          f"{prefix}_visible_agent_count")
    importance_summary = plot_importance(importance, args.figures, f"{prefix}_feature_importance")
    importance_summary.to_csv(args.results / "permutation_importance_summary.csv", index=False)
    plot_families(family_metrics, args.figures, chance,
                  f"{prefix}_feature_families")
    write_summaries(metrics, partial_metrics, agent_count_metrics,
                    family_metrics, cross_metrics, audit, args.results)


if __name__ == "__main__":
    main()
