#!/usr/bin/env python3
"""Characterize and fingerprint the complete user--LLM traffic dataset."""

from __future__ import annotations

import argparse
import math
import os
import re
from multiprocessing import Pool
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-raw100r-analysis")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score
from sklearn.model_selection import StratifiedGroupKFold


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEFAULT_INPUT = ROOT / "MaLLM" / "raw_data"
DEFAULT_OUTPUT = HERE / "results"
HEADER_RE = re.compile(r"^#\s*(\w+):\s*(.*)$")
ACK_SIZE_THRESHOLD = 74
L2_L3_L4_OVERHEAD = 66
STATS = ("mean", "std", "min", "q25", "median", "q75", "max")
CATEGORY_NAMES = {
    1: "Summarization",
    2: "Code generation",
    3: "Math/reasoning",
    4: "Adversarial",
    5: "Logic puzzles",
    6: "Technical explanation",
}
MODEL_SHORT = {
    1: "Llama-3.2-SRL-3B",
    2: "XtraGPT-3B",
    3: "Phi-4-Mini",
    4: "Glider",
    5: "AceReason-7B",
    6: "Qwen2.5-7B",
    7: "Typhoon2-8B",
    8: "LlamaTwin-8B",
    9: "Qwen3-14B",
    10: "MegaScience-14B",
}


def stats(values: np.ndarray, prefix: str) -> dict[str, float]:
    values = np.asarray(values, dtype=float)
    if not len(values):
        return {f"{prefix}_{name}": 0.0 for name in STATS}
    return {
        f"{prefix}_mean": float(np.mean(values)),
        f"{prefix}_std": float(np.std(values)),
        f"{prefix}_min": float(np.min(values)),
        f"{prefix}_q25": float(np.quantile(values, 0.25)),
        f"{prefix}_median": float(np.median(values)),
        f"{prefix}_q75": float(np.quantile(values, 0.75)),
        f"{prefix}_max": float(np.max(values)),
    }


def parse_one(path_text: str) -> dict[str, object] | None:
    path = Path(path_text)
    meta: dict[str, str] = {}
    raw_count = 0
    records: list[tuple[float, int, float]] = []
    with path.open() as handle:
        for line in handle:
            if line.startswith("#"):
                match = HEADER_RE.match(line.rstrip())
                if match:
                    meta[match.group(1)] = match.group(2)
                continue
            fields = line.rstrip().split("\t")
            if len(fields) < 7:
                continue
            try:
                timestamp, size = float(fields[1]), int(fields[4])
            except ValueError:
                continue
            raw_count += 1
            if fields[5] != "TCP" or size <= ACK_SIZE_THRESHOLD:
                continue
            source = fields[2]
            if source.endswith(".3"):
                direction = 1  # user -> LLM
            elif source.endswith(".2"):
                direction = -1  # LLM -> user
            else:
                continue
            # Approximate TCP payload length from the fixed collection stack.
            records.append((timestamp, direction, float(max(size - L2_L3_L4_OVERHEAD, 1))))
    if not records:
        return None
    records.sort()
    array = np.asarray(records)
    times = array[:, 0] - array[0, 0]
    directions = array[:, 1].astype(int)
    sizes = array[:, 2]
    request = directions == 1
    response = directions == -1
    duration = float(times[-1]) if len(times) > 1 else 0.0
    total_bytes = float(np.sum(sizes))
    request_bytes = float(np.sum(sizes[request]))
    response_bytes = float(np.sum(sizes[response]))
    result: dict[str, object] = {
        "filename": path.name,
        "model_id": int(meta["model_id"]),
        "model": meta["model"],
        "category": int(meta["category"]),
        "prompt_id": int(meta["prompt_id"]),
        "sample_id": int(meta["sample_id"]),
        "raw_frames": raw_count,
        "data_packets": len(sizes),
        "request_packets": int(np.sum(request)),
        "response_packets": int(np.sum(response)),
        "total_payload_bytes": total_bytes,
        "request_payload_bytes": request_bytes,
        "response_payload_bytes": response_bytes,
        "response_request_byte_ratio": response_bytes / max(request_bytes, 1.0),
        "response_packet_fraction": float(np.mean(response)),
        "duration_seconds": duration,
        "packets_per_second": len(sizes) / duration if duration else 0.0,
        "bytes_per_second": total_bytes / duration if duration else 0.0,
        "direction_changes": int(np.sum(np.diff(directions) != 0)),
    }
    result.update(stats(sizes, "payload_size"))
    result.update(stats(sizes[request], "request_payload_size"))
    result.update(stats(sizes[response], "response_payload_size"))
    result.update(stats(np.diff(times), "iat"))
    result.update(stats(np.diff(times[request]), "request_iat"))
    result.update(stats(np.diff(times[response]), "response_iat"))

    starts = np.r_[0, np.flatnonzero(np.diff(directions) != 0) + 1]
    ends = np.r_[starts[1:], len(directions)]
    burst_directions = directions[starts]
    burst_packets = (ends - starts).astype(float)
    burst_bytes = np.asarray([np.sum(sizes[a:b]) for a, b in zip(starts, ends)])
    burst_duration = np.asarray([times[b - 1] - times[a] for a, b in zip(starts, ends)])
    result.update({"burst_count": len(starts), "request_burst_count": int(np.sum(burst_directions == 1)), "response_burst_count": int(np.sum(burst_directions == -1))})
    for name, values in (("burst_packets", burst_packets), ("burst_bytes", burst_bytes), ("burst_duration", burst_duration)):
        result.update(stats(values, name))
        result.update(stats(values[burst_directions == 1], f"request_{name}"))
        result.update(stats(values[burst_directions == -1], f"response_{name}"))
    idle = np.diff(times)
    idle = idle[idle > 1.0]
    result.update({"idle_gap_count": len(idle), "idle_time_total": float(np.sum(idle)), "idle_time_fraction": float(np.sum(idle) / duration) if duration else 0.0, "idle_gap_max": float(np.max(idle)) if len(idle) else 0.0})
    return result


def extract_all(input_dir: Path, workers: int) -> pd.DataFrame:
    paths = sorted(str(path) for path in input_dir.glob("*.txt"))
    with Pool(workers) as pool:
        parsed = list(pool.imap_unordered(parse_one, paths, chunksize=100))
    rows = [row for row in parsed if row is not None]
    return pd.DataFrame(rows).sort_values(["model_id", "category", "prompt_id", "sample_id"]).reset_index(drop=True)


def ecdf(ax, values: np.ndarray, label: str) -> None:
    x = np.sort(np.asarray(values))
    ax.step(x, np.arange(1, len(x) + 1) / len(x), where="post", label=label, linewidth=1.5)


def descriptive_plots(frame: pd.DataFrame, output: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
    for model_id, group in frame.groupby("model_id"):
        ecdf(axes[0], group.data_packets, MODEL_SHORT[model_id])
        ecdf(axes[1], group.response_payload_bytes, MODEL_SHORT[model_id])
        ecdf(axes[2], group.duration_seconds, MODEL_SHORT[model_id])
    for ax, xlabel in zip(axes, ["Data-carrying TCP packets", "LLM→user payload bytes", "Session duration (s)"]):
        ax.set(xlabel=xlabel, ylabel="ECDF")
        ax.grid(alpha=0.3)
    axes[1].set_xscale("log")
    axes[2].set_xscale("log")
    axes[0].legend(frameon=False, fontsize=8)
    fig.suptitle("User-to-LLM traffic characteristics by model")
    fig.tight_layout()
    fig.savefig(output / "traffic_ecdfs_by_model.png", dpi=250, bbox_inches="tight")
    plt.close(fig)

    features = ["data_packets", "response_payload_bytes", "duration_seconds", "response_request_byte_ratio"]
    labels = ["Data packets", "Response payload bytes", "Duration (s)", "Response/request byte ratio"]
    fig, axes = plt.subplots(1, 4, figsize=(17, 4.5))
    categories = sorted(frame.category.unique())
    for ax, feature, ylabel in zip(axes, features, labels):
        values = [frame.loc[frame.category == category, feature].to_numpy() for category in categories]
        ax.boxplot(values, tick_labels=[CATEGORY_NAMES[c] for c in categories], showfliers=False)
        ax.set_ylabel(ylabel)
        ax.tick_params(axis="x", rotation=50, labelsize=7)
        ax.grid(axis="y", alpha=0.3)
        if feature in {"response_payload_bytes", "duration_seconds", "response_request_byte_ratio"}:
            ax.set_yscale("log")
    fig.suptitle("Traffic characteristics by prompt category (outliers hidden for readability)")
    fig.tight_layout()
    fig.savefig(output / "traffic_boxplots_by_category.png", dpi=250, bbox_inches="tight")
    plt.close(fig)

    sample = frame.sample(min(6000, len(frame)), random_state=2026)
    fig, ax = plt.subplots(figsize=(7, 5))
    for model_id, group in sample.groupby("model_id"):
        ax.scatter(group.request_payload_bytes, group.response_payload_bytes, s=7, alpha=0.25, label=MODEL_SHORT[model_id])
    ax.set(xlabel="User→LLM payload bytes", ylabel="LLM→user payload bytes", xscale="log", yscale="log", title="Request versus response traffic volume")
    ax.grid(alpha=0.25)
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(output / "request_response_scatter.png", dpi=250, bbox_inches="tight")
    plt.close(fig)


def fingerprint_experiment(frame: pd.DataFrame, target: str, output: Path, repeats: int, trees: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    metadata = {"filename", "model_id", "model", "category", "prompt_id", "sample_id", "raw_frames"}
    features = [column for column in frame.columns if column not in metadata]
    x = frame[features].to_numpy(float)
    y = frame[target].to_numpy()
    groups = frame.prompt_id.to_numpy()
    metrics, importance = [], []
    run = 0
    for repeat in range(repeats):
        splitter = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=2026 + repeat)
        for fold, (train, test) in enumerate(splitter.split(x, y, groups), start=1):
            run += 1
            model = RandomForestClassifier(n_estimators=trees, class_weight="balanced", max_features="sqrt", n_jobs=-1, random_state=2026 + run)
            model.fit(x[train], y[train])
            prediction = model.predict(x[test])
            metrics.append({"run": run, "repeat": repeat + 1, "fold": fold, "accuracy": accuracy_score(y[test], prediction), "balanced_accuracy": balanced_accuracy_score(y[test], prediction), "macro_f1": f1_score(y[test], prediction, average="macro")})
            order = np.argsort(-model.feature_importances_, kind="stable")
            ranks = np.empty_like(order)
            ranks[order] = np.arange(1, len(features) + 1)
            importance.extend({"run": run, "feature": name, "importance": value, "rank": rank} for name, value, rank in zip(features, model.feature_importances_, ranks))
    metrics_df, importance_df = pd.DataFrame(metrics), pd.DataFrame(importance)
    summary = importance_df.groupby("feature", as_index=False).agg(mean_importance=("importance", "mean"), std_importance=("importance", "std"), average_rank=("rank", "mean")).sort_values(["average_rank", "mean_importance"], ascending=[True, False]).reset_index(drop=True)
    summary.insert(0, "overall_rank", np.arange(1, len(summary) + 1))
    metrics_df.to_csv(output / f"{target}_grouped_cv_metrics.csv", index=False)
    summary.to_csv(output / f"{target}_feature_importance.csv", index=False)

    top = summary.head(20).feature.tolist()
    values = [importance_df.loc[importance_df.feature == name, "importance"].to_numpy() for name in top]
    fig, ax = plt.subplots(figsize=(11, 5.5))
    ax.boxplot(values, patch_artist=True, boxprops={"facecolor": "#dce9f6", "edgecolor": "#31688e"}, medianprops={"color": "#d1495b"}, showfliers=True)
    ax.set(xlabel=f"Feature rank (average across {run} grouped-CV fits)", ylabel="Mean decrease in Gini importance", title=f"Top 20 features for {target} fingerprinting")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(output / f"{target}_figure2_feature_importance.png", dpi=250, bbox_inches="tight")
    plt.close(fig)
    return metrics_df, summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--workers", type=int, default=max(1, min(os.cpu_count() or 1, 8)))
    parser.add_argument("--repeats", type=int, default=3, help="3 repeats x 5 folds = 15 importance observations")
    parser.add_argument("--trees", type=int, default=200)
    parser.add_argument("--extract-only", action="store_true", help="write cleaned features and stop")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    frame = extract_all(args.input_dir, args.workers)
    frame.to_csv(args.output_dir / "cleaned_traffic_features.csv", index=False)
    if args.extract_only:
        print(f"Wrote {len(frame)} valid traces to {args.output_dir / 'cleaned_traffic_features.csv'}")
        return
    descriptive_plots(frame, args.output_dir)
    model_metrics, model_importance = fingerprint_experiment(frame, "model_id", args.output_dir, args.repeats, args.trees)
    category_metrics, category_importance = fingerprint_experiment(frame, "category", args.output_dir, args.repeats, args.trees)
    lines = [
        f"{args.input_dir.name} traffic analysis",
        f"Source files: {len(list(args.input_dir.glob('*.txt')))}",
        f"Valid traces: {len(frame)}",
        f"Excluded traces with no data-carrying TCP frames: {len(list(args.input_dir.glob('*.txt'))) - len(frame)}",
        f"Models: {frame.model_id.nunique()}",
        f"Categories: {frame.category.nunique()}",
        f"Prompts: {frame.prompt_id.nunique()}",
        f"Repetitions per model/prompt: {frame.sample_id.nunique()}",
        f"Raw frames: {frame.raw_frames.sum()}",
        f"Retained data-carrying TCP frames: {frame.data_packets.sum()}",
        "",
        f"Model fingerprinting balanced accuracy: {model_metrics.balanced_accuracy.mean():.4f} +/- {model_metrics.balanced_accuracy.std():.4f}",
        f"Model fingerprinting macro-F1: {model_metrics.macro_f1.mean():.4f} +/- {model_metrics.macro_f1.std():.4f}",
        f"Category fingerprinting balanced accuracy: {category_metrics.balanced_accuracy.mean():.4f} +/- {category_metrics.balanced_accuracy.std():.4f}",
        f"Category fingerprinting macro-F1: {category_metrics.macro_f1.mean():.4f} +/- {category_metrics.macro_f1.std():.4f}",
        "", "Top model features:",
    ]
    lines.extend(f"{row.overall_rank}. {row.feature} ({row.mean_importance:.5f})" for row in model_importance.head(10).itertuples())
    lines.append("\nTop category features:")
    lines.extend(f"{row.overall_rank}. {row.feature} ({row.mean_importance:.5f})" for row in category_importance.head(10).itertuples())
    (args.output_dir / "summary.txt").write_text("\n".join(lines) + "\n")
    print((args.output_dir / "summary.txt").read_text())


if __name__ == "__main__":
    main()
