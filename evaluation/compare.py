"""
ColdScale — HPA vs ColdScale Comparison Tool
Reads experiment results from two directories and produces
a comparison table and summary.

Usage:
    python compare.py --hpa results/hpa_spike_20240101/ \
                      --coldscale results/coldscale_spike_20240101/ \
                      --output results/comparison_20240101.csv
"""

import argparse
import csv
import json
import logging
import os
import sys

logger = logging.getLogger("coldscale.compare")


def load_experiment(result_dir: str) -> dict:
    """Load experiment data from a result directory."""
    data = {}

    # Load summary stats
    summary_path = os.path.join(result_dir, "summary_stats.json")
    if os.path.exists(summary_path):
        with open(summary_path, "r", encoding="utf-8") as f:
            data["summary"] = json.load(f)
    else:
        logger.warning("No summary_stats.json in %s", result_dir)
        data["summary"] = {}

    # Load decisions log
    decisions_path = os.path.join(result_dir, "decisions.json")
    if os.path.exists(decisions_path):
        decisions = []
        with open(decisions_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        decisions.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        data["decisions"] = decisions
    else:
        data["decisions"] = []

    # Load Prometheus snapshot
    snap_path = os.path.join(result_dir, "prometheus_snapshot.json")
    if os.path.exists(snap_path):
        with open(snap_path, "r", encoding="utf-8") as f:
            data["snapshot"] = json.load(f)
    else:
        data["snapshot"] = {}

    return data


def compute_reaction_time(decisions: list) -> float:
    """
    Estimate reaction time: seconds between first spike detection
    and first SCALE_UP decision.
    """
    if not decisions:
        return float("inf")

    # Find the first SCALE_UP event
    for d in decisions:
        if d.get("decision") == "SCALE_UP":
            # Approximate: use the timestamp of the first scale-up
            # Reaction time is estimated from the spike onset
            return d.get("lookahead_sec", 0.0)

    return float("inf")


def compute_sla_violations(summary: dict) -> int:
    """Count SLA violations from summary stats."""
    latency_stats = summary.get("p95_latency_ms", {})
    return latency_stats.get("p95_violations", 0)


def compute_overprovision_minutes(decisions: list, interval_sec: int = 30) -> float:
    """
    Estimate minutes of over-provisioning.
    Over-provisioned if pods > needed by > 20%.
    """
    overprovision_intervals = 0
    for d in decisions:
        current = d.get("current_pods", 0)
        predicted_rps = d.get("predicted_rps", 0)
        capacity_per_pod = 10.0  # Default from config
        if predicted_rps > 0:
            needed = predicted_rps / capacity_per_pod
            if current > needed * 1.2:
                overprovision_intervals += 1

    return round(overprovision_intervals * interval_sec / 60.0, 2)


def compare(hpa_dir: str, coldscale_dir: str, output_path: str) -> dict:
    """
    Generate a comparison between HPA and ColdScale experiment runs.

    Returns:
        Dictionary with comparison metrics and file paths.
    """
    hpa = load_experiment(hpa_dir)
    cs = load_experiment(coldscale_dir)

    hpa_summary = hpa.get("summary", {})
    cs_summary = cs.get("summary", {})

    # Calculate metrics
    hpa_reaction = compute_reaction_time(hpa.get("decisions", []))
    cs_reaction = compute_reaction_time(cs.get("decisions", []))

    hpa_p95 = hpa_summary.get("p95_latency_ms", {}).get("max", 0)
    cs_p95 = cs_summary.get("p95_latency_ms", {}).get("max", 0)

    hpa_violations = compute_sla_violations(hpa_summary)
    cs_violations = compute_sla_violations(cs_summary)

    hpa_cost = hpa_summary.get("total_cost_usd", 0)
    cs_cost = cs_summary.get("total_cost_usd", 0)

    hpa_overprovision = compute_overprovision_minutes(hpa.get("decisions", []))
    cs_overprovision = compute_overprovision_minutes(cs.get("decisions", []))

    # MAPE only for ColdScale (HPA doesn't predict)
    cs_mape = None
    for d in reversed(cs.get("decisions", [])):
        if d.get("predictor_mape") is not None:
            cs_mape = d["predictor_mape"]
            break

    # Build comparison table
    metrics = [
        {
            "metric": "reaction_time_sec",
            "hpa_value": round(hpa_reaction, 1),
            "coldscale_value": round(cs_reaction, 1),
            "improvement_pct": round(
                (hpa_reaction - cs_reaction) / max(hpa_reaction, 0.01) * 100, 1
            ) if hpa_reaction != float("inf") else "N/A",
            "unit": "seconds",
        },
        {
            "metric": "p95_latency_spike_ms",
            "hpa_value": round(hpa_p95, 1),
            "coldscale_value": round(cs_p95, 1),
            "improvement_pct": round(
                (hpa_p95 - cs_p95) / max(hpa_p95, 0.01) * 100, 1
            ) if hpa_p95 > 0 else 0,
            "unit": "milliseconds",
        },
        {
            "metric": "sla_violations_count",
            "hpa_value": hpa_violations,
            "coldscale_value": cs_violations,
            "improvement_pct": round(
                (hpa_violations - cs_violations) / max(hpa_violations, 1) * 100, 1
            ),
            "unit": "count",
        },
        {
            "metric": "total_cost_usd",
            "hpa_value": round(hpa_cost, 4),
            "coldscale_value": round(cs_cost, 4),
            "improvement_pct": round(
                (hpa_cost - cs_cost) / max(hpa_cost, 0.0001) * 100, 1
            ),
            "unit": "USD",
        },
        {
            "metric": "overprovision_min",
            "hpa_value": hpa_overprovision,
            "coldscale_value": cs_overprovision,
            "improvement_pct": round(
                (hpa_overprovision - cs_overprovision)
                / max(hpa_overprovision, 0.01) * 100, 1
            ),
            "unit": "minutes",
        },
        {
            "metric": "predictor_mape_pct",
            "hpa_value": "N/A",
            "coldscale_value": cs_mape if cs_mape is not None else "N/A",
            "improvement_pct": "N/A",
            "unit": "percent",
        },
    ]

    # Write CSV
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["metric", "hpa_value", "coldscale_value", "improvement_pct", "unit"]
        )
        writer.writeheader()
        writer.writerows(metrics)

    logger.info("Comparison table written to %s", output_path)

    # Write summary JSON
    summary_path = output_path.replace(".csv", "_summary.json")
    summary = {
        "comparison": metrics,
        "hpa_dir": hpa_dir,
        "coldscale_dir": coldscale_dir,
    }
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    logger.info("Summary written to %s", summary_path)

    # Print readable summary
    print("\n" + "=" * 65)
    print("  ColdScale vs HPA — Comparison Results")
    print("=" * 65)
    print(f"  {'Metric':<25} {'HPA':>10} {'ColdScale':>10} {'Better':>10}")
    print("-" * 65)
    for m in metrics:
        print(
            f"  {m['metric']:<25} {str(m['hpa_value']):>10} "
            f"{str(m['coldscale_value']):>10} {str(m['improvement_pct']):>9}%"
        )
    print("=" * 65 + "\n")

    return summary


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="ColdScale — Compare HPA vs ColdScale experiment results"
    )
    parser.add_argument(
        "--hpa", required=True, help="Path to HPA experiment results directory"
    )
    parser.add_argument(
        "--coldscale", required=True,
        help="Path to ColdScale experiment results directory",
    )
    parser.add_argument(
        "--output", required=True, help="Output CSV path for comparison table"
    )
    args = parser.parse_args()

    compare(args.hpa, args.coldscale, args.output)
