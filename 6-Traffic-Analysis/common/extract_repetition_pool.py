#!/usr/bin/env python3
"""Build one nested user--LLM feature pool for repetition experiments."""

from __future__ import annotations

import argparse
import os
from multiprocessing import Pool

import numpy as np
import pandas as pd

from extract_features import BASE, OUT, parse_extra


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-repetitions", type=int, default=70)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    base = pd.read_csv(BASE)
    # Create one deterministic ordering per model--prompt pair. Consequently,
    # r=10 is a strict subset of r=40, which is a strict subset of r=70.
    base = (base.groupby(["model_id", "prompt_id"], group_keys=False)
            .sample(frac=1.0, random_state=2026)
            .reset_index(drop=True))
    base["repetition_rank"] = (base.groupby(["model_id", "prompt_id"])
                               .cumcount() + 1)
    base = base.loc[base.repetition_rank <= args.max_repetitions].copy()
    base = base.sort_values(["model_id", "prompt_id", "repetition_rank"])

    workers = max(1, min(os.cpu_count() or 1, 8))
    with Pool(workers) as pool:
        parsed = list(pool.imap_unordered(parse_extra, base.filename.tolist(),
                                          chunksize=100))
    extra = pd.DataFrame([row for row in parsed if row is not None])
    frame = base.merge(extra, on="filename", how="inner", validate="one_to_one")
    frame = frame.replace([np.inf, -np.inf], np.nan).fillna(0.0)
    destination = OUT / f"user_llm_engineered_features_r{args.max_repetitions}.csv"
    frame.to_csv(destination, index=False)
    print(f"Selected={len(base)}, augmented={len(frame)}, columns={len(frame.columns)}")
    print(destination)


if __name__ == "__main__":
    main()
