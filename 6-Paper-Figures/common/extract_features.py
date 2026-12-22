#!/usr/bin/env python3
"""Augment the cleaned user--LLM feature table with ordering/burst features.

The base table is produced by raw100r_traffic_analysis/analyze.py from the
pre-parsed packet captures. This script adds relative-time, direction-only
features inspired by Hayes et al. and Tik-Tok. Absolute timestamps and endpoint
identifiers are not included in the output feature set.
"""

from __future__ import annotations

import math
import os
import re
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
# Worker processes re-import this module (macOS starts them fresh), so the
# raw-data folder is passed to them in the environment.
RAW = Path(os.environ.get("USER_LLM_RAW_DIR", ROOT / "MaLLM" / "raw_data"))
BASE = ROOT / "MaLLM" / "raw100r_traffic_analysis" / "results" / "cleaned_traffic_features.csv"
OUT = Path(__file__).resolve().parent / "results"
HEADER_RE = re.compile(r"^#\s*(\w+):\s*(.*)$")


def permutation_entropy(values: np.ndarray, order: int = 3) -> float:
    if len(values) < order + 1:
        return 0.0
    counts = {}
    for start in range(len(values) - order + 1):
        pattern = tuple(np.argsort(values[start:start + order], kind="stable"))
        counts[pattern] = counts.get(pattern, 0) + 1
    probabilities = np.asarray(list(counts.values()), float)
    probabilities /= probabilities.sum()
    entropy = -np.sum(probabilities * np.log2(probabilities))
    return float(entropy / math.log2(math.factorial(order)))


def lag1_autocorrelation(values: np.ndarray) -> float:
    values = np.asarray(values, float)
    if len(values) < 3 or np.var(values) == 0:
        return 0.0
    return float(np.corrcoef(values[:-1], values[1:])[0, 1])


def lis_fraction(values: np.ndarray) -> float:
    if len(values) < 2:
        return 0.0
    tails = []
    for value in values:
        index = int(np.searchsorted(tails, value))
        if index == len(tails):
            tails.append(value)
        else:
            tails[index] = value
    return len(tails) / len(values)


def summary(values: np.ndarray, prefix: str) -> dict[str, float]:
    values = np.asarray(values, float)
    if not len(values):
        return {f"{prefix}_{name}": 0.0 for name in ("mean", "std", "median", "max")}
    return {
        f"{prefix}_mean": float(np.mean(values)),
        f"{prefix}_std": float(np.std(values)),
        f"{prefix}_median": float(np.median(values)),
        f"{prefix}_max": float(np.max(values)),
    }


def parse_extra_path(path: Path) -> dict[str, float | str] | None:
    """Extract the additional features from an arbitrary raw trace path.

    Keeping this path-based entry point allows network-condition experiments
    to reuse the exact paper feature definitions without copying mutated files
    into the canonical ``raw_data`` directory.
    """

    path = Path(path)
    rows = []
    with path.open() as handle:
        for line in handle:
            if line.startswith("#"):
                continue
            fields = line.rstrip().split("\t")
            if len(fields) < 7:
                continue
            try:
                timestamp, frame_size = float(fields[1]), int(fields[4])
            except ValueError:
                continue
            if fields[5] != "TCP" or frame_size <= 74:
                continue
            if fields[2].endswith(".3"):
                direction = 1       # user -> LLM
            elif fields[2].endswith(".2"):
                direction = -1      # LLM -> user
            else:
                continue
            rows.append((timestamp, direction, max(frame_size - 66, 1)))
    if len(rows) < 2:
        return None
    values = np.asarray(sorted(rows), float)
    times = values[:, 0] - values[0, 0]
    directions, sizes = values[:, 1].astype(int), values[:, 2]
    request, response = directions == 1, directions == -1
    response_times, request_times = times[response], times[request]
    response_sizes = sizes[response]
    response_iat = np.diff(response_times)

    prior = request_times[request_times <= response_times[0]] if len(response_times) else np.array([])
    time_to_first_response = (
        float(response_times[0] - prior[-1]) if len(response_times) and len(prior)
        else (float(response_times[0]) if len(response_times) else 0.0)
    )
    response_duration = float(response_times[-1] - response_times[0]) if len(response_times) > 1 else 0.0

    result: dict[str, float | str] = {
        "filename": path.name,
        "time_to_first_response": time_to_first_response,
        "response_duration": response_duration,
        "response_packets_per_second": float(response.sum() / max(response_duration, 1e-9)),
        "response_bytes_per_second": float(response_sizes.sum() / max(response_duration, 1e-9)),
        "direction_change_fraction": float(np.mean(np.diff(directions) != 0)),
        "response_iat_lis_fraction": lis_fraction(response_iat),
        "response_iat_permutation_entropy": permutation_entropy(response_iat),
        "response_iat_autocorrelation": lag1_autocorrelation(response_iat),
    }

    # Hayes-style direction ordering list and first/last packet statistics.
    response_positions = np.flatnonzero(response) + 1
    request_positions = np.flatnonzero(request) + 1
    result.update(summary(response_positions, "response_order"))
    result.update(summary(request_positions, "request_order"))
    for label, selection in (("first30", slice(None, 30)), ("last30", slice(-30, None))):
        selected_direction, selected_sizes = directions[selection], sizes[selection]
        result[f"{label}_response_packets"] = float(np.sum(selected_direction == -1))
        result[f"{label}_request_packets"] = float(np.sum(selected_direction == 1))
        result[f"{label}_response_bytes"] = float(np.sum(selected_sizes[selected_direction == -1]))
        result[f"{label}_request_bytes"] = float(np.sum(selected_sizes[selected_direction == 1]))

    # Packet concentration in consecutive 20-packet blocks.
    concentration = []
    for start in range(0, len(directions), 20):
        concentration.append(np.sum(directions[start:start + 20] == -1))
    result.update(summary(np.asarray(concentration), "response_concentration20"))

    # One-second rate features over active elapsed time.
    second = np.floor(times).astype(int)
    result.update(summary(np.bincount(second), "packet_count_1s"))
    result.update(summary(np.bincount(second, weights=sizes), "byte_count_1s"))

    # Tik-Tok-inspired same-direction bursts and inter-burst timing. All burst
    # times are relative to trace start; absolute capture time is discarded.
    starts = np.r_[0, np.flatnonzero(np.diff(directions) != 0) + 1]
    ends = np.r_[starts[1:], len(directions)]
    burst_direction = directions[starts]
    burst_first, burst_last = times[starts], times[ends - 1]
    burst_median = np.asarray([np.median(times[a:b]) for a, b in zip(starts, ends)])
    burst_gap = burst_first[1:] - burst_last[:-1]
    inter_median = np.diff(burst_median)
    response_first = burst_first[burst_direction == -1]
    request_first = burst_first[burst_direction == 1]
    result.update(summary(burst_gap, "inter_burst_gap"))
    result.update(summary(inter_median, "inter_burst_median_distance"))
    result.update(summary(np.diff(response_first), "response_burst_first_distance"))
    result.update(summary(np.diff(request_first), "request_burst_first_distance"))
    return result


def parse_extra(filename: str) -> dict[str, float | str] | None:
    """Backward-compatible canonical-dataset entry point."""

    return parse_extra_path(RAW / filename)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = pd.read_csv(BASE)
    # Retain ten reproducibly sampled executions for every model--prompt pair.
    # All distinct prompts remain represented; grouped validation later keeps
    # every repetition of a prompt entirely within either train or test.
    base = (
        base.groupby(["model_id", "prompt_id"], group_keys=False)
        .sample(n=10, random_state=2026)
        .sort_values(["model_id", "prompt_id", "sample_id"])
        .reset_index(drop=True)
    )
    workers = max(1, min(os.cpu_count() or 1, 8))
    with Pool(workers) as pool:
        parsed = list(pool.imap_unordered(parse_extra, base.filename.tolist(), chunksize=100))
    extra = pd.DataFrame([row for row in parsed if row is not None])
    frame = base.merge(extra, on="filename", how="inner", validate="one_to_one")
    frame = frame.replace([np.inf, -np.inf], np.nan).fillna(0.0)
    frame.to_csv(OUT / "user_llm_engineered_features.csv", index=False)
    print(f"Selected traces: {len(base)}; augmented traces: {len(frame)}; columns: {len(frame.columns)}")


if __name__ == "__main__":
    main()
