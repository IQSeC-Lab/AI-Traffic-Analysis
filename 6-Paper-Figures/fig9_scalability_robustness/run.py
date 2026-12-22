#!/usr/bin/env python3
"""Fig. 9: draw user_llm_scalability_robustness.{pdf,png}.

Panel (b), scalability, is computed here from the scalability PCAPs.
Panel (a), countermeasures, is computed first by crafted_features.py and
robustness.py; this script reads their result, work/robustness/robustness_paper_table.csv.
With --plot-only, both panels are drawn from the paper's saved results.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"


def basic_features(raw: Path, output: Path, workers: int) -> None:
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        sys.executable, str(HERE / "features_from_raw.py"),
        "--input-dir", str(raw), "--output-dir", str(output),
        "--workers", str(workers),
    ], check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scalability-pcap-dir", type=Path,
                        default=DATA / "user_llm" / "captures_scalability")
    parser.add_argument("--output-dir", type=Path, default=HERE / "output")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--plot-only", action="store_true")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)

    import analysis

    if args.plot_only:
        analysis.FIGURES = output
        analysis.plot(
            pd.read_csv(HERE / "reference_results" /
                        "scalability_summary.csv"),
            pd.read_csv(HERE / "reference_results" /
                        "robustness_conditions.csv"),
            pd.read_csv(HERE / "reference_results" /
                        "scalability_35feature_summary.csv"),
        )
    else:
        work = (HERE / "work").resolve()
        new_raw = work / "scalability_raw"
        engineered = work / "scalability_engineered_features.csv"
        basic = work / "scalability_35features"
        new_raw.mkdir(parents=True, exist_ok=True)
        subprocess.run([
            sys.executable, str(HERE / "raw_extractor.py"),
            "--input-dir", str(args.scalability_pcap_dir.resolve()),
            "--output-dir", str(new_raw), "--workers", str(args.workers),
        ], check=True)
        analysis.RAW = new_raw
        analysis.ENGINEERED_FEATURES = engineered
        subprocess.run([
            sys.executable, str(HERE / "extract_matched_features.py"),
            "--raw-dir", str(new_raw), "--output", str(engineered),
            "--workers", str(args.workers),
        ], check=True)
        basic_features(new_raw, basic, args.workers)
        analysis.RESULTS = work / "results"
        analysis.FIGURES = output
        analysis.LEGACY_FEATURES = basic
        analysis.main()
        robustness = HERE / "work" / "robustness" / "robustness_paper_table.csv"
        if not robustness.exists():
            sys.exit(f"{robustness} is missing: run crafted_features.py and "
                     "robustness.py first (see the README).")
        analysis.plot(
            pd.read_csv(analysis.RESULTS / "scalability_summary.csv"),
            pd.read_csv(robustness),
            pd.read_csv(analysis.RESULTS /
                        "scalability_35feature_summary.csv"),
        )
    print(output / "user_llm_scalability_robustness.pdf")


if __name__ == "__main__":
    main()
