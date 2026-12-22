#!/usr/bin/env python3
"""Reproduce marble_top10_rf_feature_importance.{pdf,png} from PCAPs."""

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
    features_dir = work / "features"
    ranking_dir = work / "ranking"
    importance_dir = work / "importance"
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)

    import plot_figure

    if args.plot_only:
        plot_figure.FIGURES = output
        raw = pd.read_csv(HERE / "reference_results" /
                          "rf_importance_repeats.csv")
        ranked = plot_figure.rank(raw)
        feature_path = work / "features" / "full_features.csv"
        if not feature_path.exists():
            raise FileNotFoundError(
                "--plot-only requires work/features/full_features.csv; "
                "run once without --plot-only to extract it from the PCAPs"
            )
        feature_frame = pd.read_csv(feature_path)
        workflow_path = (
            HERE / "reference_results" / "workflow_rf_importance_repeats.csv"
        )
        if workflow_path.exists():
            workflow_raw = pd.read_csv(workflow_path)
        else:
            workflow_raw, workflow_accuracy = (
                plot_figure.evaluate_workflow(feature_frame)
            )
            workflow_raw.to_csv(workflow_path, index=False)
            workflow_accuracy.to_csv(
                HERE / "reference_results" / "workflow_feature_accuracy.csv",
                index=False,
            )
        plot_figure.plot(raw, ranked, feature_frame, workflow_raw)
    else:
        normalized = relocate(index, dataset, work / "dataset_index.csv")
        import run_incremental_analysis as extract

        full, _, _ = extract.extract(normalized, features_dir, one_repeat=True)
        if full.empty:
            raise RuntimeError("No valid MARBLE captures were extracted")

        import rank_and_tune

        rank_and_tune.INPUT = features_dir / "full_features.csv"
        rank_and_tune.RESULTS = ranking_dir
        rank_and_tune.FIGURES = output
        rank_and_tune.main()

        plot_figure.INPUT = features_dir / "full_features.csv"
        plot_figure.PARAMETERS = ranking_dir / "selection_orders.csv"
        plot_figure.RESULTS = importance_dir
        plot_figure.FIGURES = output
        stale_reference = importance_dir / "rf_importance_repeats.csv"
        if stale_reference.exists():
            stale_reference.unlink()
        plot_figure.main()
    print(output / "marble_top10_rf_feature_importance.pdf")


if __name__ == "__main__":
    main()
