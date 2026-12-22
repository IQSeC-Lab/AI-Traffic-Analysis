#!/usr/bin/env python3
"""Step 1 for Figs. 5, 6 and 9(a): build the user-LLM feature tables.

Reads the packet lists of the main experiment (raw/raw-complete in the
Hugging Face dataset) and writes to 6-Traffic-Analysis/features/:
  cleaned_traffic_features.csv          base features of all 60,000 traces
  user_llm_engineered_features.csv      168 features, 10 traces per model-prompt pair
  user_llm_engineered_features_r100.csv 168 features, all traces
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE.parent / "features"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raw-dir", type=Path, required=True,
                        help="the raw-complete folder of the dataset")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    raw = args.raw_dir.resolve()
    out = args.output_dir.resolve()
    if not raw.is_dir():
        sys.exit(f"{raw} is not a folder. Extract raw-complete.zip first (see the README).")
    out.mkdir(parents=True, exist_ok=True)

    subprocess.run([sys.executable, str(HERE / "base_features.py"),
                    "--input-dir", str(raw), "--output-dir", str(out),
                    "--workers", str(args.workers), "--extract-only"], check=True)

    # Worker processes read the raw folder from the environment.
    os.environ["USER_LLM_RAW_DIR"] = str(raw)
    sys.path.insert(0, str(HERE))
    import extract_features
    extract_features.RAW = raw
    extract_features.BASE = out / "cleaned_traffic_features.csv"
    extract_features.OUT = out
    extract_features.main()

    import extract_repetition_pool
    extract_repetition_pool.BASE = extract_features.BASE
    extract_repetition_pool.OUT = out
    sys.argv = [sys.argv[0], "--max-repetitions", "100"]
    extract_repetition_pool.main()


if __name__ == "__main__":
    main()
