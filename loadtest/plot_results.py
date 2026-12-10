"""Plots load-test and experiment results as HD figures (900 dpi by default).

Load tests:   python loadtest/plot_results.py loadtest/results/<stamp>
Experiments:  python loadtest/plot_results.py --experiments eval/results/<prefix>

Style: primary colours red, green, blue and orange; secondary purple and brown;
no grey. Solid, slightly bold black borders. Axes extend past the data so points
are not on the edge. Labels are spaced to avoid overlaps.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

PRIMARY = ["#d62728", "#2ca02c", "#1f77b4", "#ff7f0e"]  # red, green, blue, orange
SECONDARY = ["#9467bd", "#8c564b"]  # purple, brown
PALETTE = PRIMARY + SECONDARY


def style_axes(ax, xlabel: str, ylabel: str, title: str) -> None:
    ax.set_xlabel(xlabel, fontsize=12, fontweight="bold", labelpad=10)
    ax.set_ylabel(ylabel, fontsize=12, fontweight="bold", labelpad=10)
    ax.set_title(title, fontsize=14, fontweight="bold", pad=14)
    ax.tick_params(labelsize=10, width=1.4, length=5)
    for spine in ax.spines.values():
        spine.set_edgecolor("black")
        spine.set_linewidth(1.8)
    ax.grid(True, linestyle="--", linewidth=0.6, alpha=0.6)
    ax.margins(x=0.08, y=0.15)


def legend(ax) -> None:
    leg = ax.legend(frameon=True, fontsize=10, loc="best", edgecolor="black")
    leg.get_frame().set_linewidth(1.4)


def load_stats(folder: Path) -> pd.DataFrame:
    rows = []
    for csv in folder.glob("r*_u*_stats.csv"):
        m = re.match(r"r(\d+)_u(\d+)_stats\.csv", csv.name)
        if not m:
            continue
        df = pd.read_csv(csv)
        agg = df[df["Name"] == "Aggregated"]
        if agg.empty:
            continue
        agg = agg.iloc[0]
        rows.append({
            "replicas": int(m.group(1)),
            "users": int(m.group(2)),
            "rps": float(agg["Requests/s"]),
            "avg_ms": float(agg["Average Response Time"]),
            "p95_ms": float(agg["95%"]),
            "fail_pct": 100.0 * float(agg["Failure Count"]) / max(1.0, float(agg["Request Count"])),
        })
    return pd.DataFrame(rows).sort_values(["replicas", "users"])


def plot_load(folder: Path, dpi: int) -> None:
    df = load_stats(folder)
    if df.empty:
        raise SystemExit(f"no *_stats.csv files found in {folder}")
    df.to_csv(folder / "summary.csv", index=False)
    metrics = [
        ("rps", "Throughput (requests per second)", "Throughput vs concurrent users"),
        ("p95_ms", "P95 latency (ms)", "P95 latency vs concurrent users"),
        ("fail_pct", "Failure rate (%)", "Failure rate vs concurrent users"),
    ]
    for key, ylabel, title in metrics:
        fig, ax = plt.subplots(figsize=(11, 6.5))
        for i, (replicas, group) in enumerate(df.groupby("replicas")):
            ax.plot(group["users"], group[key], marker="o", markersize=8, linewidth=2.4,
                    color=PALETTE[i % len(PALETTE)], label=f"{replicas} replica(s)",
                    markeredgecolor="black", markeredgewidth=1.0)
        style_axes(ax, "Concurrent users", ylabel, title)
        legend(ax)
        fig.tight_layout()
        fig.savefig(folder / f"{key}_vs_users.png", dpi=dpi)
        plt.close(fig)
    print(f"wrote 3 figures and summary.csv to {folder}")


def plot_experiments(folder: Path, dpi: int) -> None:
    rows = []
    for summary in sorted(folder.glob("*/summary.json")):
        data = json.loads(summary.read_text())
        ragas = data.get("ragas", {}).get("means") or {}
        rows.append({
            "run": data["run_name"],
            "faithfulness": ragas.get("faithfulness"),
            "answer_relevancy": ragas.get("answer_relevancy"),
            "context_precision": ragas.get("context_precision"),
            "context_recall": ragas.get("context_recall"),
            "answer_correctness": ragas.get("answer_correctness"),
            "latency_p95_s": data["latency_s"]["p95"],
            "abstention_precision": data["abstention"]["precision"],
            "abstention_recall": data["abstention"]["recall"],
        })
    df = pd.DataFrame(rows)
    if df.empty:
        raise SystemExit(f"no summary.json files under {folder}")
    df.to_csv(folder / "experiment_summary.csv", index=False)

    quality = ["faithfulness", "answer_relevancy", "context_precision", "context_recall", "answer_correctness"]
    quality_df = df.dropna(subset=quality, how="all")
    if not quality_df.empty:
        fig, ax = plt.subplots(figsize=(12, 6.5))
        width = 0.8 / len(quality)
        x = range(len(quality_df))
        for i, metric in enumerate(quality):
            ax.bar([p + i * width for p in x], quality_df[metric].fillna(0), width=width * 0.92,
                   color=PALETTE[i % len(PALETTE)], edgecolor="black", linewidth=1.4, label=metric)
        ax.set_xticks([p + width * (len(quality) - 1) / 2 for p in x])
        ax.set_xticklabels(quality_df["run"], rotation=20, ha="right")
        ax.set_ylim(0, 1.15)
        style_axes(ax, "Configuration", "Score (0 to 1)", "RAGAS quality by configuration")
        legend(ax)
        fig.tight_layout()
        fig.savefig(folder / "ragas_quality.png", dpi=dpi)
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 6.5))
    ax.plot(df["latency_p95_s"], df["abstention_recall"].fillna(0), linestyle="none", marker="o",
            markersize=12, color=PRIMARY[2], markeredgecolor="black", markeredgewidth=1.2)
    for _, row in df.iterrows():
        ax.annotate(row["run"], (row["latency_p95_s"], row["abstention_recall"] or 0),
                    textcoords="offset points", xytext=(10, 8), fontsize=9)
    style_axes(ax, "End-to-end P95 latency (s)", "Abstention recall", "Quality versus latency trade-off")
    fig.tight_layout()
    fig.savefig(folder / "latency_vs_abstention.png", dpi=dpi)
    plt.close(fig)
    print(f"wrote experiment figures and experiment_summary.csv to {folder}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--experiments", action="store_true")
    parser.add_argument("--dpi", type=int, default=900)
    args = parser.parse_args()
    if args.experiments:
        plot_experiments(args.folder, args.dpi)
    else:
        plot_load(args.folder, args.dpi)
