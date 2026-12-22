#!/usr/bin/env python3
"""Reproduce marble_topology_transfer_agent_visibility.{pdf,png}."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"


def relocate(index_path: Path, dataset: Path, output: Path) -> Path:
    frame = pd.read_csv(index_path)
    captures = dataset / "captures_llm"

    def locate(value):
        # Hugging Face index: paths relative to the index folder
        # (captures_llm/..., jsons_llm/...). Older indexes: absolute paths,
        # with the PCAP and its .agent_calls.json both in captures_llm/.
        if pd.isna(value) or not str(value):
            return value
        path = Path(str(value))
        if not path.is_absolute() and (dataset / path).exists():
            return str(dataset / path)
        return str(captures / path.name)

    for column in ("llm_pcap", "agent_calls_json"):
        if column in frame:
            frame[column] = frame[column].map(locate)
    output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(output, index=False)
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-dir", type=Path,
                        default=DATA / "marble" / "captures_marble_incremental")
    parser.add_argument("--index", type=Path)
    parser.add_argument("--output-dir", type=Path, default=HERE / "output")
    parser.add_argument("--plot-only", action="store_true")
    args = parser.parse_args()
    dataset = args.dataset_dir.resolve()
    index = (args.index or dataset / "dataset_index.csv").resolve()
    work = (HERE / "work").resolve()
    transfer_results = work / "transfer"
    nested_results = work / "nested_visibility"
    repeated_results = work / "repeated_visibility"
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)

    if not args.plot_only:
        normalized = relocate(index, dataset, work / "dataset_index.csv")
        features_dir = work / "features"
        import run_incremental_analysis as extract

        extract.extract(normalized, features_dir, one_repeat=True)

        import analyze_topology_structure
        import run_transfer

        analyze_topology_structure.INPUT = features_dir / "full_features.csv"
        analyze_topology_structure.RESULTS = transfer_results
        analyze_topology_structure.FIGURES = output
        run_transfer.INPUT = features_dir / "full_features.csv"
        run_transfer.RESULTS = transfer_results
        run_transfer.main()

        import run_nested_visibility

        run_nested_visibility.INDEX = normalized
        run_nested_visibility.RESULTS = nested_results
        run_nested_visibility.CACHE = nested_results / "nested_agent_features.csv"
        run_nested_visibility.FIGURES = output
        run_nested_visibility.main()

        import run_repeated_visibility

        run_repeated_visibility.INDEX = normalized
        run_repeated_visibility.BASE_RESULTS = nested_results
        run_repeated_visibility.RESULTS = repeated_results
        run_repeated_visibility.CACHE = repeated_results / "repeated_nested_agent_features.csv"
        run_repeated_visibility.FIGURES = output
        run_repeated_visibility.main()

    import plot_figure

    plot_figure.TRANSFER = (
        HERE / "reference_results" / "topology_structure_averaged_folds.csv"
        if args.plot_only else
        transfer_results / "topology_structure_averaged_folds.csv"
    )
    plot_figure.VISIBILITY = (
        HERE / "reference_results" / "repeated_visibility_summary.csv"
        if args.plot_only else
        repeated_results / "repeated_visibility_summary.csv"
    )
    plot_figure.FIGURES = output
    plot_figure.main()
    print(output / "marble_topology_transfer_agent_visibility.pdf")


if __name__ == "__main__":
    main()
