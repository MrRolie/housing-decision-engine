"""
Reporting and visualization utilities.

This module provides functions for generating text reports and
plots from the analysis results.
"""

from typing import Dict, List, Optional

import numpy as np
import numpy.typing as npt
import matplotlib.pyplot as plt
import matplotlib.figure
from matplotlib.figure import Figure

from .money import money
from .config import single_path_run
from .market_scenario import LoadedScenarioPrior
from .models import (
    compute_verdict,
    ComparisonDeterministicResult,
    ComparisonMonteCarloResult,
    ComparisonSpec,
    AffordabilityReport,
    OptionResult,
    SimulationParams,
    EconomicParams,
    Verdict,
)
from .pv import pv_to_monthly_savings
from .unpriced import threshold_percent
# The assumption echo lives in the typed serialization core (readiness plan
# A.1); re-exported here so existing callers keep importing from reporting.
from .serialization import (  # noqa: F401
    affordability_lines,
    decisiveness_line,
    echo_value as _echo_value,
    format_assumptions,
    year1_cash_lines,
)


_LABEL = {"condo": "Condo", "house": "House", "rent": "Rent", "wait": "Wait, then buy"}


def verdict_line(verdict: Optional[Verdict]) -> Optional[str]:
    """The console's one verdict sentence, in the verdict's three states
    (ruled 2026-09-04): `Cheapest: …` on an option, `Too close to call: …` on
    a tie, and on a disagreement both figures — the central case's margin and
    the majority's probability — since served answers showed a table reading
    "rent, not decisive" beside a 66% house column. Built once here for the
    text report and the -q summary line; None when nothing was compared.
    """
    if verdict is None or verdict.runner_up is None:
        return None
    best, runner = _LABEL[verdict.best], _LABEL[verdict.runner_up]
    if verdict.state == "disagreement":
        return (
            f"Best guess says {best} by {money(verdict.margin_pv)} ({verdict.margin_frac:.1%}) "
            f"vs {runner}; most futures say {_LABEL[verdict.mc_best]} "
            f"({verdict.mc_prob_best:.0%} cheapest) — the two disagree, not decisive"
        )
    if verdict.decisive:
        return f"Cheapest: {best} saves {money(verdict.margin_pv)} vs {runner} (runner-up)"
    return (
        f"Too close to call: {best} edges {runner} by "
        f"{money(verdict.margin_pv)} ({verdict.margin_frac:.1%})"
    )


def format_text_report(
    det: ComparisonDeterministicResult,
    mc: Optional[ComparisonMonteCarloResult],
    sim: SimulationParams,
    econ: EconomicParams,
    spec: Optional[ComparisonSpec] = None,
    prior: Optional["LoadedScenarioPrior"] = None,
    raw: Optional[Dict] = None,
) -> str:
    """
    Generate a formatted text report of the analysis results.

    Args:
        det: Deterministic comparison results
        mc: Monte Carlo comparison results (optional)
        sim: Simulation parameters
        econ: Economic parameters
        spec: Full ComparisonSpec (optional) — emits the assumption echo
            header (audit U1) when provided
        raw: the YAML mapping the spec was loaded from (optional) — lets the
            financing line re-derive closing costs along the price

    Returns:
        Formatted string report
    """
    lines = []

    if spec is not None:
        lines.append("Assumptions")
        lines.extend(f"  {line}" for line in format_assumptions(spec, prior, raw))
        lines.append("")

    # Per-option PV totals
    # `hbp_repayment_pv` exists only under an opt-in `tax:` block with a Home
    # Buyers' Plan; at zero it is not printed, so every run without one reads
    # exactly as before (the --json breakdown always carries it).
    def _shown(key: str, value: float) -> bool:
        return not (key == "hbp_repayment_pv" and value == 0.0)

    if det.condo is not None:
        lines.append(f"Condo  total PV:  {money(det.condo.total_pv):>13}")
        for k, v in det.condo.breakdown.items():
            if _shown(k, v):
                lines.append(f"  {k}: {money(v):>13}")
    if det.house is not None:
        lines.append(f"House  total PV:  {money(det.house.total_pv):>13}")
        for k, v in det.house.breakdown.items():
            if _shown(k, v):
                lines.append(f"  {k}: {money(v):>13}")
    if det.rent is not None:
        lines.append(f"Rent   total PV:  {money(det.rent.total_pv):>13}")
        for k, v in det.rent.breakdown.items():
            lines.append(f"  {k}: {money(v):>13}")
    # Rent now, buy later: the fourth option the verdict ranks.
    if det.wait is not None:
        lines.append(f"Wait   total PV:  {money(det.wait.total_pv):>13}")
        for k, v in det.wait.breakdown.items():
            lines.append(f"  {k}: {money(v):>13}")

    # Year-1 cash, undiscounted — what leaves the account, as opposed to the
    # PV totals above. Built by the shared builder (serialization), so this
    # report and the read-back block cannot say different things about the
    # same cash.
    cash = year1_cash_lines(det, econ)
    if cash:
        header, *per_option = cash
        lines.append(header)
        lines.extend(f"  {line}" for line in per_option)

    # Verdict: the SAME computation the story headline
    # and --json use — runner-up margin, decisiveness rule stated in words.
    single_path = spec is not None and single_path_run(spec)
    verdict = compute_verdict(
        det, mc, years=sim.years, discount_rate=sim.discount_rate,
        single_path=single_path,
    )
    sentence = verdict_line(verdict)
    if sentence is not None:
        lines.append(f"\n{sentence}")
        if verdict.monthly_equivalent is not None:
            lines.append(f"  ≈ {money(verdict.monthly_equivalent)}/month equivalent")
        lines.append(f"  {decisiveness_line(verdict)}")

    # Affordability — the header and per-option lines come from the shared
    # builder (serialization.affordability_lines), so the read-back block and
    # this report cannot say different things about the same ratios.
    if det.income_report is not None:
        header, *per_option = affordability_lines(det.income_report)
        lines.append(f"\n{header}")
        lines.extend(f"  {line}" for line in per_option)

    # MC summary — a single-path run (every uncertainty input off) is stamped
    # 'not a forecast' and its degenerate 100% probabilities are not printed
    # (audit U3 — the story surface already did this).
    if mc is not None:
        if single_path:
            lines.append("\nMonte Carlo: single-path run: all uncertainty inputs off — not a forecast")
            return "\n".join(lines)
        lines.append("\nMonte Carlo:")
        for name, opt in [("Condo", mc.condo), ("House", mc.house), ("Rent", mc.rent),
                          ("Wait", mc.wait)]:
            if opt is not None:
                s = opt.summary
                lines.append(
                    f"  {name}: mean {money(s.mean)}  p5 {money(s.p5)}"
                    f"  p50 {money(s.p50)}  p95 {money(s.p95)}"
                )
        probs = [
            (name, prob)
            for name, prob in [
                ("P(condo cheapest)", mc.prob_condo_cheapest),
                ("P(house cheapest)", mc.prob_house_cheapest),
                ("P(rent cheapest)",  mc.prob_rent_cheapest),
                ("P(wait cheapest)",  mc.prob_wait_cheapest),
            ]
            if prob is not None
        ]
        for label, prob in probs:
            lines.append(f"  {label}: {prob:.1%}")
        if mc.affordability_mc is not None:
            a = mc.affordability_mc
            lines.append(f"  Affordability MC (threshold {threshold_percent(a.threshold)}):")
            for name, prob in [
                ("condo", a.prob_condo_exceeds),
                ("house", a.prob_house_exceeds),
                ("rent",  a.prob_rent_exceeds),
                ("wait",  a.prob_wait_exceeds),
            ]:
                if prob is not None:
                    lines.append(f"    P({name} exceeds threshold): {prob:.1%}")

    return "\n".join(lines)


def plot_diff_distribution(
    diff_pvs: npt.NDArray[np.float64],
    title: str = "Diff Distribution (House − Condo PV)",
    bins: int = 50,
    figsize: tuple = (10, 6),
) -> Figure:
    """
    Plot a histogram of a cost-difference distribution.

    Args:
        diff_pvs: Pre-computed array of PV differences (e.g. house_pv - condo_pv)
        title: Plot title
        bins: Number of histogram bins
        figsize: Figure size (width, height) in inches

    Returns:
        matplotlib Figure object
    """
    fig, ax = plt.subplots(figsize=figsize)

    # Summary stats
    mean_val = float(np.mean(diff_pvs))
    p5_val   = float(np.percentile(diff_pvs, 5))
    p95_val  = float(np.percentile(diff_pvs, 95))
    prob_positive = float(np.mean(diff_pvs > 0))

    # Plot histogram
    ax.hist(diff_pvs, bins=bins, edgecolor='black', alpha=0.7, color='steelblue')

    # Add vertical line at zero (break-even)
    ax.axvline(x=0, color='red', linestyle='--', linewidth=2, label='Break-even (costs equal)')

    # Add vertical line at mean
    ax.axvline(x=mean_val, color='green', linestyle='-', linewidth=2,
               label=f'Mean: {money(mean_val)}')

    # Add vertical lines for percentiles
    ax.axvline(x=p5_val, color='orange', linestyle=':', linewidth=1.5,
               label=f'5th %: {money(p5_val)}')
    ax.axvline(x=p95_val, color='orange', linestyle=':', linewidth=1.5,
               label=f'95th %: {money(p95_val)}')

    ax.set_xlabel('Cost Difference [$]')
    ax.set_ylabel('Frequency')
    ax.set_title(title)
    ax.legend(loc='upper right')

    # Format x-axis with dollar amounts
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f'{money(x)}'))

    # Add annotation for probability
    prob_text = f'P(positive) = {prob_positive:.1%}'
    ax.annotate(prob_text, xy=(0.02, 0.98), xycoords='axes fraction',
                fontsize=11, verticalalignment='top',
                bbox=dict(boxstyle='round', facecolor='wheat', alpha=1.0))

    # Add explanatory note
    note_text = 'Positive = first option more expensive\nNegative = second option more expensive'
    ax.annotate(note_text, xy=(0.02, 0.88), xycoords='axes fraction',
                fontsize=9, verticalalignment='top', color='gray')

    plt.tight_layout()
    return fig


def plot_pv_distributions(
    option_arrays: Dict[str, npt.NDArray[np.float64]],
    title: str = "PV Distributions by Option",
    bins: int = 50,
    figsize: tuple = (10, 6),
) -> Figure:
    """
    Plot overlapping histograms of PV distributions for multiple housing options.

    Args:
        option_arrays: Dict mapping option name (e.g. "Condo", "House", "Rent") to
                       its array of simulated PV values.
        title: Plot title
        bins: Number of histogram bins
        figsize: Figure size (width, height) in inches

    Returns:
        matplotlib Figure object
    """
    colors = ['royalblue', 'forestgreen', 'darkorange', 'purple', 'crimson']
    fig, ax = plt.subplots(figsize=figsize)

    for (name, arr), color in zip(option_arrays.items(), colors):
        mean_val = float(np.mean(arr))
        ax.hist(arr, bins=bins, edgecolor='black', alpha=0.5, color=color,
                label=f'{name} (mean {money(mean_val / 1000)}k)')
        ax.axvline(x=mean_val, color=color, linestyle='-', linewidth=2)

    ax.set_xlabel('Ownership Cost PV [$]')
    ax.set_ylabel('Frequency')
    ax.set_title(title + '\n(Higher PV = More Expensive)')
    ax.legend()
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f'{money(x / 1000)}k'))

    plt.tight_layout()
    return fig


def plot_sensitivity(
    param_values: list[float],
    probabilities: list[float],
    param_name: str = "Parameter",
    title: str = "Sensitivity Analysis",
    figsize: tuple[float, float] = (8, 5),
) -> matplotlib.figure.Figure:
    """
    Plot sensitivity of P(House costs more) to a parameter.

    Args:
        param_values: List of parameter values tested
        probabilities: List of corresponding probabilities
        param_name: Name of the parameter (for x-axis label)
        title: Plot title
        figsize: Figure size

    Returns:
        matplotlib Figure object
    """
    fig, ax = plt.subplots(figsize=figsize)

    ax.plot(param_values, probabilities, marker='o', linewidth=2, markersize=8, color='navy')

    ax.set_xlabel(param_name)
    ax.set_ylabel('P(House ownership costs more)')
    ax.set_title(title)

    # Format y-axis as percentage
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda y, _: f'{y:.0%}'))

    ax.grid(True, alpha=0.3)
    plt.tight_layout()
    return fig
