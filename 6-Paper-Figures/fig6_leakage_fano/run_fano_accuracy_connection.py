#!/usr/bin/env python3
"""Connect train-only family leakage estimates to classifier accuracy via Fano.

All operations are nested within the established five prompt-grouped folds.
For each family and fold:
  * imputation, individual leakage ranking, and NMI pruning use training only;
  * class-conditional densities and the Random Forest use the same selected
    features and training traces;
  * mutual information and classifier metrics use the same held-out traces.

The family density is the existing pipeline's conditional-independence
approximation: train-fitted univariate class-conditional densities are
multiplied after train-only redundancy pruning.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-fano-connection")
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from scipy.optimize import brentq
from scipy.special import logsumexp
from scipy.stats import t
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, balanced_accuracy_score
from sklearn.model_selection import StratifiedGroupKFold


HERE = Path(__file__).resolve().parent
COMMON = HERE.parent / "common"
sys.path.insert(0, str(COMMON))
import run_wefde_llm as leakage  # noqa: E402


# Step 1 (common/extract_user_llm_features.py) writes the feature table here.
INPUT = HERE.parent / "features" / "user_llm_engineered_features.csv"
MAPPING = COMMON / "ten_family_feature_mapping.csv"
OUT = HERE / "work" / "fano_results"
FIGURES = HERE / "output"
TABLES = HERE / "output"
FIGURE_BASENAME = "user_llm_leakage_fano_accuracy"
TABLE_BASENAME = "user_llm_fano_family_accuracy"
RESPONSE_ONLY = False
PLOT_EXCLUDED_FAMILIES = {"Response ordering"}
META = {
    "filename", "model_id", "model", "category", "prompt_id",
    "sample_id", "raw_frames",
}
K = 10
H_MODEL = float(np.log2(K))
MAX_ERROR = 1.0 - 1.0 / K
SEED = 2026
TREES = 500
N_SPLITS = 5
REDUNDANCY_THRESHOLD = 0.9
FAMILY_ORDER = [
    "Burst volume",
    "Packet size",
    "Response/overall timing",
    "Packet/byte rate",
    "Burst timing",
    "Directionality",
    "Ordering/concentration",
    "Traffic volume",
    "Early/late trace",
    "Request timing",
]
DISPLAY_NAMES = {
    "Response/overall timing": "Response timing",
    "Packet/byte rate": "Packet/byte rate",
    "Ordering/concentration": "Ordering",
    "Early/late trace": "Trace progression",
}
RESPONSE_FAMILIES = {
    "Response volume": [
        "response_packets",
        "response_payload_bytes",
    ],
    "Response packet size": [
        "response_payload_size_mean",
        "response_payload_size_std",
        "response_payload_size_min",
        "response_payload_size_q25",
        "response_payload_size_median",
        "response_payload_size_q75",
        "response_payload_size_max",
    ],
    "Response inter-arrival timing": [
        "response_iat_mean",
        "response_iat_std",
        "response_iat_min",
        "response_iat_q25",
        "response_iat_median",
        "response_iat_q75",
        "response_iat_max",
    ],
    "Response duration": [
        "response_duration",
    ],
    "Response rate": [
        "response_packets_per_second",
        "response_bytes_per_second",
    ],
    "Response burst packets": [
        "response_burst_count",
        "response_burst_packets_mean",
        "response_burst_packets_std",
        "response_burst_packets_q25",
        "response_burst_packets_median",
        "response_burst_packets_q75",
        "response_burst_packets_max",
    ],
    "Response burst bytes": [
        "response_burst_bytes_mean",
        "response_burst_bytes_std",
        "response_burst_bytes_min",
        "response_burst_bytes_q25",
        "response_burst_bytes_median",
        "response_burst_bytes_q75",
        "response_burst_bytes_max",
    ],
    "Response burst timing": [
        "response_burst_duration_mean",
        "response_burst_duration_std",
        "response_burst_duration_min",
        "response_burst_duration_q25",
        "response_burst_duration_median",
        "response_burst_duration_q75",
        "response_burst_duration_max",
        "response_burst_first_distance_mean",
        "response_burst_first_distance_std",
        "response_burst_first_distance_median",
        "response_burst_first_distance_max",
    ],
    "Response ordering": [
        "response_iat_lis_fraction",
        "response_iat_permutation_entropy",
        "response_iat_autocorrelation",
        "response_order_mean",
        "response_order_std",
        "response_order_median",
        "response_order_max",
    ],
    "Response concentration/progression": [
        "response_concentration20_mean",
        "response_concentration20_std",
        "response_concentration20_median",
        "response_concentration20_max",
        "first30_response_packets",
        "first30_response_bytes",
        "last30_response_packets",
        "last30_response_bytes",
    ],
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--plot-only",
        action="store_true",
        help="Regenerate the table and figure from saved fold summaries.",
    )
    parser.add_argument(
        "--response-only",
        action="store_true",
        help="Use the strict LLM-to-user response features in ten families.",
    )
    return parser.parse_args()


def configure_response_only() -> None:
    global OUT, FIGURE_BASENAME, TABLE_BASENAME, RESPONSE_ONLY
    global FAMILY_ORDER, DISPLAY_NAMES
    RESPONSE_ONLY = True
    OUT = HERE / "work" / "fano_response_only_results"
    FIGURE_BASENAME = "user_llm_response_only_leakage_fano_accuracy"
    TABLE_BASENAME = "user_llm_response_only_fano_family_accuracy"
    FAMILY_ORDER = list(RESPONSE_FAMILIES)
    DISPLAY_NAMES = {
        "Response volume": "Volume",
        "Response packet size": "Packet size",
        "Response inter-arrival timing": "Inter-arrival",
        "Response duration": "Duration",
        "Response rate": "Rate",
        "Response burst packets": "Burst packets",
        "Response burst bytes": "Burst bytes",
        "Response burst timing": "Burst timing",
        "Response ordering": "Ordering",
        "Response concentration/progression": "Progression",
    }


def h2(probability: float) -> float:
    if probability <= 0.0 or probability >= 1.0:
        return 0.0
    return float(
        -probability * np.log2(probability)
        -(1.0 - probability) * np.log2(1.0 - probability)
    )


def fano_error_lower_bound(conditional_entropy: float) -> float:
    conditional_entropy = float(np.clip(conditional_entropy, 0.0, H_MODEL))
    if conditional_entropy <= 1e-12:
        return 0.0
    if conditional_entropy >= H_MODEL - 1e-12:
        return MAX_ERROR

    def equation(error: float) -> float:
        return h2(error) + error * np.log2(K - 1) - conditional_entropy

    result = float(brentq(equation, 0.0, MAX_ERROR))
    return float(np.clip(result, 0.0, MAX_ERROR))


def quantile_codes(values: np.ndarray) -> np.ndarray:
    unique = np.unique(values)
    bins = min(20, unique.size)
    if bins <= 1:
        return np.zeros(len(values), dtype=int)
    return np.asarray(
        pd.qcut(values, q=bins, labels=False, duplicates="drop"), dtype=int
    )


def family_nmi(values: pd.DataFrame, features: list[str]) -> np.ndarray:
    return leakage.nmi_matrix(values, features)


def rank_training_features(
    train: pd.DataFrame,
    features: list[str],
    labels: np.ndarray,
    classes: np.ndarray,
    fold: int,
) -> tuple[pd.DataFrame, np.ndarray]:
    original_seed = leakage.RANDOM_SEED
    leakage.RANDOM_SEED = SEED + 1000 * fold
    analyzed = Parallel(n_jobs=4, prefer="threads")(
        delayed(leakage.analyze_feature)(
            index,
            feature,
            train[feature].to_numpy(float),
            labels,
            classes,
        )
        for index, feature in enumerate(features)
    )
    leakage.RANDOM_SEED = original_seed
    analyzed.sort(key=lambda row: row[0])
    ranking = pd.DataFrame(
        {
            "feature": features,
            "training_information_bits": [row[2] for row in analyzed],
        }
    ).sort_values(
        ["training_information_bits", "feature"],
        ascending=[False, True],
    )
    logpdf = np.stack([row[3] for row in analyzed]).astype(np.float64)
    return ranking, logpdf


def prune_family(
    ranking: pd.DataFrame,
    nmi: np.ndarray,
    all_features: list[str],
    family_features: set[str],
) -> list[str]:
    lookup = {feature: index for index, feature in enumerate(all_features)}
    selected: list[int] = []
    selected_names: list[str] = []
    for feature in ranking["feature"]:
        if feature not in family_features:
            continue
        index = lookup[feature]
        if selected and max(nmi[index, other] for other in selected) > (
            REDUNDANCY_THRESHOLD
        ):
            continue
        selected.append(index)
        selected_names.append(feature)
    if not selected_names:
        raise RuntimeError("a feature family became empty after pruning")
    return selected_names


def select_family_prefix(
    ranking: pd.DataFrame,
    logpdf: np.ndarray,
    nmi: np.ndarray,
    all_features: list[str],
    family_features: set[str],
    train_labels: np.ndarray,
    classes: np.ndarray,
) -> tuple[list[str], float]:
    """Training-only redundancy pruning and best-prefix selection.

    This reproduces the existing leakage pipeline's cumulative procedure, but
    performs both the ranking and prefix choice solely on the training fold.
    The classifier receives exactly the prefix used for the MI estimate.
    """
    lookup = {feature: index for index, feature in enumerate(all_features)}
    class_lookup = {label: index for index, label in enumerate(classes)}
    label_indices = np.asarray([class_lookup[label] for label in train_labels])
    retained_indices: list[int] = []
    retained_names: list[str] = []
    total = np.zeros((len(train_labels), len(classes)), dtype=np.float64)
    best_information = -np.inf
    best_names: list[str] = []

    for feature in ranking["feature"]:
        if feature not in family_features:
            continue
        index = lookup[feature]
        if retained_indices and max(
            nmi[index, other] for other in retained_indices
        ) > REDUNDANCY_THRESHOLD:
            continue
        retained_indices.append(index)
        retained_names.append(feature)
        total += logpdf[index]
        estimate, _ = leakage.leakage_from_logpdf(total, label_indices)
        estimate = float(np.clip(estimate, 0.0, H_MODEL))
        if estimate > best_information:
            best_information = estimate
            best_names = retained_names.copy()

    if not best_names:
        raise RuntimeError("a feature family produced no selected prefix")
    return best_names, float(best_information)


def fit_log_density(
    train_values: np.ndarray,
    train_labels: np.ndarray,
    test_values: np.ndarray,
    classes: np.ndarray,
) -> np.ndarray:
    """Fit one feature on training and return test log p(x|class)."""
    train_values = np.asarray(train_values, dtype=float)
    test_values = np.asarray(test_values, dtype=float)
    if leakage.is_discrete(train_values):
        unique = np.unique(train_values)
        lookup = {value: index for index, value in enumerate(unique)}
        alpha = 1e-9
        probabilities = np.empty((len(classes), len(unique) + 1), dtype=float)
        for class_index, label in enumerate(classes):
            values = train_values[train_labels == label]
            encoded = np.fromiter(
                (lookup[value] for value in values), dtype=int, count=len(values)
            )
            counts = np.bincount(encoded, minlength=len(unique)).astype(float)
            denominator = counts.sum() + alpha * (len(unique) + 1)
            probabilities[class_index, :-1] = (counts + alpha) / denominator
            probabilities[class_index, -1] = alpha / denominator
        test_encoded = np.fromiter(
            (lookup.get(value, len(unique)) for value in test_values),
            dtype=int,
            count=len(test_values),
        )
        return np.log(
            np.clip(probabilities[:, test_encoded].T, 1e-300, None)
        )

    models = [
        leakage.fit_akde(train_values[train_labels == label])
        for label in classes
    ]
    low = min(
        float(model.values.min() - 5 * model.bandwidths.max())
        for model in models
    )
    high = max(
        float(model.values.max() + 5 * model.bandwidths.max())
        for model in models
    )
    if not np.isfinite(low + high) or high <= low:
        return np.zeros((len(test_values), len(classes)), dtype=float)
    grid = np.linspace(low, high, leakage.GRID_SIZE)
    densities = np.vstack(
        [leakage.kde_density(model, grid) for model in models]
    )
    return np.column_stack(
        [
            np.log(
                np.clip(
                    np.interp(
                        test_values,
                        grid,
                        density,
                        left=1e-300,
                        right=1e-300,
                    ),
                    1e-300,
                    None,
                )
            )
            for density in densities
        ]
    )


def heldout_information(
    train: pd.DataFrame,
    test: pd.DataFrame,
    train_labels: np.ndarray,
    test_labels: np.ndarray,
    classes: np.ndarray,
    selected: list[str],
) -> float:
    total = np.zeros((len(test), len(classes)), dtype=float)
    for feature in selected:
        total += fit_log_density(
            train[feature].to_numpy(float),
            train_labels,
            test[feature].to_numpy(float),
            classes,
        )
    class_lookup = {label: index for index, label in enumerate(classes)}
    true_indices = np.asarray([class_lookup[label] for label in test_labels])
    contribution = (
        total[np.arange(len(test)), true_indices]
        - logsumexp(total, axis=1)
        + np.log(len(classes))
    ) / np.log(2)
    estimate = float(np.mean(contribution))
    return float(np.clip(estimate, 0.0, H_MODEL))


def confidence_interval(values: pd.Series, lower: float, upper: float) -> tuple[float, float]:
    array = values.to_numpy(float)
    mean = float(np.mean(array))
    if len(array) <= 1:
        return mean, mean
    half_width = float(
        t.ppf(0.975, len(array) - 1)
        * np.std(array, ddof=1)
        / np.sqrt(len(array))
    )
    return max(lower, mean - half_width), min(upper, mean + half_width)


def evaluate() -> tuple[pd.DataFrame, pd.DataFrame]:
    frame = pd.read_csv(INPUT)
    if RESPONSE_ONLY:
        mapping = pd.DataFrame(
            [
                {"feature": feature, "feature_family": family}
                for family, family_features in RESPONSE_FAMILIES.items()
                for feature in family_features
            ]
        )
    else:
        mapping = pd.read_csv(MAPPING)
    features = mapping["feature"].tolist()
    missing = sorted(set(features) - set(frame.columns))
    if missing:
        raise ValueError(f"missing mapped features: {missing}")
    expected_features = (
        sum(len(values) for values in RESPONSE_FAMILIES.values())
        if RESPONSE_ONLY else 168
    )
    if len(features) != expected_features or len(set(features)) != expected_features:
        raise ValueError(f"expected {expected_features} unique traffic features")
    if frame.duplicated(["model_id", "prompt_id", "sample_id"]).any():
        raise ValueError("duplicate capture identity")
    frame[features] = frame[features].apply(pd.to_numeric, errors="coerce")

    labels = frame["model_id"].astype(int).to_numpy()
    groups = frame["prompt_id"].astype(int).to_numpy()
    classes = np.sort(np.unique(labels))
    if len(classes) != K:
        raise ValueError("expected ten model classes")

    family_lookup = mapping.groupby("feature")["feature_family"].first()
    splitter = StratifiedGroupKFold(
        n_splits=N_SPLITS, shuffle=True, random_state=SEED
    )
    rows: list[dict[str, object]] = []
    selection_rows: list[dict[str, object]] = []

    for fold, (train_index, test_index) in enumerate(
        splitter.split(frame[features], labels, groups), 1
    ):
        if set(groups[train_index]) & set(groups[test_index]):
            raise AssertionError("prompt leakage across fold")

        imputer = SimpleImputer(strategy="constant", fill_value=0.0)
        train_values = pd.DataFrame(
            imputer.fit_transform(frame.iloc[train_index][features]),
            columns=features,
            index=train_index,
        )
        test_values = pd.DataFrame(
            imputer.transform(frame.iloc[test_index][features]),
            columns=features,
            index=test_index,
        )
        train_labels = labels[train_index]
        test_labels = labels[test_index]
        ranking, training_logpdf = rank_training_features(
            train_values, features, train_labels, classes, fold
        )
        nmi = family_nmi(train_values, features)

        for family in FAMILY_ORDER:
            family_features = set(
                mapping.loc[mapping["feature_family"].eq(family), "feature"]
            )
            selected, information = select_family_prefix(
                ranking,
                training_logpdf,
                nmi,
                features,
                family_features,
                train_labels,
                classes,
            )
            conditional_entropy = float(
                np.clip(H_MODEL - information, 0.0, H_MODEL)
            )
            fano_error = fano_error_lower_bound(conditional_entropy)
            fano_accuracy_upper = 1.0 - fano_error

            forest = RandomForestClassifier(
                n_estimators=TREES,
                criterion="gini",
                class_weight="balanced",
                max_features="sqrt",
                max_depth=None,
                min_samples_leaf=1,
                min_samples_split=2,
                bootstrap=True,
                n_jobs=-1,
                random_state=SEED + 100 * fold + FAMILY_ORDER.index(family),
            )
            forest.fit(train_values[selected], train_labels)
            prediction = forest.predict(test_values[selected]).astype(int)
            ordinary_accuracy = accuracy_score(test_labels, prediction)
            balanced_accuracy = balanced_accuracy_score(
                test_labels, prediction
            )
            ordinary_error = 1.0 - ordinary_accuracy

            if not (0.0 <= information <= H_MODEL):
                raise AssertionError("mutual information outside valid range")
            if not (0.0 <= fano_error <= MAX_ERROR):
                raise AssertionError("Fano error outside valid range")

            rows.append(
                {
                    "fold": fold,
                    "feature_family": family,
                    "selected_features": len(selected),
                    "information_bits": information,
                    "conditional_entropy_bits": conditional_entropy,
                    "fano_error_lower": fano_error,
                    "fano_accuracy_upper": fano_accuracy_upper,
                    "ordinary_accuracy": ordinary_accuracy,
                    "ordinary_error": ordinary_error,
                    "balanced_accuracy": balanced_accuracy,
                    "fano_gap_balanced": (
                        fano_accuracy_upper - balanced_accuracy
                    ),
                    "estimated_bound_below_observed_accuracy": (
                        ordinary_accuracy > fano_accuracy_upper
                    ),
                }
            )
            selection_rows.extend(
                {
                    "fold": fold,
                    "feature_family": family,
                    "feature": feature,
                    "training_rank": int(
                        ranking.reset_index(drop=True).index[
                            ranking.reset_index(drop=True)["feature"].eq(feature)
                        ][0]
                        + 1
                    ),
                }
                for feature in selected
            )
        print(f"Completed fold {fold}/{N_SPLITS}", flush=True)

    folds = pd.DataFrame(rows)
    selections = pd.DataFrame(selection_rows)
    summaries = []
    for family, group in folds.groupby("feature_family", sort=False):
        row: dict[str, object] = {
            "feature_family": family,
            "selected_features_mean": group["selected_features"].mean(),
            "estimated_bound_below_observed_folds": int(
                group["estimated_bound_below_observed_accuracy"].sum()
            ),
        }
        specifications = {
            "information_bits": (0.0, H_MODEL),
            "conditional_entropy_bits": (0.0, H_MODEL),
            "fano_error_lower": (0.0, MAX_ERROR),
            "fano_accuracy_upper": (1.0 / K, 1.0),
            "ordinary_accuracy": (0.0, 1.0),
            "ordinary_error": (0.0, 1.0),
            "balanced_accuracy": (0.0, 1.0),
            "fano_gap_balanced": (-1.0, 1.0),
        }
        for metric, (lower, upper) in specifications.items():
            row[f"{metric}_mean"] = group[metric].mean()
            low, high = confidence_interval(group[metric], lower, upper)
            row[f"{metric}_ci_low"] = low
            row[f"{metric}_ci_high"] = high
        summaries.append(row)
    summary = pd.DataFrame(summaries)
    summary["order"] = summary["feature_family"].map(
        {family: index for index, family in enumerate(FAMILY_ORDER)}
    )
    summary = summary.sort_values("order").drop(columns="order")

    OUT.mkdir(parents=True, exist_ok=True)
    folds.to_csv(OUT / "fano_family_fold_metrics.csv", index=False)
    selections.to_csv(OUT / "fano_family_selected_features.csv", index=False)
    summary.to_csv(OUT / "fano_family_summary.csv", index=False)
    metadata = {
        "traces": len(frame),
        "features": len(features),
        "traffic_view": (
            "strict LLM-to-user response only"
            if RESPONSE_ONLY else "complete bidirectional trace"
        ),
        "classes": K,
        "model_entropy_bits": H_MODEL,
        "split": "5-fold StratifiedGroupKFold over complete prompt IDs",
        "imputation": "constant zero fitted on each training fold",
        "feature_selection": (
            "training-only individual leakage ranking and NMI pruning at 0.9"
        ),
        "family_density": (
            "product of train-fitted univariate class-conditional densities"
        ),
        "classifier": {
            "type": "RandomForestClassifier",
            "n_estimators": TREES,
            "criterion": "gini",
            "class_weight": "balanced",
            "max_features": "sqrt",
            "random_state_base": SEED,
        },
    }
    (OUT / "methodology.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True)
    )
    return folds, summary


def latex_interval(mean: float, low: float, high: float, scale: float = 1.0) -> str:
    return f"{scale * mean:.2f} [{scale * low:.2f}, {scale * high:.2f}]"


def write_table(summary: pd.DataFrame) -> None:
    if RESPONSE_ONLY:
        summary = summary.sort_values(
            "information_bits_mean", ascending=False
        ).reset_index(drop=True)
    rows = []
    for item in summary.itertuples(index=False):
        name = DISPLAY_NAMES.get(item.feature_family, item.feature_family)
        rows.append(
            f"{name} & "
            f"{latex_interval(item.information_bits_mean, item.information_bits_ci_low, item.information_bits_ci_high)} & "
            f"{item.conditional_entropy_bits_mean:.2f} & "
            f"{latex_interval(item.fano_error_lower_mean, item.fano_error_lower_ci_low, item.fano_error_lower_ci_high, 100)} & "
            f"{latex_interval(item.fano_accuracy_upper_mean, item.fano_accuracy_upper_ci_low, item.fano_accuracy_upper_ci_high, 100)} & "
            f"{latex_interval(item.ordinary_accuracy_mean, item.ordinary_accuracy_ci_low, item.ordinary_accuracy_ci_high, 100)} & "
            f"{latex_interval(item.balanced_accuracy_mean, item.balanced_accuracy_ci_low, item.balanced_accuracy_ci_high, 100)} & "
            f"{latex_interval(item.fano_gap_balanced_mean, item.fano_gap_balanced_ci_low, item.fano_gap_balanced_ci_high, 100)} \\\\"
        )
    scope = "strict LLM-to-user response " if RESPONSE_ONLY else ""
    label = (
        "tab:fano-response-family-accuracy"
        if RESPONSE_ONLY else "tab:fano-family-accuracy"
    )
    text = "\n".join(
        [
            "\\begin{table*}[t]",
            "\\centering",
            f"\\caption{{Estimated model information, Fano bounds, and Random "
            f"Forest performance by {scope}feature family. Values are fold means with "
            "95\\% confidence intervals in brackets; entropy and information "
            "are in bits, and other quantities are percentages.}",
            f"\\label{{{label}}}",
            "\\scriptsize",
            "\\setlength{\\tabcolsep}{3pt}",
            "\\begin{tabular}{@{}lccccccc@{}}",
            "\\toprule",
            "\\textbf{Feature family} & $I(X;M)$ & $H(M\\mid X)$ & "
            "$P_e^{\\mathrm{Fano}}$ & $1-P_e^{\\mathrm{Fano}}$ & "
            "\\textbf{Accuracy} & \\textbf{Bal. accuracy} & "
            "$\\Delta_{\\mathrm{Fano}}$ \\\\",
            "\\midrule",
            *rows,
            "\\bottomrule",
            "\\end{tabular}",
            "\\end{table*}",
            "",
        ]
    )
    TABLES.mkdir(parents=True, exist_ok=True)
    (TABLES / f"{TABLE_BASENAME}.tex").write_text(text)
    (OUT / f"{TABLE_BASENAME}.tex").write_text(text)


def plot(summary: pd.DataFrame) -> None:
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.size": 12,
            "axes.labelsize": 12.5,
            "axes.titlesize": 13,
            "xtick.labelsize": 11,
            "ytick.labelsize": 11.5,
            "legend.fontsize": 10.5,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )
    if RESPONSE_ONLY:
        # The paper's Fig. 6 shows nine families (F1-F9); the ordering family
        # is computed and kept in the result files but not drawn.
        frame = summary.loc[
            ~summary["feature_family"].isin(PLOT_EXCLUDED_FAMILIES)
        ].sort_values(
            "information_bits_mean", ascending=False
        ).reset_index(drop=True)
    else:
        frame = (
            summary.set_index("feature_family")
            .loc[FAMILY_ORDER]
            .reset_index()
        )
    labels = [DISPLAY_NAMES.get(name, name) for name in frame["feature_family"]]
    family_ids = [f"F{i}" for i in range(1, len(labels) + 1)]
    fig, (ax_left, ax_right) = plt.subplots(
        1, 2, figsize=(7.15, 4.15),
        gridspec_kw={"wspace": 0.24, "width_ratios": [1.02, 1.2]},
    )

    # Panel (a): same feature-family leakage analysis, now estimated out of fold.
    y = np.arange(len(frame))
    information = frame["information_bits_mean"].to_numpy()
    information_error = np.vstack(
        [
            information - frame["information_bits_ci_low"].to_numpy(),
            frame["information_bits_ci_high"].to_numpy() - information,
        ]
    )
    information_error = np.maximum(information_error, 0.0)
    ax_left.barh(
        y,
        information,
        xerr=information_error,
        height=0.62,
        color="#35668F",
        edgecolor="#1F4059",
        linewidth=0.55,
        error_kw={
            "ecolor": "#B23A48",
            "elinewidth": 1.1,
            "capsize": 2.7,
            "capthick": 1.1,
        },
    )
    ax_left.axvline(H_MODEL, color="#333333", linestyle="--", linewidth=1)
    ax_left.set_xlim(0, 3.47)
    ax_left.set_yticks(y, family_ids)
    ax_left.invert_yaxis()
    ax_left.set_xlabel("Estimated leakage (bits)")
    ax_left.set_title(
        "(a) Response-family leakage"
        if RESPONSE_ONLY else "(a) Feature-family leakage",
        pad=6,
    )
    ax_left.grid(axis="x", color="#D7D7D7", linewidth=0.6, alpha=0.8)

    # Panel (b): Fano-derived ceiling and empirical classifier performance.
    x = np.arange(len(frame))
    offset = 0.11
    fano = 100 * frame["fano_accuracy_upper_mean"].to_numpy()
    fano_error = np.vstack(
        [
            fano - 100 * frame["fano_accuracy_upper_ci_low"].to_numpy(),
            100 * frame["fano_accuracy_upper_ci_high"].to_numpy() - fano,
        ]
    )
    fano_error = np.maximum(fano_error, 0.0)
    balanced = 100 * frame["balanced_accuracy_mean"].to_numpy()
    balanced_error = np.vstack(
        [
            balanced - 100 * frame["balanced_accuracy_ci_low"].to_numpy(),
            100 * frame["balanced_accuracy_ci_high"].to_numpy() - balanced,
        ]
    )
    balanced_error = np.maximum(balanced_error, 0.0)
    ax_right.errorbar(
        x - offset,
        fano,
        yerr=fano_error,
        fmt="o",
        color="#7A5195",
        markeredgecolor="#4B315D",
        markeredgewidth=0.55,
        markersize=5.2,
        elinewidth=1,
        capsize=2.6,
        label="Fano-derived accuracy upper bound",
    )
    ax_right.errorbar(
        x + offset,
        balanced,
        yerr=balanced_error,
        fmt="s",
        color="#D17A22",
        markeredgecolor="#8F4E10",
        markeredgewidth=0.55,
        markersize=5,
        elinewidth=1,
        capsize=2.6,
        label="Random Forest test accuracy",
    )
    ax_right.set_xticks(x, family_ids)
    ax_right.set_ylim(0, 105)
    ax_right.set_ylabel("Accuracy (%)")
    ax_right.set_title("(b) Fano bound and observed accuracy", pad=6)
    ax_right.grid(axis="y", color="#D7D7D7", linewidth=0.6, alpha=0.8)
    ax_left.xaxis.label.set_size(14.5)
    ax_left.tick_params(axis="x", labelsize=13)
    ax_right.tick_params(axis="x", labelsize=13)

    for axis in (ax_left, ax_right):
        axis.set_axisbelow(True)
        axis.spines[["top", "right"]].set_visible(False)

    # Shared legends outside both panels: one for plotted quantities and one
    # key mapping the compact family IDs used on both axes.
    series_handles, series_labels = ax_right.get_legend_handles_labels()
    fig.legend(
        series_handles,
        series_labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 0.94),
        ncol=2,
        frameon=False,
        handletextpad=0.5,
        columnspacing=1.4,
        fontsize=13.5,
    )
    key_handles = [
        plt.Line2D([], [], linestyle="none", label=f"{family_id}: {label}")
        for family_id, label in zip(family_ids, labels)
    ]
    fig.legend(
        handles=key_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, -0.015),
        ncol=5,
        frameon=False,
        handlelength=0,
        handletextpad=0,
        columnspacing=0.6,
        fontsize=13,
    )
    fig.subplots_adjust(left=0.08, right=0.99, bottom=0.30, top=0.78)
    FIGURES.mkdir(parents=True, exist_ok=True)
    for directory in (FIGURES, OUT):
        for suffix in ("pdf", "png"):
            fig.savefig(
                directory / f"{FIGURE_BASENAME}.{suffix}",
                dpi=500,
                bbox_inches="tight",
                pad_inches=0.025,
            )
    plt.close(fig)


def main() -> None:
    args = parse_args()
    if args.response_only:
        configure_response_only()
    if args.plot_only:
        folds = pd.read_csv(OUT / "fano_family_fold_metrics.csv")
        summary = pd.read_csv(OUT / "fano_family_summary.csv")
    else:
        folds, summary = evaluate()
    write_table(summary)
    plot(summary)
    print("\nFold-level validation:")
    print(
        folds.groupby("feature_family")[
            "estimated_bound_below_observed_accuracy"
        ].sum().to_string()
    )
    print("\nSummary:")
    columns = [
        "feature_family",
        "information_bits_mean",
        "conditional_entropy_bits_mean",
        "fano_error_lower_mean",
        "fano_accuracy_upper_mean",
        "ordinary_accuracy_mean",
        "balanced_accuracy_mean",
        "fano_gap_balanced_mean",
    ]
    print(summary[columns].to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
