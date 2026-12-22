#!/usr/bin/env python3
"""Reproduce user_llm_traffic_characteristics_combined.{pdf,png}."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", type=Path,
                        default=DATA / "user_llm" / "raw_data")
    parser.add_argument("--pcap-dir", type=Path,
                        help="Optional M*-C*-P*-S*.pcap directory to parse first")
    parser.add_argument("--output-dir", type=Path, default=HERE / "output")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    raw_dir = args.raw_dir.resolve()
    if args.pcap_dir:
        raw_dir = (HERE / "work" / "raw").resolve()
        raw_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run([
            sys.executable, str(HERE / "raw_extractor.py"),
            "--input-dir", str(args.pcap_dir.resolve()),
            "--output-dir", str(raw_dir), "--workers", str(args.workers),
        ], check=True)
    if not raw_dir.exists():
        raise FileNotFoundError(raw_dir)

    import plot_figure

    plot_figure.cadence.RAW = raw_dir
    plot_figure.signatures.RAW = raw_dir
    plot_figure.OUT = args.output_dir.resolve()
    plot_figure.main()
    print(args.output_dir / "user_llm_traffic_characteristics_combined.pdf")


if __name__ == "__main__":
    main()
