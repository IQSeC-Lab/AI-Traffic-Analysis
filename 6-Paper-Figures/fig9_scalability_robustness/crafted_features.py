#!/usr/bin/env python3
"""Fig. 9(a), step 1: features of the matched normal and crafted-prompt traces.

Copied from the paper's MaLLM/crafted_prompt_comparison/run_model_comparison.py
(its feature-extraction part; the MLP part is not used by Fig. 9).

Normal traces: category C5, prompts P41-P48 of the main experiment.
Crafted traces: prompts P1-P8 of the crafted-prompt experiment (same puzzles
with LLMmap-style trigger text). Writes work/crafted_matched/.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
COMMON = HERE.parent / "common"
sys.path.insert(0, str(COMMON))
import base_features as BASE_EXTRACTOR  # noqa: E402
import extract_features as EXTRA_EXTRACTOR  # noqa: E402

RESULTS = HERE / "work" / "crafted_matched"
META = {
    "filename", "model_id", "model", "category", "prompt_id", "sample_id",
    "raw_frames", "condition",
}
FIXED_COLUMNS = {"burst_packets_min", "burst_packets_median", "burst_duration_min"}


def expected_paths(raw_dir: Path, category: int, prompt_ids: list[int],
                   maximum_sample: int) -> list[Path]:
    paths = [
        raw_dir / f"M{model}-C{category}-P{prompt}-S{sample:03d}.txt"
        for model in range(1, 11)
        for prompt in prompt_ids
        for sample in range(1, maximum_sample + 1)
    ]
    missing = [path for path in paths if not path.exists()]
    if missing:
        raise FileNotFoundError(
            f"{raw_dir}: missing {len(missing)} matched traces; first={missing[0]}")
    return paths


def extract_condition(raw_dir: Path, condition: str, category: int,
                      prompt_ids: list[int], prompt_offset: int = 0,
                      maximum_sample: int = 10) -> pd.DataFrame:
    paths = expected_paths(raw_dir, category, prompt_ids, maximum_sample)
    base_rows = [BASE_EXTRACTOR.parse_one(str(path)) for path in paths]
    base = pd.DataFrame([row for row in base_rows if row is not None])

    EXTRA_EXTRACTOR.RAW = raw_dir
    extra_rows = [EXTRA_EXTRACTOR.parse_extra(path.name) for path in paths]
    extra = pd.DataFrame([row for row in extra_rows if row is not None])
    frame = base.merge(extra, on="filename", how="inner", validate="one_to_one")
    frame["condition"] = condition
    # Use a shared local prompt index so normal P41 maps to crafted P1, etc.
    frame["prompt_id"] = frame["prompt_id"] - prompt_offset
    frame["category"] = 1
    frame = (frame.replace([np.inf, -np.inf], np.nan).fillna(0.0)
             .sort_values(["model_id", "prompt_id", "sample_id"])
             .reset_index(drop=True))
    # If an early normal repetition has no usable TCP payload, replace it with
    # the next valid repetition from that same model--prompt cell.
    frame = (frame.groupby(["model_id", "prompt_id"], group_keys=False)
             .head(10).reset_index(drop=True))
    if len(frame) != 800:
        raise ValueError(f"{condition}: expected 800 valid traces, observed {len(frame)}")
    return frame



def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--normal-raw-dir", type=Path, required=True,
                        help="raw-complete folder of the dataset")
    parser.add_argument("--crafted-raw-dir", type=Path, required=True,
                        help="raw-crafted-paper folder of the dataset: the 800 "
                             "crafted-prompt traces used in the paper")
    parser.add_argument("--crafted-category", type=int, default=1,
                        help="category number in the crafted file names "
                             "(default: 1, as in raw-crafted-paper)")
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    normal = extract_condition(
        args.normal_raw_dir.resolve(), "Normal", category=5,
        prompt_ids=list(range(41, 49)), prompt_offset=40, maximum_sample=12)
    crafted = extract_condition(
        args.crafted_raw_dir.resolve(), "Crafted",
        category=args.crafted_category, prompt_ids=list(range(1, 9)))
    normal.to_csv(RESULTS / "normal_matched_features.csv", index=False)
    crafted.to_csv(RESULTS / "crafted_matched_features.csv", index=False)

    # Match the established 173-dimensional input schema. These three columns
    # are constant in the complete user--LLM feature table and are the only
    # engineered columns excluded by the existing classifier.
    common = [column for column in normal.columns
              if column in crafted.columns and column not in META
              and column not in FIXED_COLUMNS]
    nonnumeric = [column for column in common
                  if not pd.api.types.is_numeric_dtype(normal[column])]
    if nonnumeric:
        raise TypeError(f"Unexpected nonnumeric features: {nonnumeric}")
    (RESULTS / "feature_names.txt").write_text("\n".join(common) + "\n")
    print(f"Wrote {len(normal)} normal and {len(crafted)} crafted traces, "
          f"{len(common)} features, to {RESULTS}")


if __name__ == "__main__":
    main()
