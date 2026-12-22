#!/usr/bin/env python3
"""AgentPrint Figure-2-style representative LLM-to-user traffic traces."""

from pathlib import Path
import os
import re

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-representative-signatures")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np


ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "MaLLM" / "raw_data"
OUT = ROOT / "paper" / "figures"
PROMPT = 51
WINDOW = 1.0
NAME_RE = re.compile(r"M(\d+)-C6-P51-S\d+\.txt$")
MODEL_NAMES = {
    1: "Llama-3.2-SRL-3B", 2: "XtraGPT-3B", 3: "Phi-4-Mini",
    4: "Glider", 5: "AceReason-7B", 6: "Qwen2.5-7B",
    7: "Typhoon2-8B", 8: "LlamaTwin-8B", 9: "Qwen3-14B",
    10: "MegaScience-14B",
}


def read_trace(path):
    requests, responses = [], []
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
                requests.append(timestamp)
            elif fields[2].endswith(".2"):
                responses.append((timestamp, frame_size))
    if not requests or not responses:
        return None
    responses.sort()
    first_response = responses[0][0]
    prior = [t for t in requests if t <= first_response]
    if not prior:
        return None
    origin = max(prior)
    times = np.asarray([t - origin for t, _ in responses])
    sizes = np.asarray([s for _, s in responses])
    # Selection statistics: latency, duration, packet count, and total volume.
    stats = np.asarray([times[0], times[-1], len(times), sizes.sum()], dtype=float)
    return times, sizes, stats


def representative(items):
    values = np.stack([item[1][2] for item in items])
    median = np.median(values, axis=0)
    scale = np.subtract(*np.quantile(values, [0.75, 0.25], axis=0))
    scale[scale == 0] = 1.0
    distance = np.sum(((values - median) / scale) ** 2, axis=1)
    return items[int(np.argmin(distance))]


def main():
    grouped = {model: [] for model in MODEL_NAMES}
    for path in sorted(RAW.glob(f"M*-C6-P{PROMPT}-S*.txt")):
        match = NAME_RE.match(path.name)
        if not match:
            continue
        trace = read_trace(path)
        if trace is not None:
            grouped[int(match.group(1))].append((path, trace))
    selected = {model: representative(items) for model, items in grouped.items()}
    xmax = int(np.ceil(max(item[1][0][-1] for item in selected.values())))
    edges = np.arange(0, xmax + WINDOW, WINDOW)
    centers = edges[:-1] + WINDOW / 2

    fig, axes = plt.subplots(1, 2, figsize=(11.2, 4.2), sharex=True)
    colors = plt.get_cmap("tab10").colors
    handles = []
    series = {}
    for index, model in enumerate(MODEL_NAMES):
        _, (times, sizes, _) = selected[model]
        counts, _ = np.histogram(times, bins=edges)
        volume, _ = np.histogram(times, bins=edges, weights=sizes / 1000.0)
        series[model] = (counts, volume)
        color = colors[index]
        axes[0].step(centers, counts, where="mid", color=color, lw=1.35,
                     alpha=.92)
        axes[1].step(centers, volume, where="mid", color=color, lw=1.35,
                     alpha=.92)
        handles.append(Line2D([0], [0], color=color, lw=1.5,
                              label=f"M{model}"))
    axes[0].set_title("(a) LLM→user packet count", fontsize=11)
    axes[1].set_title("(b) LLM→user byte volume", fontsize=11)
    axes[0].set_ylabel("Response packets / 1 s")
    axes[1].set_ylabel("Response volume / 1 s (kB)")
    for ax in axes:
        ax.grid(alpha=.22)
        ax.tick_params(labelsize=8)
        ax.set_xlim(0, xmax)
        ax.set_ylim(bottom=0)
        ax.set_xlabel("Time since final request (s)")
    fig.legend(
        handles=handles, loc="upper center", ncol=5, frameon=False,
        fontsize=7.5, bbox_to_anchor=(.5, 1.02),
    )
    fig.tight_layout(rect=(0, 0, 1, .86))
    OUT.mkdir(parents=True, exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"user_llm_temporal_signatures.{ext}", dpi=400,
                    bbox_inches="tight")
    plt.close(fig)

    for metric_index, stem, ylabel in (
        (0, "user_llm_response_packet_count", "Response packets / 1 s"),
        (1, "user_llm_response_byte_volume", "Response volume / 1 s (kB)"),
    ):
        single, ax = plt.subplots(figsize=(6.4, 4.8))
        for index, model in enumerate(MODEL_NAMES):
            ax.step(centers, series[model][metric_index], where="mid",
                    color=colors[index], lw=1.8, label=f"M{model}")
        ax.set(xlabel="Time since final request (s)", ylabel=ylabel,
               xlim=(0, xmax), ylim=(0, None))
        ax.xaxis.label.set_size(15)
        ax.yaxis.label.set_size(15)
        ax.tick_params(axis="both", labelsize=16)
        ax.grid(alpha=.22)
        ax.legend(loc="upper center", bbox_to_anchor=(.5, 1.48), ncol=2,
                  frameon=False, fontsize=10)
        single.tight_layout()
        for ext in ("png", "pdf"):
            single.savefig(OUT / f"{stem}.{ext}", dpi=400,
                           bbox_inches="tight")
            if stem == "user_llm_response_packet_count":
                single.savefig(
                    OUT / f"user_llm_response_packet_count_anonymized.{ext}",
                    dpi=400,
                    bbox_inches="tight",
                )
        plt.close(single)
    for model, (path, _) in selected.items():
        print(model, path.name)


if __name__ == "__main__":
    main()
