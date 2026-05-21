"""
ColdScale — Automated Report Generator
Generates comparison reports with CSV, charts, and HTML summaries.
"""

import csv
import json
import logging
import os
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger("coldscale.report_generator")


def generate_report(
    hpa_dir: Optional[str] = None,
    coldscale_dir: Optional[str] = None,
    output_dir: str = "reports",
) -> str:
    """
    Generate a full experiment comparison report.

    If both HPA and ColdScale dirs are provided, generates comparison.
    If only one is provided, generates single-mode summary.

    Returns the path to the generated report directory.
    """
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    report_dir = os.path.join(output_dir, f"report_{timestamp}")
    os.makedirs(report_dir, exist_ok=True)

    logger.info("Generating report in %s", report_dir)

    # Load available data
    hpa_data = _load_summary(hpa_dir) if hpa_dir else None
    cs_data = _load_summary(coldscale_dir) if coldscale_dir else None

    # Generate CSV summary
    csv_path = os.path.join(report_dir, "summary.csv")
    _generate_csv(csv_path, hpa_data, cs_data)

    # Generate HTML report
    html_path = os.path.join(report_dir, "report.html")
    _generate_html(html_path, hpa_data, cs_data, timestamp)

    # Generate charts (if matplotlib available)
    try:
        _generate_charts(report_dir, hpa_data, cs_data)
    except ImportError:
        logger.warning("matplotlib not available, skipping chart generation")

    logger.info("Report generated: %s", report_dir)
    return report_dir


def _load_summary(result_dir: str) -> dict:
    """Load experiment summary from a result directory."""
    path = os.path.join(result_dir, "summary_stats.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _generate_csv(path: str, hpa: dict, cs: dict):
    """Generate comparison CSV."""
    metrics = [
        ("Avg RPS", _safe_get(hpa, "rps", "mean"), _safe_get(cs, "rps", "mean")),
        ("Max RPS", _safe_get(hpa, "rps", "max"), _safe_get(cs, "rps", "max")),
        ("Avg P95 Latency (ms)", _safe_get(hpa, "p95_latency_ms", "mean"), _safe_get(cs, "p95_latency_ms", "mean")),
        ("Max P95 Latency (ms)", _safe_get(hpa, "p95_latency_ms", "max"), _safe_get(cs, "p95_latency_ms", "max")),
        ("SLA Violations", _safe_get(hpa, "p95_latency_ms", "p95_violations"), _safe_get(cs, "p95_latency_ms", "p95_violations")),
        ("Avg Pods", _safe_get(hpa, "pods", "mean"), _safe_get(cs, "pods", "mean")),
        ("Max Pods", _safe_get(hpa, "pods", "max"), _safe_get(cs, "pods", "max")),
        ("Total Cost ($)", _safe_get(hpa, "total_cost_usd"), _safe_get(cs, "total_cost_usd")),
    ]

    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Metric", "HPA", "ColdScale", "Improvement %"])
        for name, hpa_val, cs_val in metrics:
            improvement = ""
            if isinstance(hpa_val, (int, float)) and isinstance(cs_val, (int, float)) and hpa_val != 0:
                improvement = f"{((hpa_val - cs_val) / abs(hpa_val)) * 100:.1f}%"
            writer.writerow([name, hpa_val or "N/A", cs_val or "N/A", improvement])

    logger.info("CSV written to %s", path)


def _generate_html(path: str, hpa: dict, cs: dict, timestamp: str):
    """Generate HTML report."""
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>ColdScale — Experiment Report</title>
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f0f17; color: #e8e8f0; padding: 40px; max-width: 900px; margin: 0 auto; }}
        h1 {{ color: #a5b4fc; border-bottom: 2px solid rgba(99,102,241,0.3); padding-bottom: 10px; }}
        h2 {{ color: #8b5cf6; margin-top: 30px; }}
        table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
        th, td {{ padding: 12px 16px; text-align: left; border-bottom: 1px solid rgba(255,255,255,0.06); }}
        th {{ background: #1c1c2e; color: #9ca3af; font-size: 12px; text-transform: uppercase; }}
        .positive {{ color: #10b981; }}
        .negative {{ color: #ef4444; }}
        .badge {{ display: inline-block; padding: 4px 10px; border-radius: 4px; font-size: 12px; font-weight: 600; }}
        .badge-green {{ background: rgba(16,185,129,0.15); color: #10b981; }}
        .badge-red {{ background: rgba(239,68,68,0.15); color: #ef4444; }}
        img {{ max-width: 100%; border-radius: 8px; margin: 10px 0; }}
        .footer {{ margin-top: 40px; padding-top: 20px; border-top: 1px solid rgba(255,255,255,0.06); color: #6b7280; font-size: 12px; }}
    </style>
</head>
<body>
    <h1>ColdScale — Experiment Report</h1>
    <p>Generated: {timestamp}</p>

    <h2>Performance Comparison</h2>
    <table>
        <tr><th>Metric</th><th>HPA</th><th>ColdScale</th><th>Result</th></tr>
        <tr>
            <td>Avg P95 Latency (ms)</td>
            <td>{_safe_get(hpa, 'p95_latency_ms', 'mean', 'N/A')}</td>
            <td>{_safe_get(cs, 'p95_latency_ms', 'mean', 'N/A')}</td>
            <td><span class="badge badge-green">Lower is better</span></td>
        </tr>
        <tr>
            <td>SLA Violations</td>
            <td>{_safe_get(hpa, 'p95_latency_ms', 'p95_violations', 'N/A')}</td>
            <td>{_safe_get(cs, 'p95_latency_ms', 'p95_violations', 'N/A')}</td>
            <td><span class="badge badge-green">Fewer is better</span></td>
        </tr>
        <tr>
            <td>Total Cost ($)</td>
            <td>{_safe_get(hpa, 'total_cost_usd', default='N/A')}</td>
            <td>{_safe_get(cs, 'total_cost_usd', default='N/A')}</td>
            <td><span class="badge badge-green">Lower is better</span></td>
        </tr>
        <tr>
            <td>Avg Pods</td>
            <td>{_safe_get(hpa, 'pods', 'mean', 'N/A')}</td>
            <td>{_safe_get(cs, 'pods', 'mean', 'N/A')}</td>
            <td>—</td>
        </tr>
    </table>

    <h2>Charts</h2>
    <p>See generated PNG files in this directory for detailed visualizations.</p>

    <div class="footer">
        <p>ColdScale v2.0 — Cold-Start Aware Predictive Autoscaler for Kubernetes</p>
    </div>
</body>
</html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    logger.info("HTML report written to %s", path)


def _generate_charts(report_dir: str, hpa: dict, cs: dict):
    """Generate comparison charts using matplotlib."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # Style
    plt.style.use("dark_background")
    plt.rcParams.update({
        "figure.facecolor": "#0f0f17",
        "axes.facecolor": "#1c1c2e",
        "axes.edgecolor": "#333",
        "grid.color": "#222",
    })

    # Bar chart: Key metrics comparison
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))

    # 1. Latency comparison
    labels = ["HPA", "ColdScale"]
    latency_vals = [
        _safe_get(hpa, "p95_latency_ms", "mean", default=0) or 0,
        _safe_get(cs, "p95_latency_ms", "mean", default=0) or 0,
    ]
    axes[0].bar(labels, latency_vals, color=["#ef4444", "#6366f1"], width=0.5)
    axes[0].set_title("Avg P95 Latency (ms)", color="#e8e8f0")
    axes[0].set_ylabel("ms")

    # 2. SLA Violations
    sla_vals = [
        _safe_get(hpa, "p95_latency_ms", "p95_violations", default=0) or 0,
        _safe_get(cs, "p95_latency_ms", "p95_violations", default=0) or 0,
    ]
    axes[1].bar(labels, sla_vals, color=["#ef4444", "#6366f1"], width=0.5)
    axes[1].set_title("SLA Violations", color="#e8e8f0")
    axes[1].set_ylabel("Count")

    # 3. Cost
    cost_vals = [
        _safe_get(hpa, "total_cost_usd", default=0),
        _safe_get(cs, "total_cost_usd", default=0),
    ]
    axes[2].bar(labels, cost_vals, color=["#ef4444", "#6366f1"], width=0.5)
    axes[2].set_title("Total Cost ($)", color="#e8e8f0")
    axes[2].set_ylabel("USD")

    plt.tight_layout()
    chart_path = os.path.join(report_dir, "comparison_chart.png")
    plt.savefig(chart_path, dpi=150, bbox_inches="tight")
    plt.close()
    logger.info("Chart saved to %s", chart_path)


def _safe_get(data: dict, *keys, default=None):
    """Safely traverse nested dict keys."""
    if data is None:
        return default
    current = data
    for key in keys:
        if isinstance(current, dict):
            current = current.get(key)
        else:
            return default
        if current is None:
            return default
    return current


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import argparse

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    parser = argparse.ArgumentParser(description="ColdScale report generator")
    parser.add_argument("--hpa", help="HPA results directory")
    parser.add_argument("--coldscale", help="ColdScale results directory")
    parser.add_argument("--output", default="reports", help="Output directory")
    args = parser.parse_args()

    path = generate_report(hpa_dir=args.hpa, coldscale_dir=args.coldscale, output_dir=args.output)
    print(f"Report generated: {path}")
