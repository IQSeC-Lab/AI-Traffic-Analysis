#!/usr/bin/env python3
"""WeFDE-style closed-world information-leakage analysis for LLM identity.

This is a Python port of the analysis design in Li, Guo, and Hopper (CCS'18):
equal class priors, adaptive class-conditional KDEs, 5,000 Monte Carlo samples,
mutual information in bits, NMI redundancy pruning, dependency clustering,
and cumulative leakage by feature category.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-wefde-llm")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from scipy.special import logsumexp
from sklearn.cluster import DBSCAN
from sklearn.metrics import normalized_mutual_info_score


HERE = Path(__file__).resolve().parent
INPUT = HERE.parent / "features" / "user_llm_engineered_features.csv"
MAPPING = HERE / "ten_family_feature_mapping.csv"
OUT = HERE.parent / "features" / "wefde_results"
FIGURES = OUT
META = {"filename", "model_id", "model", "category", "prompt_id", "sample_id", "raw_frames"}
MONTE_CARLO_SAMPLES = 5000
GRID_SIZE = 768
REDUNDANCY_THRESHOLD = 0.9
CLUSTER_EPS = 0.4
N_BOOTSTRAPS = 20
RANDOM_SEED = 2026


@dataclass
class AKDE:
    values: np.ndarray
    bandwidths: np.ndarray


def base_bandwidth(values: np.ndarray) -> float:
    std = float(np.std(values, ddof=1))
    q25, q75 = np.quantile(values, [0.25, 0.75])
    robust = float((q75 - q25) / 1.34)
    candidates = [v for v in (std, robust) if np.isfinite(v) and v > 0]
    if not candidates:
        return 0.001
    return max(0.9 * min(candidates) * len(values) ** (-0.2), 1e-9)


def fit_akde(values: np.ndarray) -> AKDE:
    values = np.asarray(values, float)
    h = base_bandwidth(values)
    if h <= 0.001 or np.unique(values).size <= 2:
        return AKDE(values, np.full(len(values), max(h, 0.001)))
    diff = (values[:, None] - values[None, :]) / h
    pilot = np.exp(-0.5 * diff * diff).mean(axis=1) / (np.sqrt(2 * np.pi) * h)
    pilot = np.clip(pilot, 1e-300, None)
    geometric = np.exp(np.mean(np.log(pilot)))
    factors = np.clip((pilot / geometric) ** -0.5, 0.25, 4.0)
    return AKDE(values, h * factors)


def kde_density(model: AKDE, points: np.ndarray) -> np.ndarray:
    points = np.asarray(points, float)
    output = np.empty(len(points), float)
    constant = np.sqrt(2 * np.pi)
    for start in range(0, len(points), 256):
        block = points[start:start + 256]
        z = (block[:, None] - model.values[None, :]) / model.bandwidths[None, :]
        output[start:start + len(block)] = (
            np.exp(-0.5 * z * z) / (constant * model.bandwidths[None, :])
        ).mean(axis=1)
    return np.clip(output, 1e-300, None)


def is_discrete(values: np.ndarray) -> bool:
    unique = np.unique(values)
    return unique.size <= 80 and np.allclose(unique, np.round(unique), atol=1e-9)


def discrete_analysis(values: np.ndarray, labels: np.ndarray, classes: np.ndarray,
                      rng: np.random.Generator) -> tuple[float, np.ndarray]:
    unique, encoded = np.unique(values, return_inverse=True)
    counts = np.zeros((len(classes), len(unique)), float)
    for ci, label in enumerate(classes):
        counts[ci] = np.bincount(encoded[labels == label], minlength=len(unique))
    probabilities = (counts + 1e-9) / (counts.sum(axis=1, keepdims=True) + 1e-9 * len(unique))
    per_class = MONTE_CARLO_SAMPLES // len(classes)
    contributions = []
    for ci in range(len(classes)):
        sampled = rng.choice(len(unique), per_class, p=counts[ci] / counts[ci].sum())
        true = probabilities[ci, sampled]
        mixture = probabilities[:, sampled].mean(axis=0)
        contributions.append(np.log2(true / mixture))
    leakage = float(np.clip(np.mean(np.concatenate(contributions)), 0, np.log2(len(classes))))
    logpdf = np.log(np.clip(probabilities[:, encoded].T, 1e-300, None)).astype(np.float32)
    return leakage, logpdf


def continuous_analysis(values: np.ndarray, labels: np.ndarray, classes: np.ndarray,
                        rng: np.random.Generator) -> tuple[float, np.ndarray]:
    models = [fit_akde(values[labels == label]) for label in classes]
    lo = min(float(model.values.min() - 5 * model.bandwidths.max()) for model in models)
    hi = max(float(model.values.max() + 5 * model.bandwidths.max()) for model in models)
    if not np.isfinite(lo + hi) or hi <= lo:
        return 0.0, np.zeros((len(values), len(classes)), np.float32)
    grid = np.linspace(lo, hi, GRID_SIZE)
    densities = np.vstack([kde_density(model, grid) for model in models])
    per_class = MONTE_CARLO_SAMPLES // len(classes)
    contributions = []
    for ci, model in enumerate(models):
        selected = rng.integers(0, len(model.values), per_class)
        samples = model.values[selected] + rng.normal(size=per_class) * model.bandwidths[selected]
        all_pdf = np.vstack([np.interp(samples, grid, row, left=1e-300, right=1e-300)
                             for row in densities])
        contributions.append(np.log2(np.clip(all_pdf[ci], 1e-300, None)
                                     / np.clip(all_pdf.mean(axis=0), 1e-300, None)))
    leakage = float(np.clip(np.mean(np.concatenate(contributions)), 0, np.log2(len(classes))))
    logpdf = np.column_stack([
        np.log(np.clip(np.interp(values, grid, row, left=1e-300, right=1e-300), 1e-300, None))
        for row in densities
    ]).astype(np.float32)
    return leakage, logpdf


def analyze_feature(index: int, name: str, values: np.ndarray, labels: np.ndarray,
                    classes: np.ndarray) -> tuple[int, str, float, np.ndarray]:
    rng = np.random.default_rng(RANDOM_SEED + index)
    if is_discrete(values):
        leakage, logpdf = discrete_analysis(values, labels, classes, rng)
    else:
        leakage, logpdf = continuous_analysis(values, labels, classes, rng)
    return index, name, leakage, logpdf


def quantile_codes(values: np.ndarray) -> np.ndarray:
    unique = np.unique(values)
    bins = min(20, unique.size)
    if bins <= 1:
        return np.zeros(len(values), int)
    return np.asarray(pd.qcut(values, q=bins, labels=False, duplicates="drop"), dtype=int)


def nmi_matrix(frame: pd.DataFrame, features: list[str]) -> np.ndarray:
    codes = [quantile_codes(frame[feature].to_numpy()) for feature in features]
    matrix = np.eye(len(features), dtype=np.float32)
    for i in range(len(features)):
        for j in range(i + 1, len(features)):
            value = normalized_mutual_info_score(codes[i], codes[j], average_method="max")
            matrix[i, j] = matrix[j, i] = value
    return matrix


def select_and_cluster(ranking: pd.DataFrame, matrix: np.ndarray,
                       features: list[str]) -> pd.DataFrame:
    lookup = {feature: i for i, feature in enumerate(features)}
    kept, rows = [], []
    for feature in ranking.feature:
        idx = lookup[feature]
        if kept and max(matrix[idx, other] for other in kept) > REDUNDANCY_THRESHOLD:
            rows.append({"feature": feature, "status": "Redundant", "cluster": 0})
        elif len(kept) < 100:
            kept.append(idx)
            rows.append({"feature": feature, "status": "Selected", "cluster": -1})
        if len(kept) >= 100:
            break
    if kept:
        distance = 1.0 - matrix[np.ix_(kept, kept)]
        np.fill_diagonal(distance, 0.0)
        labels = DBSCAN(eps=CLUSTER_EPS, min_samples=1, metric="precomputed").fit_predict(distance)
        cluster_map = {features[index]: int(label + 1) for index, label in zip(kept, labels)}
        for row in rows:
            if row["status"] == "Selected":
                row["cluster"] = cluster_map[row["feature"]]
    return pd.DataFrame(rows)


def leakage_from_logpdf(total: np.ndarray, label_indices: np.ndarray) -> tuple[float, np.ndarray]:
    contribution = (total[np.arange(len(total)), label_indices]
                    - logsumexp(total, axis=1) + np.log(total.shape[1])) / np.log(2)
    return float(np.clip(np.mean(contribution), 0, np.log2(total.shape[1]))), contribution


def cumulative_leakage(ranking: pd.DataFrame, logpdf: np.ndarray,
                       label_indices: np.ndarray, nmi: np.ndarray,
                       features: list[str]) -> tuple[pd.DataFrame, dict[str, np.ndarray]]:
    lookup = {feature: i for i, feature in enumerate(features)}
    rows, final_contributions = [], {}
    families = ["Total", *ranking.feature_family.drop_duplicates().tolist()]
    for family in families:
        candidates = ranking if family == "Total" else ranking.loc[ranking.feature_family == family]
        selected, total = [], np.zeros((len(label_indices), logpdf.shape[2]), np.float64)
        best_leakage = 0.0
        best_contribution = np.zeros(len(label_indices))
        for feature in candidates.feature:
            idx = lookup[feature]
            if selected and max(nmi[idx, other] for other in selected) > REDUNDANCY_THRESHOLD:
                continue
            selected.append(idx)
            total += logpdf[idx]
            leakage, contribution = leakage_from_logpdf(total, label_indices)
            if leakage > best_leakage:
                best_leakage = leakage
                best_contribution = contribution.copy()
            rows.append({"feature_family": family, "feature_count": len(selected),
                         "added_feature": feature,
                         "information_leakage_bits": best_leakage,
                         "raw_estimate_bits": leakage})
            if family == "Total" and len(selected) >= 100:
                break
        final_contributions[family] = best_contribution
    return pd.DataFrame(rows), final_contributions


def save_figure(fig: plt.Figure, stem: str) -> None:
    fig.tight_layout()
    for extension in ("png", "pdf"):
        fig.savefig(FIGURES / f"{stem}.{extension}", dpi=400, bbox_inches="tight")
    plt.close(fig)


def plot_distributions(frame: pd.DataFrame, ranking: pd.DataFrame) -> None:
    high = ranking.iloc[0].feature
    timing = ranking.loc[ranking.feature_family.eq("Response/overall timing")]
    low = timing.iloc[-1].feature if len(timing) else ranking.iloc[-1].feature
    medians = frame.groupby("model_id")[high].median().sort_values()
    model_a, model_b = int(medians.index[0]), int(medians.index[-1])
    colors = {model_a: "#ef2b22", model_b: "white"}
    names = frame.drop_duplicates("model_id").set_index("model_id").model.to_dict()
    fig, axes = plt.subplots(2, 1, figsize=(7.0, 5.2))
    for ax, feature in zip(axes, [low, high]):
        combined = frame.loc[frame.model_id.isin([model_a, model_b]), feature]
        bins = np.histogram_bin_edges(combined, bins=30)
        for model in [model_b, model_a]:
            values = frame.loc[frame.model_id == model, feature]
            ax.hist(values, bins=bins, color=colors[model], edgecolor="#222222",
                    linewidth=.65, alpha=1.0 if model == model_a else .75,
                    label=str(names.get(model, model)))
        ax.set_ylabel("Trace count", fontsize=12)
        ax.set_xlabel(feature.replace("_", " "), fontsize=12)
        ax.tick_params(labelsize=10)
        ax.legend(frameon=False, fontsize=9)
        ax.spines[["top", "right"]].set_visible(False)
    save_figure(fig, "user_llm_wefde_feature_distributions")


def plot_clusters(clustered: pd.DataFrame, mapping: pd.DataFrame) -> None:
    data = clustered.merge(mapping, on="feature", how="left")
    data["group"] = np.where(data.status.eq("Redundant"), "Redundant",
                             "Cluster " + data.cluster.astype(str))
    cluster_sizes = data.loc[data.status.eq("Selected"), "group"].value_counts()
    displayed = set(cluster_sizes.head(6).index)
    data.loc[data.status.eq("Selected") & ~data.group.isin(displayed), "group"] = "Other clusters"
    table = data.groupby(["feature_family", "group"]).size().unstack(fill_value=0)
    columns = sorted([c for c in table if c.startswith("Cluster")],
                     key=lambda x: int(x.split()[-1]))
    if "Other clusters" in table:
        columns.append("Other clusters")
    if "Redundant" in table:
        columns.append("Redundant")
    fig, ax = plt.subplots(figsize=(8.0, 5.0))
    left = np.zeros(len(table))
    cmap = plt.get_cmap("tab20")
    for i, column in enumerate(columns):
        values = table[column].to_numpy()
        color = "#777777" if column == "Redundant" else cmap(i)
        ax.barh(table.index, values, left=left, label=column, color=color, alpha=.9)
        left += values
    ax.set_xlabel("Number of features", fontsize=13)
    ax.tick_params(labelsize=10)
    ax.legend(frameon=False, fontsize=8, ncol=3)
    ax.spines[["top", "right"]].set_visible(False)
    save_figure(fig, "user_llm_wefde_feature_clusters")


def plot_ecdf(ranking: pd.DataFrame) -> None:
    values = np.sort(ranking.information_leakage_bits.to_numpy())
    y = np.arange(1, len(values) + 1) / len(values)
    fig, ax = plt.subplots(figsize=(6.2, 4.2))
    ax.step(values, y, where="post", color="#176B87", linewidth=2.2)
    ax.set_xlabel("Information leakage (bit)", fontsize=14)
    ax.set_ylabel("ECDF", fontsize=14)
    ax.set_ylim(0, 1.02)
    ax.grid(alpha=.22)
    ax.tick_params(labelsize=11)
    ax.spines[["top", "right"]].set_visible(False)
    save_figure(fig, "user_llm_wefde_individual_leakage_ecdf")


def plot_individual_families(ranking: pd.DataFrame) -> None:
    families = ranking.feature_family.drop_duplicates().tolist()
    fig, axes = plt.subplots(2, 5, figsize=(12.0, 5.2), sharey=True)
    for ax, family in zip(axes.flat, families):
        values = (ranking.loc[ranking.feature_family == family]
                  .sort_values("information_leakage_bits", ascending=False))
        ax.plot(np.arange(1, len(values) + 1), values.information_leakage_bits,
                color="#176B87", linewidth=1.4, marker=".", markersize=3)
        ax.set_title(family, fontsize=10)
        ax.set_xlabel("Feature index", fontsize=9)
        ax.tick_params(labelsize=8)
        ax.grid(alpha=.18)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0, 0].set_ylabel("Information leakage (bit)", fontsize=11)
    axes[1, 0].set_ylabel("Information leakage (bit)", fontsize=11)
    save_figure(fig, "user_llm_wefde_individual_leakage_by_family")


def plot_cumulative(cumulative: pd.DataFrame) -> None:
    families = cumulative.feature_family.drop_duplicates().tolist()
    fig, axes = plt.subplots(3, 4, figsize=(10.4, 7.1), sharey=True)
    for ax, family in zip(axes.flat, families):
        values = cumulative.loc[cumulative.feature_family == family]
        ax.plot(values.feature_count, values.information_leakage_bits,
                color="#176B87", linewidth=1.8)
        ax.set_title(family, fontsize=10)
        ax.set_xlabel("Most informative features", fontsize=8.5)
        ax.tick_params(labelsize=8)
        ax.grid(alpha=.18)
        ax.spines[["top", "right"]].set_visible(False)
    for ax in axes.flat[len(families):]:
        ax.axis("off")
    for row in range(3):
        axes[row, 0].set_ylabel("Leakage (bit)", fontsize=9)
    save_figure(fig, "user_llm_wefde_cumulative_leakage_by_family")


def plot_bootstrap(ranking: pd.DataFrame, individual_contrib: np.ndarray,
                   final_contrib: dict[str, np.ndarray]) -> pd.DataFrame:
    rng = np.random.default_rng(RANDOM_SEED)
    top = ranking.head(20).copy()
    feature_indices = top.feature_index.to_numpy(int)
    rows = []
    for trial in range(N_BOOTSTRAPS):
        sample = rng.integers(0, individual_contrib.shape[1], individual_contrib.shape[1])
        for rank, index in enumerate(feature_indices, 1):
            value = float(np.mean(individual_contrib[index, sample]))
            rows.append({"trial": trial, "kind": "feature", "name": str(rank),
                         "leakage": float(np.clip(value, 0, np.log2(10)))})
        for family, contribution in final_contrib.items():
            value = float(np.mean(contribution[sample]))
            rows.append({"trial": trial, "kind": "family", "name": family,
                         "leakage": float(np.clip(value, 0, np.log2(10)))})
    bootstrap = pd.DataFrame(rows)
    fig, axes = plt.subplots(2, 1, figsize=(7.4, 6.0))
    for ax, kind, label in zip(axes, ["feature", "family"],
                               ["Top 20 feature rank", "Feature family"]):
        sub = bootstrap.loc[bootstrap.kind == kind]
        order = [str(i) for i in range(1, 21)] if kind == "feature" else list(final_contrib)
        grouped = sub.groupby("name").leakage
        means = np.array([grouped.get_group(name).mean() for name in order])
        lower = np.array([grouped.get_group(name).quantile(.05) for name in order])
        upper = np.array([grouped.get_group(name).quantile(.95) for name in order])
        x = np.arange(len(order))
        ax.errorbar(x, means, yerr=[means - lower, upper - means], fmt="o",
                    color="#176B87", ecolor="#555555", capsize=2.5, markersize=4)
        ax.set_xticks(x, order, rotation=25 if kind == "family" else 0,
                      ha="right" if kind == "family" else "center")
        ax.set_xlabel(label, fontsize=11)
        ax.set_ylabel("Leakage (bit)", fontsize=11)
        ax.tick_params(labelsize=8)
        ax.grid(axis="y", alpha=.2)
        ax.spines[["top", "right"]].set_visible(False)
    save_figure(fig, "user_llm_wefde_bootstrap_confidence")
    return bootstrap


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    frame = pd.read_csv(INPUT).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    features = [c for c in frame.columns if c not in META and frame[c].nunique() > 1]
    mapping = pd.read_csv(MAPPING)
    mapping = mapping.loc[mapping.feature.isin(features)].copy()
    family_lookup = mapping.set_index("feature").feature_family
    labels = frame.model_id.to_numpy()
    classes = np.sort(np.unique(labels))
    class_lookup = {label: i for i, label in enumerate(classes)}
    label_indices = np.array([class_lookup[label] for label in labels], int)

    density_cache = OUT / "feature_class_log_densities.npz"
    ranking_cache = OUT / "individual_feature_leakage.csv"
    if density_cache.exists() and ranking_cache.exists():
        cached = np.load(density_cache)
        cached_features = cached["features"].astype(str).tolist()
        if cached_features != features:
            raise RuntimeError("Cached feature order does not match the current dataset")
        logpdf = cached["logpdf"]
        ranking = pd.read_csv(ranking_cache)
        print("Loaded cached individual leakage estimates.", flush=True)
    else:
        print(f"Estimating individual leakage for {len(features)} features...", flush=True)
        analyzed = Parallel(n_jobs=min(4, os.cpu_count() or 1), prefer="threads")(
            delayed(analyze_feature)(i, feature, frame[feature].to_numpy(float), labels, classes)
            for i, feature in enumerate(features)
        )
        analyzed.sort(key=lambda row: row[0])
        leakages = np.array([row[2] for row in analyzed])
        logpdf = np.stack([row[3] for row in analyzed]).astype(np.float32)
        np.savez_compressed(density_cache, logpdf=logpdf,
                            labels=label_indices, features=np.array(features))
        ranking = pd.DataFrame({"feature_index": np.arange(len(features)), "feature": features,
                                "information_leakage_bits": leakages})
        ranking["feature_family"] = ranking.feature.map(family_lookup)
        ranking = ranking.sort_values("information_leakage_bits", ascending=False).reset_index(drop=True)
        ranking.insert(0, "rank", np.arange(1, len(ranking) + 1))
        ranking.to_csv(ranking_cache, index=False)

    nmi_cache = OUT / "pairwise_nmi.npy"
    if nmi_cache.exists():
        nmi = np.load(nmi_cache)
        print("Loaded cached pairwise normalized mutual information.", flush=True)
    else:
        print("Estimating pairwise normalized mutual information...", flush=True)
        nmi = nmi_matrix(frame, features)
        np.save(nmi_cache, nmi)
    clustered = select_and_cluster(ranking, nmi, features)
    clustered.to_csv(OUT / "feature_redundancy_clusters.csv", index=False)

    cumulative, final_contributions = cumulative_leakage(
        ranking, logpdf, label_indices, nmi, features)
    cumulative.to_csv(OUT / "cumulative_family_leakage.csv", index=False)

    individual_contrib = np.empty((len(features), len(frame)), np.float32)
    for index in range(len(features)):
        _, individual_contrib[index] = leakage_from_logpdf(logpdf[index], label_indices)
    bootstrap = plot_bootstrap(ranking, individual_contrib, final_contributions)
    bootstrap.to_csv(OUT / "bootstrap_leakage.csv", index=False)

    plot_distributions(frame, ranking)
    plot_clusters(clustered, mapping)
    plot_ecdf(ranking)
    plot_individual_families(ranking)
    plot_cumulative(cumulative)
    print(ranking.head(20).to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
