#!/usr/bin/env python3
"""Build the paper's 168-feature table for the 20-model scalability captures."""

from __future__ import annotations

import os
import sys
import argparse
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd


HERE = Path(__file__).resolve().parent
COMMON = HERE.parent / "common"
RAW = HERE / "work" / "scalability_raw"
BASE_OUTPUT = HERE / "work" / "matched_base"
OUTPUT = HERE / "work" / "scalability_engineered_features.csv"
CATALOG = COMMON / "feature_catalog.csv"

sys.path.insert(0, str(COMMON))
from base_features import extract_all  # noqa: E402
from extract_features import parse_extra_path  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", type=Path, default=RAW)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument(
        "--workers", type=int, default=max(1, min(os.cpu_count() or 1, 8))
    )
    args = parser.parse_args()
    BASE_OUTPUT.mkdir(parents=True, exist_ok=True)
    base = extract_all(args.raw_dir, args.workers)
    base.to_csv(BASE_OUTPUT / "cleaned_traffic_features.csv", index=False)

    paths = [args.raw_dir / name for name in base["filename"]]
    with Pool(args.workers) as pool:
        parsed = list(
            pool.imap_unordered(parse_extra_path, paths, chunksize=100)
        )
    extra = pd.DataFrame([row for row in parsed if row is not None])
    frame = base.merge(extra, on="filename", how="inner", validate="one_to_one")
    frame = frame.replace([np.inf, -np.inf], np.nan).fillna(0.0)

    features = pd.read_csv(CATALOG)["feature"].tolist()
    missing = sorted(set(features) - set(frame.columns))
    if missing:
        raise ValueError(f"Could not reproduce feature catalog: {missing}")
    identity = [
        "filename", "model_id", "model", "category", "prompt_id", "sample_id"
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    frame[identity + features].to_csv(args.output, index=False)
    print(
        f"Wrote {len(frame)} traces with {len(features)} features to "
        f"{args.output}"
    )


if __name__ == "__main__":
    main()
