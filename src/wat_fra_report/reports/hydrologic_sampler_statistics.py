"""Self-contained Hydrologic Sampler Statistics HTML reporting."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
import math
from pathlib import Path
from statistics import fmean, NormalDist, stdev
from typing import Iterable, Mapping, Sequence

from scipy.stats import pearson3

from wat_fra_report.models import (
    HydrologicEvent,
    HydrologicSamplerConfig,
    LifecycleResult,
    RealizedDistribution,
    ResultInventory,
    RunQualitySummary,
    SimulationConfig,
    SourceReference,
)
from wat_fra_report.reports.base import (
    PreparedReport,
    ReportPreflightError,
    ReportSelection,
    ReportSource,
)
from wat_fra_report.reports.header import REPORT_HEADER_STYLE, render_report_header
from wat_fra_report.results.hsr import discover_results
from wat_fra_report.results.run_root import resolve_run_root
from wat_fra_report.source import SourceSnapshot
from wat_fra_report.sampler import parse_sampler_document
from wat_fra_report.simulation import parse_simulation_document, resolve_study_path
from wat_fra_report.validation import validate_run


REPORT_ID = "hydrologic-sampler-statistics"
REPORT_DISPLAY_NAME = "Hydrologic Sampler Statistics Report"
REPORT_SCHEMA_VERSION = 1
REPORT_RENDERER_REVISION = 7


def _percentile(values: Sequence[float], probability: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("Cannot compute a percentile of an empty sequence")
    rank = (len(ordered) - 1) * probability
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = rank - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _summary(events: Sequence[HydrologicEvent]) -> dict[str, float | int]:
    values = [event.exceedance_probability for event in events]
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "mean": fmean(values),
        "median": _percentile(values, 0.5),
        "minimum": min(values),
        "p05": _percentile(values, 0.05),
        "p25": _percentile(values, 0.25),
        "p75": _percentile(values, 0.75),
        "p95": _percentile(values, 0.95),
        "maximum": max(values),
    }


def _probability_thresholds(sampler: HydrologicSamplerConfig) -> tuple[float, ...]:
    return tuple(
        sorted(
            {
                probability
                for season in sampler.seasons
                for location in season.locations
                for distribution in location.distributions
                for probability in distribution.particular_probabilities
                if 0.0 < probability <= 1.0
            }
        )
    )


def _probability_bins(
    events: Sequence[HydrologicEvent], thresholds: Sequence[float]
) -> list[tuple[str, int, float]]:
    values = [event.exceedance_probability for event in events]
    rows: list[tuple[str, int, float]] = []
    lower = 0.0
    for threshold in thresholds:
        count = sum(
            value <= threshold if lower == 0.0 else lower < value <= threshold
            for value in values
        )
        return_period = 1.0 / threshold
        label = (
            f"P <= {threshold:g} (1/{return_period:g} or rarer)"
            if lower == 0.0
            else f"{lower:g} < P <= {threshold:g}"
        )
        rows.append((label, count, count / len(values) if values else 0.0))
        lower = threshold
    if thresholds:
        count = sum(value > thresholds[-1] for value in values)
        rows.append(
            (
                f"P > {thresholds[-1]:g}",
                count,
                count / len(values) if values else 0.0,
            )
        )
    return rows


def _histogram(values: Sequence[float], bins: int = 5) -> list[tuple[str, int, float]]:
    if not values:
        return []
    minimum = min(values)
    maximum = max(values)
    if minimum == maximum:
        return [(f"{minimum:.4g}", len(values), 1.0)]
    width = (maximum - minimum) / bins
    rows: list[tuple[str, int, float]] = []
    for index in range(bins):
        lower = minimum + index * width
        upper = maximum if index == bins - 1 else minimum + (index + 1) * width
        count = sum(
            lower <= value <= upper if index == bins - 1 else lower <= value < upper
            for value in values
        )
        close = "]" if index == bins - 1 else ")"
        rows.append(
            (f"[{lower:.4g}, {upper:.4g}{close}", count, count / len(values))
        )
    return rows


def _format_number(value: float | int | None, digits: int = 6) -> str:
    if value is None:
        return "-"
    if isinstance(value, int):
        return f"{value:,}"
    return f"{value:.{digits}g}"


def _summary_cells(summary: dict[str, float | int]) -> str:
    names = ("count", "mean", "median", "minimum", "p05", "p25", "p75", "p95", "maximum")
    return "".join(f"<td>{_format_number(summary.get(name))}</td>" for name in names)


def _probability_with_return_period(value: float | int | None) -> str:
    if value is None:
        return "-"
    probability = float(value)
    if probability <= 0.0:
        return f"{_format_number(probability)} (no finite return period)"
    return_period = 1.0 / probability
    period_text = (
        f"{return_period:,.0f}" if return_period >= 100.0 else f"{return_period:.4g}"
    )
    return f"{_format_number(probability)} (1/{period_text}-year)"


def _lifecycle_summary_cells(summary: dict[str, float | int]) -> str:
    return (
        f"<td>{_format_number(summary.get('count'))}</td>"
        f"<td>{_format_number(summary.get('mean'))}</td>"
        f"<td>{_probability_with_return_period(summary.get('minimum'))}</td>"
        f"<td>{_probability_with_return_period(summary.get('maximum'))}</td>"
    )


def _parameter(distribution: RealizedDistribution | None, name: str) -> str:
    if distribution is None:
        return "-"
    return _format_number(distribution.parameters.get(name), 4)


def _canonical_distribution_name(value: str) -> str:
    name = "".join(character for character in value.lower() if character.isalnum())
    return name.replace("typeiii", "3").replace("iii", "3")


def _canonical_location(value: str) -> str:
    return "".join(character for character in value.lower() if character.isalnum())


def _has_configured_parameters(
    realized: RealizedDistribution,
    sampler: HydrologicSamplerConfig,
) -> bool:
    realized_family = _canonical_distribution_name(realized.family)
    realized_location = _canonical_location(realized.location)
    for season in sampler.seasons:
        for location in season.locations:
            configured_location = _canonical_location(location.name)
            location_matches = (
                realized_location == configured_location
                or realized_location.endswith(configured_location)
                or configured_location.endswith(realized_location)
            )
            if not location_matches:
                continue
            for distribution in location.distributions:
                if distribution.duration.name.lower() != realized.duration.lower():
                    continue
                if _canonical_distribution_name(distribution.family) != realized_family:
                    continue
                if any(value is not None for value in distribution.parameters.values()):
                    return True
    return False


def _unique_realized_distributions(
    lifecycles: Iterable[LifecycleResult],
    sampler: HydrologicSamplerConfig,
) -> dict[int, tuple[RealizedDistribution, ...]]:
    grouped: dict[int, dict[tuple[object, ...], RealizedDistribution]] = defaultdict(dict)
    for lifecycle in lifecycles:
        for distribution in lifecycle.distributions:
            if not _has_configured_parameters(distribution, sampler):
                continue
            key = (
                distribution.location,
                distribution.family,
                distribution.duration,
                tuple(sorted(distribution.parameters.items())),
            )
            grouped[lifecycle.realization][key] = distribution
    return {
        realization: tuple(distributions.values())
        for realization, distributions in grouped.items()
    }


@dataclass(frozen=True)
class _ParameterSeries:
    identifier: str
    season: str
    location: str
    family: str
    duration: str
    parameter: str
    configured_parameter: str
    reference: float
    probabilities: tuple[float, ...]
    values: tuple[tuple[int, float, SourceReference], ...]


_PARAMETER_NAMES = {
    "MeanLog": ("Mean", "LP3Mean"),
    "StDvLog": ("Standard deviation", "LP3Stdv"),
    "Skew": ("Skew", "LP3Skew"),
}


def _location_matches(realized: str, configured: str) -> bool:
    realized_name = _canonical_location(realized)
    configured_name = _canonical_location(configured)
    return (
        realized_name == configured_name
        or realized_name.endswith(configured_name)
        or configured_name.endswith(realized_name)
    )


def _parameter_series(
    lifecycles: Iterable[LifecycleResult],
    sampler: HydrologicSamplerConfig,
) -> tuple[tuple[_ParameterSeries, ...], int, int, int]:
    configured = [
        (season.name, location.name, distribution)
        for season in sampler.seasons
        for location in season.locations
        for distribution in location.distributions
    ]
    null_parameters = sum(
        distribution.parameters.get(configured_name) is None
        for _, _, distribution in configured
        for _, configured_name in _PARAMETER_NAMES.values()
    )
    matched: dict[
        tuple[int, int],
        dict[int, list[tuple[float, SourceReference]]],
    ] = defaultdict(lambda: defaultdict(list))
    ambiguous: set[tuple[int, str, str, str]] = set()

    for lifecycle in lifecycles:
        for realized in lifecycle.distributions:
            candidates = [
                index
                for index, (_, location, distribution) in enumerate(configured)
                if _location_matches(realized.location, location)
                and distribution.duration.name.lower() == realized.duration.lower()
                and _canonical_distribution_name(distribution.family)
                == _canonical_distribution_name(realized.family)
            ]
            if len(candidates) != 1:
                if len(candidates) > 1:
                    ambiguous.add(
                        (
                            lifecycle.realization,
                            realized.location,
                            realized.family,
                            realized.duration,
                        )
                    )
                continue
            configured_index = candidates[0]
            for parameter_index, realized_name in enumerate(_PARAMETER_NAMES):
                value = realized.parameters.get(realized_name)
                if value is not None:
                    matched[(configured_index, parameter_index)][lifecycle.realization].append(
                        (value, realized.source)
                    )

    series: list[_ParameterSeries] = []
    conflicts = 0
    for configured_index, (season, location, distribution) in enumerate(configured):
        for parameter_index, (realized_name, (label, configured_name)) in enumerate(
            _PARAMETER_NAMES.items()
        ):
            reference = distribution.parameters.get(configured_name)
            if reference is None:
                continue
            values: list[tuple[int, float, SourceReference]] = []
            for realization, observed in sorted(
                matched[(configured_index, parameter_index)].items()
            ):
                unique_values = {value for value, _ in observed}
                if len(unique_values) != 1:
                    conflicts += 1
                    continue
                values.append((realization, observed[0][0], observed[0][1]))
            series.append(
                _ParameterSeries(
                    identifier=f"series-{configured_index}-{parameter_index}",
                    season=season,
                    location=location,
                    family=distribution.family,
                    duration=distribution.duration.name,
                    parameter=label,
                    configured_parameter=configured_name,
                    reference=reference,
                    probabilities=distribution.particular_probabilities,
                    values=tuple(values),
                )
            )
    return tuple(series), null_parameters, len(ambiguous), conflicts


def _running_values(series: _ParameterSeries) -> list[tuple[int, float, float]]:
    total = 0.0
    rows: list[tuple[int, float, float]] = []
    for count, (realization, value, _) in enumerate(series.values, start=1):
        total += value
        rows.append((realization, total / count, total / count - series.reference))
    return rows


@dataclass(frozen=True)
class _FrequencySeries:
    identifier: str
    season: str
    location: str
    family: str
    duration: str
    probabilities: tuple[float, ...]
    configured: tuple[float, float, float]
    realizations: tuple[tuple[int, float, float, float], ...]


def _frequency_series(
    parameters: Sequence[_ParameterSeries],
) -> tuple[tuple[_FrequencySeries, ...], int]:
    grouped: dict[tuple[str, str, str, str], dict[str, _ParameterSeries]] = defaultdict(dict)
    for series in parameters:
        grouped[(series.season, series.location, series.family, series.duration)][
            series.configured_parameter
        ] = series

    frequency: list[_FrequencySeries] = []
    omitted = 0
    required = ("LP3Mean", "LP3Stdv", "LP3Skew")
    for index, ((season, location, family, duration), values) in enumerate(grouped.items()):
        if _canonical_distribution_name(family) != "logpearson3" or not all(
            name in values for name in required
        ):
            omitted += 1
            continue
        mean, deviation, skew = (values[name] for name in required)
        if deviation.reference <= 0.0:
            omitted += 1
            continue
        realized = {
            name: {realization: value for realization, value, _ in values[name].values}
            for name in required
        }
        realization_ids = sorted(set.intersection(*(set(items) for items in realized.values())))
        frequency.append(
            _FrequencySeries(
                identifier=f"frequency-{index}",
                season=season,
                location=location,
                family=family,
                duration=duration,
                probabilities=mean.probabilities,
                configured=(mean.reference, deviation.reference, skew.reference),
                realizations=tuple(
                    (
                        realization,
                        realized["LP3Mean"][realization],
                        realized["LP3Stdv"][realization],
                        realized["LP3Skew"][realization],
                    )
                    for realization in realization_ids
                    if realized["LP3Stdv"][realization] > 0.0
                ),
            )
        )
    return tuple(frequency), omitted


_CHART_LEFT = 82
_CHART_RIGHT = 24
_CHART_TOP = 20
_CHART_BOTTOM = 54


def _chart_x(value: float, minimum: float, maximum: float, width: int) -> float:
    plot_width = width - _CHART_LEFT - _CHART_RIGHT
    return _CHART_LEFT + plot_width * (value - minimum) / max(maximum - minimum, 1.0)


def _chart_y(value: float, minimum: float, maximum: float, height: int) -> float:
    plot_height = height - _CHART_TOP - _CHART_BOTTOM
    return _CHART_TOP + plot_height * (maximum - value) / max(maximum - minimum, 1e-12)


def _svg_points(
    values: Sequence[tuple[float, float]],
    minimum_x: float,
    maximum_x: float,
    minimum_y: float,
    maximum_y: float,
    width: int,
    height: int,
) -> str:
    return " ".join(
        f"{_chart_x(x_value, minimum_x, maximum_x, width):.2f},"
        f"{_chart_y(y_value, minimum_y, maximum_y, height):.2f}"
        for x_value, y_value in values
    )


def _nice_ticks(minimum: float, maximum: float, target_count: int = 5) -> tuple[float, ...]:
    span = maximum - minimum
    if span <= 0.0:
        return (minimum,)
    rough_step = span / max(target_count - 1, 1)
    magnitude = 10.0 ** math.floor(math.log10(rough_step))
    fraction = rough_step / magnitude
    nice_fraction = 1.0 if fraction <= 1.0 else 2.0 if fraction <= 2.0 else 5.0 if fraction <= 5.0 else 10.0
    step = nice_fraction * magnitude
    first = math.ceil(minimum / step) * step
    ticks: list[float] = []
    value = first
    while value <= maximum + step * 1e-9:
        ticks.append(0.0 if abs(value) < step * 1e-9 else value)
        value += step
    return tuple(ticks)


def _realization_ticks(minimum: float, maximum: float, target_count: int = 6) -> tuple[int, ...]:
    start, end = int(minimum), int(maximum)
    if start == end:
        return (start,)
    rough_step = max(1, math.ceil((end - start) / max(target_count - 1, 1)))
    magnitude = 10 ** math.floor(math.log10(rough_step))
    fraction = rough_step / magnitude
    nice_fraction = 1 if fraction <= 1 else 2 if fraction <= 2 else 5 if fraction <= 5 else 10
    step = nice_fraction * magnitude
    first = math.ceil(start / step) * step
    return tuple(sorted({start, end, *range(first, end + 1, step)}))


def _svg_axes(
    minimum_x: float,
    maximum_x: float,
    minimum_y: float,
    maximum_y: float,
    width: int,
    height: int,
    y_label: str,
) -> str:
    plot_bottom = height - _CHART_BOTTOM
    plot_right = width - _CHART_RIGHT
    x_grid = []
    for value in _realization_ticks(minimum_x, maximum_x):
        position = _chart_x(float(value), minimum_x, maximum_x, width)
        x_grid.append(
            f"<line class='grid-line' x1='{position:.2f}' y1='{_CHART_TOP}' "
            f"x2='{position:.2f}' y2='{plot_bottom}'/>"
            f"<line class='tick-mark' x1='{position:.2f}' y1='{plot_bottom}' "
            f"x2='{position:.2f}' y2='{plot_bottom + 5}'/>"
            f"<text class='tick-label' x='{position:.2f}' y='{plot_bottom + 19}' "
            f"text-anchor='middle'>{value}</text>"
        )
    y_grid = []
    for value in _nice_ticks(minimum_y, maximum_y):
        position = _chart_y(value, minimum_y, maximum_y, height)
        y_grid.append(
            f"<line class='grid-line' x1='{_CHART_LEFT}' y1='{position:.2f}' "
            f"x2='{plot_right}' y2='{position:.2f}'/>"
            f"<line class='tick-mark' x1='{_CHART_LEFT - 5}' y1='{position:.2f}' "
            f"x2='{_CHART_LEFT}' y2='{position:.2f}'/>"
            f"<text class='tick-label' x='{_CHART_LEFT - 9}' y='{position + 4:.2f}' "
            f"text-anchor='end'>{_format_number(value, 4)}</text>"
        )
    return (
        f"<g class='chart-grid'>{''.join(x_grid)}{''.join(y_grid)}</g>"
        f"<line class='axis' x1='{_CHART_LEFT}' y1='{_CHART_TOP}' "
        f"x2='{_CHART_LEFT}' y2='{plot_bottom}'/>"
        f"<line class='axis' x1='{_CHART_LEFT}' y1='{plot_bottom}' "
        f"x2='{plot_right}' y2='{plot_bottom}'/>"
        f"<text class='axis-label' x='{(_CHART_LEFT + plot_right) / 2:.2f}' "
        f"y='{height - 8}' text-anchor='middle'>Realization</text>"
        f"<text class='axis-label' transform='rotate(-90)' "
        f"x='{-(_CHART_TOP + plot_bottom) / 2:.2f}' y='18' text-anchor='middle'>"
        f"{escape(y_label)}</text>"
    )


def _convergence_svg(series: _ParameterSeries) -> str:
    width, height = 820, 300
    if not series.values:
        return "<div class='empty-chart'>No matched realization values</div>"
    running = _running_values(series)
    x_values = [float(realization) for realization, _, _ in series.values]
    all_y = [value for _, value, _ in series.values]
    all_y.extend(mean for _, mean, _ in running)
    all_y.append(series.reference)
    minimum_y, maximum_y = min(all_y), max(all_y)
    padding = (maximum_y - minimum_y) * 0.12 or max(abs(maximum_y) * 0.05, 0.1)
    minimum_y -= padding
    maximum_y += padding
    minimum_x, maximum_x = min(x_values), max(x_values)
    axes = _svg_axes(
        minimum_x,
        maximum_x,
        minimum_y,
        maximum_y,
        width,
        height,
        series.parameter,
    )
    running_points = _svg_points(
        [(float(realization), mean) for realization, mean, _ in running],
        minimum_x,
        maximum_x,
        minimum_y,
        maximum_y,
        width,
        height,
    )
    reference_points = _svg_points(
        [(minimum_x, series.reference), (maximum_x, series.reference)],
        minimum_x,
        maximum_x,
        minimum_y,
        maximum_y,
        width,
        height,
    )
    circles = "".join(
        f"<circle cx='{point.split(',')[0]}' cy='{point.split(',')[1]}' r='3'>"
        f"<title>Realization {realization}: {_format_number(value)}</title></circle>"
        for (realization, value, _), point in zip(
            series.values,
            _svg_points(
                [(float(realization), value) for realization, value, _ in series.values],
                minimum_x,
                maximum_x,
                minimum_y,
                maximum_y,
                width,
                height,
            ).split(),
            strict=True,
        )
    )
    reference_y = _chart_y(series.reference, minimum_y, maximum_y, height)
    return (
        f"<svg class='convergence-chart' viewBox='0 0 {width} {height}' role='img' "
        f"aria-label='{escape(series.parameter)} convergence chart'>"
        f"{axes}<polyline class='reference-line' points='{reference_points}'/>"
        f"<text class='reference-label' x='{width - _CHART_RIGHT - 4}' "
        f"y='{reference_y - 6:.2f}' text-anchor='end'>"
        f"Configured: {_format_number(series.reference)}</text>"
        f"<g class='realized-points'>{circles}</g>"
        f"<polyline class='running-line' points='{running_points}'/>"
        "</svg>"
    )


def _error_svg(series: _ParameterSeries) -> str:
    width, height = 820, 220
    running = _running_values(series)
    if not running:
        return "<div class='empty-chart'>No cumulative error available</div>"
    x_values = [float(realization) for realization, _, _ in running]
    errors = [error for _, _, error in running]
    maximum_error = max((abs(value) for value in errors), default=0.0) or 0.1
    minimum_y, maximum_y = -maximum_error * 1.1, maximum_error * 1.1
    minimum_x, maximum_x = min(x_values), max(x_values)
    points = _svg_points(
        [(float(realization), error) for realization, _, error in running],
        minimum_x,
        maximum_x,
        minimum_y,
        maximum_y,
        width,
        height,
    )
    zero = _svg_points(
        [(minimum_x, 0.0), (maximum_x, 0.0)],
        minimum_x,
        maximum_x,
        minimum_y,
        maximum_y,
        width,
        height,
    )
    axes = _svg_axes(
        minimum_x,
        maximum_x,
        minimum_y,
        maximum_y,
        width,
        height,
        "Mean difference",
    )
    return (
        f"<svg class='error-chart' viewBox='0 0 {width} {height}' role='img' "
        f"aria-label='{escape(series.parameter)} cumulative difference chart'>"
        f"{axes}<polyline class='zero-line' points='{zero}'/>"
        f"<polyline class='error-line' points='{points}'/></svg>"
    )


def _frequency_probabilities(probabilities: Sequence[float]) -> tuple[float, ...]:
    valid = sorted({value for value in probabilities if 0.0 < value < 1.0}, reverse=True)
    if len(valid) < 2:
        valid = [0.99, 0.9, 0.5, 0.1, 0.01, 0.001]
    normal = NormalDist()
    minimum_z = normal.inv_cdf(1.0 - valid[0])
    maximum_z = normal.inv_cdf(1.0 - valid[-1])
    sampled = {
        1.0 - normal.cdf(minimum_z + index * (maximum_z - minimum_z) / 80.0)
        for index in range(81)
    }
    return tuple(sorted({*valid, *sampled}, reverse=True))


def _lp3_curve(
    probabilities: Sequence[float],
    mean: float,
    deviation: float,
    skew: float,
) -> tuple[tuple[float, float], ...]:
    normal = NormalDist()
    points: list[tuple[float, float]] = []
    for probability in probabilities:
        log_magnitude = float(
            pearson3.ppf(1.0 - probability, skew, loc=mean, scale=deviation)
        )
        if not math.isfinite(log_magnitude):
            continue
        try:
            magnitude = 10.0**log_magnitude
        except OverflowError:
            continue
        if math.isfinite(magnitude) and magnitude > 0.0:
            points.append((normal.inv_cdf(1.0 - probability), magnitude))
    return tuple(points)


def _probability_label(probability: float) -> str:
    percent = probability * 100.0
    return f"{percent:.0f}" if percent >= 1.0 else f"{percent:.3g}"


def _log_flow_ticks(minimum: float, maximum: float) -> tuple[float, ...]:
    ticks = tuple(
        math.log10(factor * 10.0**exponent)
        for exponent in range(math.floor(minimum), math.ceil(maximum) + 1)
        for factor in (1.0, 2.0, 5.0)
        if minimum <= math.log10(factor * 10.0**exponent) <= maximum
    )
    decade_ticks = tuple(
        value for value in ticks if math.isclose(value, round(value), abs_tol=1e-9)
    )
    return decade_ticks if len(ticks) > 8 and len(decade_ticks) >= 2 else ticks


def _flow_tick_label(log_value: float) -> str:
    value = 10.0**log_value
    if value >= 1.0:
        return f"{value:,.0f}"
    return f"{value:.3g}"


def _frequency_axes(
    tick_probabilities: Sequence[float],
    minimum_x: float,
    maximum_x: float,
    minimum_y: float,
    maximum_y: float,
    width: int,
    height: int,
) -> str:
    plot_bottom = height - _CHART_BOTTOM
    plot_right = width - _CHART_RIGHT
    normal = NormalDist()
    x_grid = []
    for probability in tick_probabilities:
        value = normal.inv_cdf(1.0 - probability)
        position = _chart_x(value, minimum_x, maximum_x, width)
        x_grid.append(
            f"<line class='grid-line' x1='{position:.2f}' y1='{_CHART_TOP}' "
            f"x2='{position:.2f}' y2='{plot_bottom}'/>"
            f"<line class='tick-mark' x1='{position:.2f}' y1='{plot_bottom}' "
            f"x2='{position:.2f}' y2='{plot_bottom + 5}'/>"
            f"<text class='tick-label' x='{position:.2f}' y='{plot_bottom + 19}' "
            f"text-anchor='middle'>{_probability_label(probability)}</text>"
        )
    y_grid = []
    for value in _log_flow_ticks(minimum_y, maximum_y):
        position = _chart_y(value, minimum_y, maximum_y, height)
        y_grid.append(
            f"<line class='grid-line' x1='{_CHART_LEFT}' y1='{position:.2f}' "
            f"x2='{plot_right}' y2='{position:.2f}'/>"
            f"<line class='tick-mark' x1='{_CHART_LEFT - 5}' y1='{position:.2f}' "
            f"x2='{_CHART_LEFT}' y2='{position:.2f}'/>"
            f"<text class='tick-label' x='{_CHART_LEFT - 9}' y='{position + 4:.2f}' "
            f"text-anchor='end'>{_flow_tick_label(value)}</text>"
        )
    return (
        f"<g class='chart-grid'>{''.join(x_grid)}{''.join(y_grid)}</g>"
        f"<line class='axis' x1='{_CHART_LEFT}' y1='{_CHART_TOP}' "
        f"x2='{_CHART_LEFT}' y2='{plot_bottom}'/>"
        f"<line class='axis' x1='{_CHART_LEFT}' y1='{plot_bottom}' "
        f"x2='{plot_right}' y2='{plot_bottom}'/>"
        f"<text class='axis-label' x='{(_CHART_LEFT + plot_right) / 2:.2f}' "
        f"y='{height - 8}' text-anchor='middle'>Annual exceedance probability (%)</text>"
        f"<text class='axis-label' transform='rotate(-90)' "
        f"x='{-(_CHART_TOP + plot_bottom) / 2:.2f}' y='18' "
        f"text-anchor='middle'>Flow</text>"
    )


def _frequency_svg(series: _FrequencySeries) -> str:
    width, height = 900, 420
    probabilities = _frequency_probabilities(series.probabilities)
    configured = _lp3_curve(probabilities, *series.configured)
    realization_curves = [
        (realization, _lp3_curve(probabilities, mean, deviation, skew))
        for realization, mean, deviation, skew in series.realizations
    ]
    all_points = [*configured, *(point for _, curve in realization_curves for point in curve)]
    if not configured or not all_points:
        return "<div class='empty-chart'>No finite Log-Pearson Type III curve values</div>"
    configured_plot = tuple((x, math.log10(flow)) for x, flow in configured)
    realization_plots = [
        (realization, tuple((x, math.log10(flow)) for x, flow in curve))
        for realization, curve in realization_curves
    ]
    all_plot_points = [
        *configured_plot,
        *(point for _, curve in realization_plots for point in curve),
    ]
    minimum_x = min(point[0] for point in configured_plot)
    maximum_x = max(point[0] for point in configured_plot)
    minimum_y = min(point[1] for point in all_plot_points)
    maximum_y = max(point[1] for point in all_plot_points)
    padding = (maximum_y - minimum_y) * 0.08 or 0.1
    minimum_y -= padding
    maximum_y += padding
    standard_ticks = (0.99, 0.9, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01, 0.005, 0.002, 0.001)
    ticks = tuple(
        value
        for value in standard_ticks
        if probabilities[-1] <= value <= probabilities[0]
    )
    axes = _frequency_axes(
        ticks,
        minimum_x,
        maximum_x,
        minimum_y,
        maximum_y,
        width,
        height,
    )
    realization_lines = "".join(
        f"<polyline class='frequency-realization-line' data-realization='{realization}' "
        f"points='{_svg_points(curve, minimum_x, maximum_x, minimum_y, maximum_y, width, height)}'>"
        f"<title>Realization {realization}</title></polyline>"
        for realization, curve in realization_plots
        if curve
    )
    configured_points = _svg_points(
        configured_plot,
        minimum_x,
        maximum_x,
        minimum_y,
        maximum_y,
        width,
        height,
    )
    return (
        f"<svg class='frequency-chart' viewBox='0 0 {width} {height}' role='img' "
        f"aria-label='{escape(series.location)} analytical frequency curves'>"
        f"{axes}<g class='frequency-realization-curves'>{realization_lines}</g>"
        f"<polyline class='frequency-configured-line' points='{configured_points}'>"
        "<title>Configured analytical curve</title></polyline></svg>"
    )


def _table_histogram(rows: Sequence[tuple[str, int, float]]) -> str:
    maximum = max((count for _, count, _ in rows), default=0)
    return "".join(
        "<tr>"
        f"<td>{escape(label)}</td><td>{count:,}</td><td>{share:.2%}</td>"
        f"<td><span class='bar' style='width:{(100 * count / maximum if maximum else 0):.2f}%'></span></td>"
        "</tr>"
        for label, count, share in rows
    )


def render_hydrologic_sampler_statistics_report(
    simulation: SimulationConfig,
    sampler: HydrologicSamplerConfig,
    inventory: ResultInventory,
    quality: RunQualitySummary,
    archive_metadata: Mapping[str, str] | None = None,
) -> str:
    """Render a complete HTML report from normalized configuration and results."""
    events = tuple(event for item in inventory.lifecycles for event in item.events)
    overall = _summary(events)
    distributions = _unique_realized_distributions(inventory.lifecycles, sampler)
    convergence_series, null_parameter_count, ambiguous_match_count, conflict_count = (
        _parameter_series(inventory.lifecycles, sampler)
    )
    convergence_options = "".join(
        f"<option value='{escape(series.identifier, quote=True)}'>"
        f"{escape(series.location)} · {escape(series.duration)} · {escape(series.parameter)}"
        "</option>"
        for series in convergence_series
    )
    convergence_panels: list[str] = []
    convergence_summary_rows: list[str] = []
    convergence_detail_rows: list[str] = []
    for index, series in enumerate(convergence_series):
        values = [value for _, value, _ in series.values]
        running = _running_values(series)
        final_mean = running[-1][1] if running else None
        difference = final_mean - series.reference if final_mean is not None else None
        percent_difference = (
            100.0 * difference / abs(series.reference)
            if difference is not None and series.reference != 0.0
            else None
        )
        recent_drift = (
            final_mean - running[max(len(running) // 2 - 1, 0)][1]
            if final_mean is not None and len(running) > 1
            else None
        )
        sample_deviation = stdev(values) if len(values) > 1 else None
        histogram_rows = _table_histogram(_histogram(values, bins=8))
        convergence_panels.append(
            f"<article class='convergence-series' data-series='{escape(series.identifier, quote=True)}'"
            f"{' hidden' if index else ''}>"
            f"<h3>{escape(series.location)} · {escape(series.duration)} · "
            f"{escape(series.parameter)}</h3>"
            f"<p class='note'>Season: {escape(series.season)} · Distribution: "
            f"{escape(series.family)} · Configured reference: "
            f"<strong>{_format_number(series.reference)}</strong></p>"
            "<div class='chart-legend'><span class='legend realized'>Realization value</span>"
            "<span class='legend running'>Running mean</span>"
            "<span class='legend reference'>Configured reference</span></div>"
            f"{_convergence_svg(series)}{_error_svg(series)}"
            "<div class='parameter-distribution'><div>"
            "<h4>Realized parameter distribution</h4>"
            f"<table><thead><tr><th>Value range</th><th>Realizations</th><th>Share</th>"
            f"<th>Distribution</th></tr></thead><tbody>{histogram_rows}</tbody></table></div>"
            "<div class='stat-grid'>"
            f"<div><strong>{len(values):,}</strong><span>Realizations</span></div>"
            f"<div><strong>{_format_number(final_mean)}</strong><span>Final mean</span></div>"
            f"<div><strong>{_format_number(sample_deviation)}</strong><span>Sample SD</span></div>"
            f"<div><strong>{_format_number(difference)}</strong><span>Final difference</span></div>"
            "</div></div></article>"
        )
        convergence_summary_rows.append(
            "<tr>"
            f"<td>{escape(series.location)}</td><td>{escape(series.family)}</td>"
            f"<td>{escape(series.duration)}</td><td>{escape(series.parameter)}</td>"
            f"<td>{_format_number(series.reference)}</td><td>{len(values):,}</td>"
            f"<td>{_format_number(final_mean)}</td><td>{_format_number(difference)}</td>"
            f"<td>{_format_number(percent_difference)}</td>"
            f"<td>{_format_number(recent_drift)}</td></tr>"
        )
        for realization, value, source in series.values:
            convergence_detail_rows.append(
                "<tr class='filter-row' "
                f"data-series='{escape(series.identifier, quote=True)}'>"
                f"<td>{realization}</td><td>{escape(series.location)}</td>"
                f"<td>{escape(series.family)}</td><td>{escape(series.duration)}</td>"
                f"<td>{escape(series.parameter)}</td><td>{_format_number(value)}</td>"
                f"<td>{_format_number(series.reference)}</td>"
                f"<td>{_format_number(value - series.reference)}</td>"
                f"<td>{escape(str(source.path))}</td>"
                f"<td>{source.line if source.line is not None else '-'}</td></tr>"
            )
    convergence_empty = (
        ""
        if convergence_series
        else "<p class='empty-chart'>No configured parameters have matched realization values.</p>"
    )
    frequency_series, omitted_frequency_count = _frequency_series(convergence_series)
    frequency_realizations = sorted(
        {realization for series in frequency_series for realization, *_ in series.realizations}
    )
    frequency_realization_options = (
        "<option value='all' selected>All realizations</option>"
        + "".join(
            f"<option value='{realization}'>Realization {realization}</option>"
            for realization in frequency_realizations
        )
    )
    frequency_panels = "".join(
        f"<article class='frequency-series'>"
        f"<h3>{escape(series.location)} · {escape(series.duration)}</h3>"
        f"<p class='note'>Season: {escape(series.season)} · Distribution: "
        f"{escape(series.family)} · {len(series.realizations):,} realization curves</p>"
        "<div class='chart-legend'>"
        "<span class='legend frequency-configured'>Configured analytical curve</span>"
        "<span class='legend frequency-realization'>Realization analytical curves</span>"
        "</div>"
        f"{_frequency_svg(series)}</article>"
        for series in frequency_series
    )
    frequency_content = (
        (
            "<div class='controls'><label for='frequency-realization'>Realization:</label>"
            f"<select id='frequency-realization'>{frequency_realization_options}</select>"
            "<span id='frequency-count' class='note'></span></div>"
            f"{frequency_panels}"
        )
        if frequency_series
        else "<p class='empty-chart'>No complete Log-Pearson Type III parameter sets are available.</p>"
    )

    lifecycle_rows = "".join(
        "<tr class='lifecycle-row' hidden "
        f"data-realization='{item.realization}' data-lifecycle='{item.lifecycle}'>"
        f"<td>Lifecycle {item.lifecycle}</td><td>{item.realization}</td>"
        f"{_lifecycle_summary_cells(_summary(item.events))}</tr>"
        for item in sorted(inventory.lifecycles, key=lambda value: (value.lifecycle, value.realization))
    )
    lifecycle_realization_options = "".join(
        f"<option value='{number}'>{number}</option>"
        for number in sorted({item.realization for item in inventory.lifecycles})
    )
    lifecycle_options = "".join(
        f"<option value='{number}'>{number}</option>"
        for number in sorted({item.lifecycle for item in inventory.lifecycles})
    )

    events_by_realization: dict[int, list[HydrologicEvent]] = defaultdict(list)
    for item in inventory.lifecycles:
        events_by_realization[item.realization].extend(item.events)

    realized_families = sorted(
        {distribution.family for items in distributions.values() for distribution in items}
    )
    realized_durations = sorted(
        {distribution.duration for items in distributions.values() for distribution in items}
    )
    show_distribution_column = len(realized_families) > 1
    show_duration_column = len(realized_durations) > 1
    common_distribution_text = (
        f" Distribution: <strong>{escape(realized_families[0])}</strong>."
        if len(realized_families) == 1
        else ""
    )
    common_duration_text = (
        f" Duration: <strong>{escape(realized_durations[0])}</strong>."
        if len(realized_durations) == 1
        else ""
    )
    realization_optional_headers = (
        ("<th>Distribution</th>" if show_distribution_column else "")
        + ("<th>Duration</th>" if show_duration_column else "")
    )
    realization_rows_parts: list[str] = []
    for realization in sorted(events_by_realization):
        realized = distributions.get(realization, ())
        distribution = realized[0] if realized else None
        optional_cells = (
            (
                f"<td>{escape(distribution.family if distribution else '-')}</td>"
                if show_distribution_column
                else ""
            )
            + (
                f"<td>{escape(distribution.duration if distribution else '-')}</td>"
                if show_duration_column
                else ""
            )
        )
        realization_rows_parts.append(
            "<tr class='realization-row' hidden "
            f"data-realization='{realization}'>"
            f"<td>Realization {realization}</td>{optional_cells}"
            f"<td>{_parameter(distribution, 'MeanLog')}</td>"
            f"<td>{_parameter(distribution, 'StDvLog')}</td>"
            f"<td>{_parameter(distribution, 'Skew')}</td></tr>"
        )
    realization_rows = "".join(realization_rows_parts)
    realization_numbers = sorted(events_by_realization)
    realization_options = "<option value='all'>All realizations</option>" + "".join(
        f"<option value='{number}'{' selected' if index == 0 else ''}>{number}</option>"
        for index, number in enumerate(realization_numbers)
    )

    thresholds = _probability_thresholds(sampler)
    probability_rows = _table_histogram(_probability_bins(events, thresholds))
    event_rows = "".join(
        "<tr class='filter-row'>"
        f"<td>{item.realization}</td><td>{item.lifecycle}</td><td>{event.water_year}</td>"
        f"<td>{_format_number(event.exceedance_probability)}</td>"
        f"<td>{escape(event.start)}</td><td>{escape(event.end)}</td>"
        f"<td>{escape(event.shape_set)}</td><td>{escape(event.event_type)}</td>"
        f"<td>{escape(event.location)}</td><td>{_format_number(event.magnitude)}</td>"
        + (
            f"<td>Scaling failed: {_format_number(event.scaling_target)}"
            f"{escape(f' ({event.duration})') if event.duration else ''}</td>"
            if event.scaling_target is not None else "<td></td>"
        )
        + "</tr>"
        for item in sorted(inventory.lifecycles, key=lambda value: (value.realization, value.lifecycle))
        for event in item.events
    )
    severity_order = {"error": 0, "warning": 1, "information": 2}
    quality_counts = Counter((finding.severity, finding.code) for finding in quality.findings)
    quality_summary_rows = "".join(
        f"<tr><td><span class='severity {escape(severity)}'>{escape(severity)}</span></td>"
        f"<td>{escape(code)}</td><td>{count:,}</td></tr>"
        for (severity, code), count in sorted(
            quality_counts.items(), key=lambda item: (severity_order.get(item[0][0], 3), item[0][1])
        )
    ) or "<tr><td colspan='3'>No findings</td></tr>"
    quality_severities = "".join(
        f"<option value='{escape(severity)}'>{escape(severity.title())}</option>"
        for severity in sorted(
            {severity for severity, _ in quality_counts}, key=lambda value: severity_order.get(value, 3)
        )
    )
    quality_codes = "".join(
        f"<option value='{escape(code)}'>{escape(code)}</option>"
        for code in sorted({code for _, code in quality_counts})
    )
    quality_rows = "".join(
        f"<tr data-severity='{escape(finding.severity)}' data-code='{escape(finding.code)}'>"
        f"<td><span class='severity {escape(finding.severity)}'>{escape(finding.severity)}</span></td>"
        f"<td>{escape(finding.code)}</td><td>{escape(finding.message)}</td>"
        f"<td>{escape(str(finding.source.path))}</td></tr>"
        for finding in quality.findings
    )
    quality_details = f"""
<details id="quality-details"><summary>Finding details ({len(quality.findings):,})</summary>
<div class="controls"><label for="quality-severity">Severity:</label><select id="quality-severity"><option value="">All severities</option>{quality_severities}</select>
<label for="quality-code">Code:</label><select id="quality-code"><option value="">All codes</option>{quality_codes}</select>
<label for="quality-search">Search:</label><input id="quality-search" type="search" placeholder="Finding or source"></div>
<div class="controls"><button id="quality-prev" type="button">Previous</button><button id="quality-next" type="button">Next</button><span id="quality-count" class="note" role="status"></span></div>
<table id="quality-table"><thead><tr><th>Severity</th><th>Code</th><th>Finding</th><th>Source</th></tr></thead><tbody>{quality_rows}</tbody></table></details>
""" if quality.findings else ""

    generated = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    title = f"{simulation.name} Hydrologic Sampler Statistics Report"
    stratification = sampler.stratification
    if stratification is None:
        stratification_text = "Not configured"
    else:
        parts = ["Enabled" if stratification.apply else "Disabled"]
        if stratification.distribution:
            parts.append(f"Distribution: {stratification.distribution}")
        if stratification.location:
            parts.append(f"Location: {stratification.location}")
        if stratification.first_bound is not None:
            parts.append(
                "Smallest exceedance probability of interest: "
                f"{_probability_with_return_period(stratification.first_bound)}"
            )
        stratification_text = " · ".join(parts)
    header = render_report_header(
        title,
        f"Generated {generated} from normalized HEC-WAT simulation, sampler, and HSR sources.",
        (("Run root", str(inventory.run_root)), ("Stratification", stratification_text)),
        archive_metadata,
    )
    style = """
:root{color-scheme:light;--ink:#172033;--muted:#5d687b;--line:#d8deea;--panel:#fff;--accent:#146c94;--soft:#eef6fa;--error:#a61b1b;--warning:#8a5900;--info:#2563eb}*{box-sizing:border-box}body{margin:0;background:#f4f6fa;color:var(--ink);font:14px/1.45 Segoe UI,Arial,sans-serif}.wrap{max-width:1500px;margin:auto;padding:24px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:16px 0}.card,.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;box-shadow:0 2px 8px #1720330d}.card{padding:16px}.card .value{font-size:25px;font-weight:700}.card .label,.note{color:var(--muted)}.panel{padding:18px;margin:16px 0;overflow:auto}.panel h2{margin-top:0}.controls{display:flex;align-items:center;gap:10px;margin:10px 0}.controls input,.controls select{min-width:180px;padding:8px;border:1px solid #aeb8c7;border-radius:6px;background:#fff}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid var(--line);padding:7px 9px;text-align:right;white-space:nowrap}th{background:var(--soft);position:sticky;top:0}th:first-child,td:first-child{text-align:left}.bar{display:block;min-height:10px;background:var(--accent);border-radius:3px}.distribution-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:18px}.convergence-series h3{font-size:20px;margin-bottom:2px}.convergence-chart,.error-chart,.frequency-chart{display:block;width:100%;max-width:1100px;margin:8px auto;background:#fbfcfe;border:1px solid var(--line);border-radius:8px}.grid-line{stroke:#dfe4ec;stroke-width:1}.axis,.tick-mark{stroke:#657286;stroke-width:1.2}.tick-label{fill:var(--muted);font-size:12px}.axis-label{fill:var(--ink);font-size:13px;font-weight:600}.reference-label{fill:#9d312d;font-size:12px;font-weight:600}.realized-points circle{fill:#8392a8;opacity:.65}.running-line,.error-line{fill:none;stroke:var(--accent);stroke-width:3;stroke-linejoin:round;stroke-linecap:round}.reference-line{fill:none;stroke:#c2413b;stroke-width:2;stroke-dasharray:8 6}.zero-line{fill:none;stroke:#657286;stroke-width:1.5;stroke-dasharray:4 4}.chart-legend{display:flex;gap:18px;flex-wrap:wrap;margin:12px 0}.legend:before{content:'';display:inline-block;width:20px;height:3px;margin-right:6px;vertical-align:middle;background:#8392a8}.legend.running:before{background:var(--accent)}.legend.reference:before,.legend.frequency-configured:before{background:#c2413b}.legend.frequency-realization:before{height:2px;background:var(--accent);opacity:.45}.frequency-realization-line{fill:none;stroke:var(--accent);stroke-width:1.25;opacity:.25}.frequency-configured-line{fill:none;stroke:#c2413b;stroke-width:3;stroke-linejoin:round;stroke-linecap:round}.parameter-distribution{display:grid;grid-template-columns:minmax(420px,2fr) minmax(240px,1fr);gap:18px;align-items:start}.stat-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.stat-grid div{padding:14px;background:var(--soft);border-radius:7px}.stat-grid strong,.stat-grid span{display:block}.stat-grid strong{font-size:20px}.empty-chart{padding:24px;text-align:center;color:var(--muted);background:var(--soft);border-radius:7px}.diagnostic-cards{display:flex;gap:12px;flex-wrap:wrap;margin:12px 0}.diagnostic-cards span{padding:7px 10px;background:var(--soft);border-radius:6px}.severity{font-weight:700;text-transform:uppercase}.severity.error{color:var(--error)}.severity.warning{color:var(--warning)}.severity.information{color:var(--info)}details summary{cursor:pointer;font-weight:700}.status-valid{color:#157347}.status-invalid{color:var(--error)}code{background:#edf0f5;padding:2px 4px;border-radius:3px}@media(max-width:700px){.wrap{padding:10px}.controls{align-items:stretch;flex-direction:column}.controls input,.controls select{min-width:100%}.parameter-distribution{grid-template-columns:1fr}}
#quality-details{margin-top:14px}#quality-summary th:nth-child(2),#quality-summary td:nth-child(2),#quality-table th,#quality-table td{text-align:left}#quality-table td:nth-child(n+3){white-space:normal;overflow-wrap:anywhere}
#lifecycle-summary .controls{flex-wrap:wrap}#lifecycle-summary .table-scroll{max-width:100%;overflow-x:auto}#lifecycle-table thead th{white-space:normal}
"""
    script = """
function attachQualityFilters(){
    const details=document.getElementById('quality-details');
    if(!details)return;
    const severity=document.getElementById('quality-severity');
    const code=document.getElementById('quality-code');
    const search=document.getElementById('quality-search');
    const previous=document.getElementById('quality-prev');
    const next=document.getElementById('quality-next');
    const count=document.getElementById('quality-count');
    const rows=[...details.querySelectorAll('tbody tr')];
    const text=rows.map(row=>row.textContent.toLowerCase());
    const pageSize=25;
    let page=0;
    function apply(){
        const term=search.value.trim().toLowerCase();
        const start=page*pageSize;
        let matched=0;
        rows.forEach((row,index)=>{
            const match=(!severity.value||row.dataset.severity===severity.value)&&
                (!code.value||row.dataset.code===code.value)&&text[index].includes(term);
            row.hidden=!match||matched<start||matched>=start+pageSize;
            if(match)matched++;
        });
        count.textContent=matched?`${start+1}–${Math.min(start+pageSize,matched)} of ${matched} findings`:'No matching findings';
        previous.disabled=page===0;
        next.disabled=start+pageSize>=matched;
    }
    function reset(){page=0;apply();}
    severity.addEventListener('change',reset);
    code.addEventListener('change',reset);
    search.addEventListener('input',reset);
    previous.addEventListener('click',()=>{page--;apply();});
    next.addEventListener('click',()=>{page++;apply();});
    apply();
}
attachQualityFilters();
function showSharedColumns(table, fields, rows){
  const context = document.getElementById(table.id+'-context');
  const shared = [];
  for(const header of table.tHead.rows[0].cells){
    const label = header.textContent.trim();
    if(!fields.includes(label)) continue;
    const index = header.cellIndex;
    const values = new Set(rows.map(row=>row.cells[index].textContent.trim()));
    const value = values.size===1 ? values.values().next().value : '';
    const move = value!=='' && value!=='-';
    header.hidden = move;
    for(const row of table.tBodies[0].rows) row.cells[index].hidden = move;
    if(move) shared.push(label+': '+value);
  }
  context.hidden = !shared.length;
  context.textContent = shared.join(' · ');
}
function attachFilter(inputId,tableId,countId,label,fields){
  const input=document.getElementById(inputId), table=document.getElementById(tableId);
  const rows=[...table.querySelectorAll('tbody .filter-row')], count=document.getElementById(countId);
  function apply(){
    const term=input.value.trim().toLowerCase();
    const shown=rows.filter(row=>{
      const match=!term||row.textContent.toLowerCase().includes(term);
      row.hidden=!match;
      return match;
    });
    count.textContent=shown.length+' of '+rows.length+' '+label+' shown';
    showSharedColumns(table,fields,shown);
  }
  input.addEventListener('input',apply);apply();
}
function attachLifecycleFilters(){const view=document.getElementById('lifecycle-view');const realization=document.getElementById('lifecycle-realization');const lifecycle=document.getElementById('lifecycle-number');const count=document.getElementById('lifecycle-count');const rows=[...document.querySelectorAll('#lifecycle-table tbody .lifecycle-row')];function apply(){const details=view.value==='details';realization.disabled=!details;lifecycle.disabled=!details;let shown=0;for(const row of rows){const match=details&&(realization.value==='all'||row.dataset.realization===realization.value)&&(lifecycle.value==='all'||row.dataset.lifecycle===lifecycle.value);row.hidden=!match;if(match)shown++;}count.textContent=details?shown+' of '+rows.length+' lifecycle rows shown; pooled summary also shown':'Pooled summary only';}view.addEventListener('change',apply);realization.addEventListener('change',apply);lifecycle.addEventListener('change',apply);apply();}
function attachRealizationFilters(){const realization=document.getElementById('realization-number');const count=document.getElementById('realization-count');const rows=[...document.querySelectorAll('#realization-table tbody .realization-row')];function apply(){let shown=0;for(const row of rows){const match=realization.value==='all'||row.dataset.realization===realization.value;row.hidden=!match;if(match)shown++;}count.textContent=shown+(shown===1?' realization shown':' realizations shown');}realization.addEventListener('change',apply);apply();}
function attachConvergence(){const select=document.getElementById('convergence-series');const panels=[...document.querySelectorAll('.convergence-series')];if(!select||!panels.length)return;function apply(){for(const panel of panels)panel.hidden=panel.dataset.series!==select.value;}select.addEventListener('change',apply);apply();}
function attachFrequency(){const select=document.getElementById('frequency-realization');const lines=[...document.querySelectorAll('.frequency-realization-line')];const count=document.getElementById('frequency-count');if(!select||!lines.length)return;function apply(){const all=select.value==='all';let shown=0;for(const line of lines){const match=all||line.dataset.realization===select.value;line.style.display=match?'':'none';if(match)shown++;}count.textContent=all?shown+' realization curves shown':'Realization '+select.value+' shown';}select.addEventListener('change',apply);apply();}
attachLifecycleFilters();attachRealizationFilters();attachConvergence();attachFrequency();
const convergenceSummary = document.getElementById('convergence-summary-table');
const seriesFields = ['Location','Distribution','Duration'];
showSharedColumns(convergenceSummary,[...seriesFields,'Realizations'],[...convergenceSummary.tBodies[0].rows]);
attachFilter('convergence-filter','convergence-detail-table','convergence-detail-count','parameter values',[...seriesFields,'Parameter','Reference','Line']);
attachFilter('event-filter','event-table','event-count','events',['Type','Location']);
"""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title><style>{REPORT_HEADER_STYLE}{style}</style></head>
<body><main class="wrap">{header}
<section class="cards"><div class="card"><div class="value">{inventory.realization_count:,}</div><div class="label">Present realizations / {simulation.configured_realizations:,} configured</div></div><div class="card"><div class="value">{inventory.complete_lifecycle_count:,}</div><div class="label">Complete lifecycles / {simulation.configured_lifecycles:,} configured</div></div><div class="card"><div class="value">{inventory.event_count:,}</div><div class="label">Hydrologic events</div></div><div class="card"><div class="value">{_format_number(overall.get('mean'))}</div><div class="label">Mean exceedance probability</div></div><div class="card"><div class="value status-{'valid' if quality.is_valid else 'invalid'}">{'VALID' if quality.is_valid else 'INVALID'}</div><div class="label">Run quality: {quality.errors} errors, {quality.warnings} warnings</div></div></section>
<section class="panel" id="run-quality"><h2>Run quality</h2><table id="quality-summary"><thead><tr><th>Severity</th><th>Code</th><th>Count</th></tr></thead><tbody>{quality_summary_rows}</tbody></table>{quality_details}</section>
<section class="panel" id="lifecycle-summary"><h2 id="lifecycle-heading">Lifecycle summary and pooled summary</h2><p class="note">The table opens with only the pooled summary. Select lifecycle rows to inspect details. Minimum and maximum cells show annual exceedance probability followed by its reciprocal return-period description; a minimum of 0 has no finite return period.</p><div class="controls"><label for="lifecycle-view">Rows:</label><select id="lifecycle-view"><option value="pooled">Pooled summary only</option><option value="details">Pooled + lifecycle rows</option></select><label for="lifecycle-realization">Realization:</label><select id="lifecycle-realization" disabled><option value="all">All realizations</option>{lifecycle_realization_options}</select><label for="lifecycle-number">Lifecycle:</label><select id="lifecycle-number" disabled><option value="all">All lifecycles</option>{lifecycle_options}</select><span id="lifecycle-count" class="note"></span></div><div class="table-scroll" role="region" aria-labelledby="lifecycle-heading" tabindex="0"><table id="lifecycle-table"><thead><tr><th>Scope</th><th>Realization</th><th>Events</th><th>Mean probability</th><th>Minimum probability (return period)</th><th>Maximum probability (return period)</th></tr></thead><tbody>{lifecycle_rows}<tr class="pooled-row"><th>Pooled events</th><th>All</th>{_lifecycle_summary_cells(overall)}</tr></tbody></table></div></section>
<section class="panel"><h2>Realization results</h2><p class="note">MeanLog, StDvLog, and Skew are the sampled distribution parameters for the selected realization.{common_distribution_text}{common_duration_text}</p><div class="controls"><label for="realization-number">Realization:</label><select id="realization-number">{realization_options}</select><span id="realization-count" class="note"></span></div><table id="realization-table"><thead><tr><th>Scope</th>{realization_optional_headers}<th>MeanLog</th><th>StDvLog</th><th>Skew</th></tr></thead><tbody>{realization_rows}</tbody></table></section>
<section class="panel" id="parameter-convergence"><h2>Realization parameter convergence</h2><p class="note">Realization-specific HSR parameters are ordered by realization ID. The running mean is compared with the populated configured reference from the selected <code>.hs</code> file. This view is descriptive and does not assign pass or warning status.</p><div class="diagnostic-cards"><span><strong>{len(convergence_series)}</strong> configured parameter series</span><span><strong>{null_parameter_count}</strong> null configured parameters omitted</span><span><strong>{ambiguous_match_count}</strong> ambiguous matches omitted</span><span><strong>{conflict_count}</strong> conflicting realization values omitted</span></div><div class="controls"><label for="convergence-series">Series:</label><select id="convergence-series">{convergence_options}</select></div>{convergence_empty}{''.join(convergence_panels)}<h3>Convergence summary</h3><p id="convergence-summary-table-context" class="note" role="status" hidden></p><table id="convergence-summary-table"><thead><tr><th>Location</th><th>Distribution</th><th>Duration</th><th>Parameter</th><th>Reference</th><th>Realizations</th><th>Final mean</th><th>Difference</th><th>Difference (%)</th><th>Recent drift</th></tr></thead><tbody>{''.join(convergence_summary_rows)}</tbody></table><details><summary>Realization parameter details</summary><div class="controls"><label for="convergence-filter">Filter:</label><input id="convergence-filter" type="search" placeholder="Realization, location, distribution, parameter"><span id="convergence-detail-count" class="note"></span></div><p id="convergence-detail-table-context" class="note" role="status" hidden></p><table id="convergence-detail-table"><thead><tr><th>Realization</th><th>Location</th><th>Distribution</th><th>Duration</th><th>Parameter</th><th>Realized value</th><th>Reference</th><th>Difference</th><th>Source</th><th>Line</th></tr></thead><tbody>{''.join(convergence_detail_rows)}</tbody></table></details></section>
<section class="panel" id="frequency-curves"><h2>Analytical frequency curves</h2><p class="note">The configured <code>.hs</code> Log-Pearson Type III curve is compared with analytical curves calculated from each matched realization's <code>.hsr</code> parameters. The X-axis uses a normal probability scale with rare annual exceedance probabilities on the right.</p><div class="diagnostic-cards"><span><strong>{len(frequency_series)}</strong> frequency series</span><span><strong>{omitted_frequency_count}</strong> unsupported or incomplete distributions omitted</span></div>{frequency_content}</section>
<section class="panel"><h2>Pooled probability distribution</h2><p class="note">Bin boundaries come from configured <code>.hs</code> particular probabilities, including 1/100, 1/200, 1/500, and 1/1000 where configured.</p><table><thead><tr><th>Probability range</th><th>Events</th><th>Share</th><th>Distribution</th></tr></thead><tbody>{probability_rows}</tbody></table></section>
<section class="panel"><details><summary>Event-level data ({inventory.event_count:,} records)</summary><div class="controls"><label for="event-filter">Filter:</label><input id="event-filter" type="search" placeholder="Realization, lifecycle, year, location, probability"><span id="event-count" class="note"></span></div><p id="event-table-context" class="note" role="status" hidden></p><table id="event-table"><thead><tr><th>Realization</th><th>Lifecycle</th><th>Water year</th><th>Exc. probability</th><th>Start</th><th>End</th><th>Shape set</th><th>Type</th><th>Location</th><th>Actual magnitude</th><th>Attempted target (scaling failures)</th></tr></thead><tbody>{event_rows}</tbody></table></details></section>
<section class="panel"><h2>Method and provenance</h2><p>The selected <code>.simulation</code> supplies configured scope and model-alternative linkage; its referenced <code>.hs</code> supplies configured hydrologic distributions and probability thresholds; present <code>.hsr</code> files supply realization-specific distributions and generated events. Configured and present scope remain separate.</p><p>Simulation: <code>{escape(str(simulation.source.path if simulation.source else 'unknown'))}</code><br>Sampler: <code>{escape(str(sampler.source.path))}</code></p></section></main><script>{script}</script></body></html>"""


@dataclass(frozen=True)
class HydrologicSamplerStatisticsInputs:
    """Normalized inputs consumed only by this report type."""

    simulation: SimulationConfig
    sampler: HydrologicSamplerConfig
    inventory: ResultInventory
    quality: RunQualitySummary


def _report_sources(
    inputs: HydrologicSamplerStatisticsInputs,
    simulation_snapshot: SourceSnapshot,
    sampler_snapshot: SourceSnapshot,
) -> tuple[ReportSource, ...]:
    simulation = inputs.simulation
    if simulation.source is None:
        raise ValueError("Selected simulation has no source reference")

    sources = [
        ReportSource(
            simulation.source.path,
            "simulation_configuration",
            f"simulation/{simulation.source.path.name}",
            f"sources/simulation/{simulation.source.path.name}",
            snapshot=simulation_snapshot,
        ),
        ReportSource(
            inputs.sampler.source.path,
            "hydrologic_sampler_configuration",
            f"sampler/{inputs.sampler.source.path.name}",
            f"sources/sampler/{inputs.sampler.source.path.name}",
            snapshot=sampler_snapshot,
        ),
    ]
    seen_results: set[tuple[int, int, Path]] = set()
    for lifecycle in sorted(
        inputs.inventory.lifecycles,
        key=lambda item: (item.realization, item.lifecycle, str(item.source.path)),
    ):
        source_path = lifecycle.source.path.resolve()
        identity = (lifecycle.realization, lifecycle.lifecycle, source_path)
        if identity in seen_results:
            continue
        seen_results.add(identity)
        sources.append(
            ReportSource(
                source_path,
                "realized_sampling_result",
                (
                    f"realization/{lifecycle.realization}/"
                    f"lifecycle/{lifecycle.lifecycle}/{source_path.name}"
                ),
                snapshot=lifecycle.snapshot,
            )
        )
    return tuple(sources)


class HydrologicSamplerStatisticsReport:
    """Prepare and render the Hydrologic Sampler Statistics Report."""

    id = REPORT_ID
    display_name = REPORT_DISPLAY_NAME
    schema_version = REPORT_SCHEMA_VERSION
    renderer_revision = REPORT_RENDERER_REVISION

    def prepare(self, selection: ReportSelection) -> PreparedReport:
        simulation_document = parse_simulation_document(selection.simulation_file)
        simulation = simulation_document.value
        sampler_path = resolve_study_path(
            selection.study,
            simulation.hydrologic_sampler.file,
        )
        sampler_document = parse_sampler_document(sampler_path)
        sampler = sampler_document.value
        run_root = resolve_run_root(
            selection.study,
            (candidate.path for candidate in simulation.run_path_candidates),
        )
        inventory = discover_results(run_root)
        coverage = {
            "configured_realizations": simulation.configured_realizations,
            "present_realizations": inventory.realization_count,
            "configured_lifecycles": simulation.configured_lifecycles,
            "present_lifecycles": inventory.lifecycle_count,
            "complete_lifecycles": inventory.complete_lifecycle_count,
            "hsr_files": inventory.hsr_count,
            "event_count": inventory.event_count,
        }
        if inventory.hsr_count == 0:
            raise ReportPreflightError(
                "no-hsr-results",
                (
                    "Cannot generate a Hydrologic Sampler Statistics Report because no "
                    ".hsr files were found for the explicitly selected simulation"
                ),
                report_id=self.id,
                simulation=simulation.name,
                run_root=inventory.run_root,
                coverage=coverage,
            )

        quality = validate_run(simulation, inventory)
        inputs = HydrologicSamplerStatisticsInputs(
            simulation,
            sampler,
            inventory,
            quality,
        )
        return PreparedReport(
            report_id=self.id,
            study=selection.study.resolve(),
            simulation_name=simulation.name,
            run_root=inventory.run_root,
            sources=_report_sources(
                inputs, simulation_document.source.snapshot, sampler_document.source.snapshot,
            ),
            coverage=coverage,
            quality=quality.to_dict(),
            is_valid=quality.is_valid,
            payload=inputs,
            limitations=(
                "Raw HSR files are fingerprinted but are not copied into this archive.",
                (
                    "This archive describes hydrologic-sampling state consumed by "
                    "wat-fra-report, not every HEC-WAT model input."
                ),
            ),
        )

    def render(
        self,
        prepared: PreparedReport,
        archive_metadata: Mapping[str, str] | None = None,
    ) -> str:
        if prepared.report_id != self.id:
            raise ValueError(
                f"Prepared report {prepared.report_id!r} does not belong to {self.id!r}"
            )
        if not isinstance(prepared.payload, HydrologicSamplerStatisticsInputs):
            raise TypeError("Prepared report payload is not Hydrologic Sampler Statistics data")
        inputs = prepared.payload
        return render_hydrologic_sampler_statistics_report(
            inputs.simulation,
            inputs.sampler,
            inputs.inventory,
            inputs.quality,
            archive_metadata,
        )


HYDROLOGIC_SAMPLER_STATISTICS_REPORT = HydrologicSamplerStatisticsReport()
