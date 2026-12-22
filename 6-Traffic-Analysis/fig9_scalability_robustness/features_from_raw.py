#!/usr/bin/env python3
import os
import json
import bisect
import argparse
from collections import Counter
from multiprocessing import Pool
import numpy as np
from scipy.stats import entropy, skew, kurtosis

# INPUT_DIR = "raw_data_small_dataset/"
INPUT_DIR = "raw-scalability"
OUTPUT_DIR = "features-scalability"


def safe_stats(x):
    if len(x) == 0:
        return 0.0, 0.0, 0.0, 0.0
    return np.mean(x), np.std(x), np.min(x), np.max(x)


def permutation_entropy(signal, order=3):
    signal = np.asarray(signal)
    if len(signal) < order:
        return 0.0
    patterns = []
    for i in range(len(signal) - order + 1):
        pattern = tuple(np.argsort(signal[i:i+order]))
        patterns.append(pattern)
    counts = Counter(patterns)
    probs = np.array(list(counts.values()), dtype=float)
    probs /= probs.sum()
    return -np.sum(probs * np.log2(probs + 1e-12))


def lis_length(sequence):
    tails = []
    for x in sequence:
        idx = bisect.bisect_left(tails, x)
        if idx == len(tails):
            tails.append(x)
        else:
            tails[idx] = x
    return len(tails)


def maximum_average_rate(dt, sizes):
    duration = np.sum(dt)
    if duration <= 0:
        return 0.0
    return np.sum(sizes) / duration


def maximum_arrival_rate(dt):
    if len(dt) == 0:
        return 0.0
    return 1.0 / (np.mean(dt) + 1e-8)


def rate_variability(dt):
    if len(dt) == 0:
        return 0.0
    rates = 1.0 / (dt + 1e-8)
    return np.std(rates)


def timing_regularity(dt):
    if len(dt) < 2:
        return 0.0
    mean_dt = np.mean(dt)
    std_dt = np.std(dt)
    return mean_dt / (std_dt + 1e-8)


def compute_features(dt, sizes):
    feats = []

    mean_dt, std_dt, min_dt, max_dt = safe_stats(dt)
    p25_dt = np.percentile(dt, 25) if len(dt) > 0 else 0.0
    p50_dt = np.percentile(dt, 50) if len(dt) > 0 else 0.0
    p75_dt = np.percentile(dt, 75) if len(dt) > 0 else 0.0
    skew_dt = skew(dt) if len(dt) > 2 else 0.0
    kurt_dt = kurtosis(dt) if len(dt) > 3 else 0.0

    feats.extend([mean_dt, std_dt, min_dt, max_dt, p25_dt, p50_dt, p75_dt, skew_dt, kurt_dt])

    mean_sz, std_sz, min_sz, max_sz = safe_stats(sizes)
    p25_sz = np.percentile(sizes, 25) if len(sizes) > 0 else 0.0
    p50_sz = np.percentile(sizes, 50) if len(sizes) > 0 else 0.0
    p75_sz = np.percentile(sizes, 75) if len(sizes) > 0 else 0.0

    feats.extend([mean_sz, std_sz, min_sz, max_sz, p25_sz, p50_sz, p75_sz])

    duration = np.sum(dt)
    packet_rate = len(dt) / duration if duration > 0 else 0.0
    feats.append(packet_rate)

    if mean_dt + std_dt > 0:
        burstiness = (std_dt - mean_dt) / (std_dt + mean_dt + 1e-8)
    else:
        burstiness = 0.0
    feats.append(burstiness)

    if len(dt) > 1:
        hist_dt, _ = np.histogram(dt, bins=10, density=True)
        ent_dt = entropy(hist_dt + 1e-8)
    else:
        ent_dt = 0.0

    if len(sizes) > 1:
        hist_sz, _ = np.histogram(sizes, bins=10, density=True)
        ent_sz = entropy(hist_sz + 1e-8)
    else:
        ent_sz = 0.0

    feats.append(ent_dt)
    feats.append(ent_sz)

    dt_diff = np.diff(dt)
    mean_dt_diff = np.mean(dt_diff) if len(dt_diff) > 0 else 0.0
    std_dt_diff = np.std(dt_diff) if len(dt_diff) > 0 else 0.0
    feats.extend([mean_dt_diff, std_dt_diff])

    dt_acc = np.diff(dt_diff)
    mean_dt_acc = np.mean(dt_acc) if len(dt_acc) > 0 else 0.0
    std_dt_acc = np.std(dt_acc) if len(dt_acc) > 0 else 0.0
    feats.extend([mean_dt_acc, std_dt_acc])

    if len(dt) > 1 and len(dt) == len(sizes):
        corr = np.corrcoef(dt, sizes)[0, 1]
        if np.isnan(corr):
            corr = 0.0
    else:
        corr = 0.0
    feats.append(corr)

    if len(dt) > 0:
        feats.append(np.mean(dt * sizes))
    else:
        feats.append(0.0)

    if len(dt) > 0:
        feats.append(float(np.max(1.0 / (dt + 1e-8))))
    else:
        feats.append(0.0)

    max_avg_rate = maximum_average_rate(dt, sizes)
    max_arr_rate = maximum_arrival_rate(dt)
    feats.extend([max_avg_rate, max_arr_rate])

    regularity = timing_regularity(dt)
    rate_var = rate_variability(dt)
    feats.extend([regularity, rate_var])

    time_perm_entropy = permutation_entropy(dt)
    size_perm_entropy = permutation_entropy(sizes)
    feats.extend([time_perm_entropy, size_perm_entropy])

    time_lis = lis_length(dt)
    size_lis = lis_length(sizes)
    feats.extend([time_lis, size_lis])

    return np.asarray(feats, dtype=float)


def parse_raw_txt(filepath):
    with open(filepath) as f:
        lines = f.readlines()

    meta = {}
    data_lines = []
    for line in lines:
        line = line.strip()
        if line.startswith("#"):
            if ":" in line:
                key, val = line.lstrip("# ").split(":", 1)
                meta[key.strip()] = val.strip()
        elif line and not line.startswith("#"):
            data_lines.append(line)

    if not data_lines:
        return None, None

    times = []
    sizes = []
    for line in data_lines:
        parts = line.split("\t")
        if len(parts) >= 3:
            try:
                times.append(float(parts[1]))
                sizes.append(int(parts[4]))
            except (ValueError, IndexError):
                continue

    if len(times) < 3:
        return None, None

    times_a = np.array(times)
    sizes_a = np.array(sizes, dtype=float)
    delta_t = np.diff(times_a)
    times_a = times_a[1:]
    sizes_a = sizes_a[1:]

    return (times_a, sizes_a, delta_t), meta


def process_file(arguments):
    input_dir, output_dir, file = arguments
    base = os.path.splitext(file)[0]
    filepath = os.path.join(input_dir, file)

    try:
        result, meta = parse_raw_txt(filepath)
        if result is None:
            return "skip", file, "parse failed"

        times, sizes, delta_t = result
        model_key = meta.get("model", "unknown")
        prompt_id = int(meta.get("prompt_id", 0))
        sample_id = int(meta.get("sample_id", 0))

        feat = compute_features(delta_t, sizes)
        sample = {
            "features": feat.tolist(),
            "family": model_key,
            "size": "?",
            "model": model_key,
            "category": meta.get("category", ""),
            "topology": meta.get("topology", ""),
            "prompt_id": prompt_id,
            "sample_id": sample_id,
        }

        out_file = os.path.join(output_dir, f"{base}.json")
        with open(out_file, "w") as f:
            json.dump([sample], f)
        return "ok", file, len(feat)
    except Exception as error:
        return "error", file, str(error)


def main():
    parser = argparse.ArgumentParser(
        description="Compute the legacy JSON feature vectors from raw packet traces."
    )
    parser.add_argument("--input-dir", default=INPUT_DIR)
    parser.add_argument("--output-dir", default=OUTPUT_DIR)
    parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 1, 8))
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    files = sorted(file for file in os.listdir(args.input_dir) if file.endswith(".txt"))
    jobs = [(args.input_dir, args.output_dir, file) for file in files]
    counts = {"ok": 0, "skip": 0, "error": 0}
    feature_count = None

    with Pool(processes=max(1, args.workers)) as pool:
        for index, (status, file, detail) in enumerate(
                pool.imap_unordered(process_file, jobs, chunksize=50), start=1):
            counts[status] += 1
            if status == "ok":
                feature_count = detail
            else:
                print(f"[{status.upper()}] {file}: {detail}")
            if index % 2000 == 0 or index == len(files):
                print(f"Processed {index}/{len(files)}")

    print(
        f"Wrote {counts['ok']} JSON samples with {feature_count} features; "
        f"skipped={counts['skip']}, errors={counts['error']}"
    )


if __name__ == "__main__":
    main()
