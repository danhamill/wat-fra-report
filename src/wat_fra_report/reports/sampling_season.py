"""Sampling Season Report based on structured HSX event timing."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from html import escape
from os.path import relpath
from pathlib import Path
import re
from statistics import fmean, median
from typing import Mapping, Sequence

from wat_fra_report.results.hsx import discover_hsx_results
from wat_fra_report.models import (
    HydrologicSamplerConfig,
    SamplingSeasonEvent,
    SamplingSeasonInventory,
    SimulationConfig,
)
from wat_fra_report.reports.base import (
    PreparedReport,
    ReportPreflightError,
    ReportSelection,
    ReportSource,
)
from wat_fra_report.reports.header import REPORT_HEADER_STYLE, render_report_header
from wat_fra_report.results.run_root import resolve_run_root
from wat_fra_report.source import SourceSnapshot
from wat_fra_report.sampler import parse_sampler_document
from wat_fra_report.simulation import parse_simulation_document, resolve_study_path


REPORT_ID = "sampling-season"
REPORT_DISPLAY_NAME = "Sampling Season Report"
REPORT_SCHEMA_VERSION = 1
REPORT_RENDERER_REVISION = 25
_WEEKLY_YEAR_START = date(1999, 10, 1)
_WEEKLY_YEAR_DAYS = (date(2000, 10, 1) - _WEEKLY_YEAR_START).days
_MONTHS = {
    name.lower(): number
    for number, name in enumerate(
        (
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ),
        start=1,
    )
}
_MONTHS.update({name[:3]: number for name, number in tuple(_MONTHS.items())})
_SHORT_DATE = re.compile(
    r"^(?P<day>\d{1,2})(?P<month>[A-Za-z]{3})(?P<year>\d+)(?:,\s*(?P<hour>\d{1,2}):(?P<minute>\d{2}))?$"
)
_LONG_DATE = re.compile(
    r"^(?P<day>\d{1,2})\s+(?P<month>[A-Za-z]+)\s+(?P<year>\d+),\s*"
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2})$"
)
_MONTH_LABELS = ("Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep")


@dataclass(frozen=True)
class HecDateTime:
    text: str
    year: int
    month: int
    day: int
    hour: int
    minute: int

    @property
    def absolute_minutes(self) -> int:
        return (_days_before_year(self.year) + _days_before_month(self.year, self.month) + self.day - 1) * 1440 + self.hour * 60 + self.minute

    @property
    def date_label(self) -> str:
        month = tuple(_MONTHS)[self.month - 1]
        return f"{month[:3].title()} {self.day}"

    @property
    def time_label(self) -> str:
        return f"{self.date_label}, {self.hour:02d}:{self.minute:02d}"


@dataclass(frozen=True)
class SeasonEventRecord:
    realization: int
    lifecycle: int
    event: SamplingSeasonEvent
    sampled: HecDateTime
    sampling_start: HecDateTime
    sampling_end: HecDateTime
    hydrograph_start: HecDateTime
    hydrograph_end: HecDateTime

    @property
    def duration_days(self) -> float:
        return (self.hydrograph_end.absolute_minutes - self.hydrograph_start.absolute_minutes) / 1440.0


@dataclass(frozen=True)
class SamplingSeasonInputs:
    simulation: SimulationConfig
    sampler: HydrologicSamplerConfig
    inventory: SamplingSeasonInventory
    records: tuple[SeasonEventRecord, ...]
    date_findings: tuple[str, ...]
    study_root: Path


def _study_relative_source(path: Path, study_root: Path) -> str:
    try:
        return relpath(path, study_root)
    except ValueError:
        return "Outside study volume"


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _days_in_month(year: int, month: int) -> int:
    values = (31, 29 if _is_leap(year) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    return values[month - 1]


def _days_before_year(year: int) -> int:
    previous = year - 1
    return 365 * previous + previous // 4 - previous // 100 + previous // 400


def _days_before_month(year: int, month: int) -> int:
    return sum(_days_in_month(year, value) for value in range(1, month))


def _parse_hec_datetime(value: str) -> HecDateTime:
    match = _SHORT_DATE.match(value.strip()) or _LONG_DATE.match(value.strip())
    if match is None:
        raise ValueError(f"Unrecognized HEC date: {value!r}")
    month_text = match.group("month").lower()
    month = _MONTHS.get(month_text) or _MONTHS.get(month_text[:3])
    if month is None:
        raise ValueError(f"Unrecognized month in HEC date: {value!r}")
    year = int(match.group("year"))
    day = int(match.group("day"))
    hour = int(match.group("hour") or 0)
    minute = int(match.group("minute") or 0)
    if year < 1 or not 1 <= day <= _days_in_month(year, month):
        raise ValueError(f"Invalid calendar date: {value!r}")
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError(f"Invalid clock time: {value!r}")
    return HecDateTime(value, year, month, day, hour, minute)


def _build_records(inventory: SamplingSeasonInventory) -> tuple[tuple[SeasonEventRecord, ...], tuple[str, ...]]:
    records: list[SeasonEventRecord] = []
    findings: list[str] = []
    for lifecycle in inventory.lifecycles:
        for event in lifecycle.events:
            try:
                record = SeasonEventRecord(
                    lifecycle.realization,
                    lifecycle.lifecycle,
                    event,
                    _parse_hec_datetime(event.sampled_date),
                    _parse_hec_datetime(event.sampling_window_start),
                    _parse_hec_datetime(event.sampling_window_end),
                    _parse_hec_datetime(event.hydrograph_start),
                    _parse_hec_datetime(event.hydrograph_end),
                )
            except ValueError as error:
                findings.append(
                    f"Realization {lifecycle.realization}, lifecycle {lifecycle.lifecycle}, "
                    f"water year {event.water_year}: {error}"
                )
                continue
            if record.duration_days < 0:
                findings.append(
                    f"Realization {lifecycle.realization}, lifecycle {lifecycle.lifecycle}, "
                    f"water year {event.water_year}: hydrograph end precedes start"
                )
                continue
            records.append(record)
    return tuple(records), tuple(findings)


def _sources(
    inputs: SamplingSeasonInputs,
    simulation_snapshot: SourceSnapshot,
    sampler_snapshot: SourceSnapshot,
) -> tuple[ReportSource, ...]:
    simulation_source = inputs.simulation.source
    if simulation_source is None:
        raise ValueError("Selected simulation has no source reference")
    sources = [
        ReportSource(
            simulation_source.path,
            "simulation_configuration",
            f"simulation/{simulation_source.path.name}",
            f"sources/simulation/{simulation_source.path.name}",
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
    seen: set[tuple[int, int, Path]] = set()
    for lifecycle in sorted(inputs.inventory.lifecycles, key=lambda item: (item.realization, item.lifecycle, str(item.source.path))):
        path = lifecycle.source.path.resolve()
        identity = (lifecycle.realization, lifecycle.lifecycle, path)
        if identity in seen:
            continue
        seen.add(identity)
        sources.append(
            ReportSource(
                path,
                "sampling_season_result",
                f"realization/{lifecycle.realization}/lifecycle/{lifecycle.lifecycle}/{path.name}",
                snapshot=lifecycle.snapshot,
            )
        )
    return tuple(sources)


def _season_x(minutes: float, width: int = 960) -> float:
    return 70 + minutes / (366 * 1440) * width


def _weekly_calendar_day(month: int, day: int) -> int:
    year = _WEEKLY_YEAR_START.year + (month < 10)
    return (date(year, month, day) - _WEEKLY_YEAR_START).days


def _calendar_axes(height: int) -> str:
    lines: list[str] = []
    for index, label in enumerate(_MONTH_LABELS):
        month = ((index + 9) % 12) + 1
        x = _season_x(_weekly_calendar_day(month, 1) * 1440)
        next_x = _season_x((_weekly_calendar_day(month % 12 + 1, 1) if month != 9 else _WEEKLY_YEAR_DAYS) * 1440)
        label_x = (x + next_x) / 2
        lines.append(f"<line class='grid' x1='{x:.1f}' y1='28' x2='{x:.1f}' y2='{height - 35}'/><text class='tick' x='{label_x:.1f}' y='{height - 13}' text-anchor='middle'>{label}</text>")
    return "".join(lines)


def _configured_date(value: str) -> HecDateTime:
    match = re.match(r"^(?P<day>\d{1,2})(?P<month>[A-Za-z]{3})$", value.strip())
    if match is None:
        raise ValueError(f"Invalid configured season date: {value!r}")
    month = _MONTHS.get(match.group("month").lower())
    if month is None:
        raise ValueError(f"Invalid configured season month: {value!r}")
    day = int(match.group("day"))
    if not 1 <= day <= _days_in_month(2000, month):
        raise ValueError(f"Invalid configured season date: {value!r}")
    return HecDateTime(value, 2000, month, day, 0, 0)


def _configured_windows(sampler: HydrologicSamplerConfig) -> list[tuple[str, HecDateTime, HecDateTime]]:
    windows: list[tuple[str, HecDateTime, HecDateTime]] = []
    for season in sampler.seasons:
        if not season.start or not season.end or season.probability == 0:
            continue
        try:
            start = _configured_date(season.start)
            end = _configured_date(season.end)
        except ValueError:
            continue
        label = f"{escape(season.name)}: {escape(season.start.title())}–{escape(season.end.title())}"
        windows.append((label, start, end))
    return windows


def _configured_intervals(lower: HecDateTime, upper: HecDateTime) -> tuple[tuple[int, int], ...]:
    start = _weekly_calendar_day(lower.month, lower.day)
    end = _weekly_calendar_day(upper.month, upper.day) + 1
    if start == end:
        return ((0, _WEEKLY_YEAR_DAYS),)
    if end < start:
        return ((start, _WEEKLY_YEAR_DAYS), (0, end))
    return ((start, end),)


def _configured_bands(windows: Sequence[tuple[str, HecDateTime, HecDateTime]], height: int) -> str:
    bands: list[str] = []
    for label, lower, upper in windows:
        for left, right in _configured_intervals(lower, upper):
            x = _season_x(left * 1440)
            width = _season_x(right * 1440) - x
            bands.append(
                f"<rect class='configured-band' x='{x:.1f}' y='28' width='{width:.1f}' "
                f"height='{height - 63}'><title>Configured sampling season: {label}</title></rect>"
            )
    return "".join(bands)


def _outside_configured_windows(
    value: HecDateTime, windows: Sequence[tuple[str, HecDateTime, HecDateTime]]
) -> bool:
    date = (value.month, value.day)
    for _, lower, upper in windows:
        start, end = (lower.month, lower.day), (upper.month, upper.day)
        if start <= end:
            if start <= date <= end:
                return False
        elif date >= start or date <= end:
            return False
    return True


def _date_series(records: Sequence[SeasonEventRecord]) -> tuple[tuple[str, list[HecDateTime], str], ...]:
    return (
        ("Sampled event date", [record.sampled for record in records], "sampled"),
        ("Hydrograph start", [record.hydrograph_start for record in records], "start"),
        ("Hydrograph end", [record.hydrograph_end for record in records], "end"),
    )


def _distribution_bars(
    series: Sequence[tuple[str, list[HecDateTime], str]],
    windows: Sequence[tuple[str, HecDateTime, HecDateTime]] = (),
) -> str:
    season_intervals = [interval for _, lower, upper in windows for interval in _configured_intervals(lower, upper)]
    season_edges = {edge for interval in season_intervals for edge in interval}
    season_edges.difference_update((0, _WEEKLY_YEAR_DAYS))
    boundaries = sorted({0, _WEEKLY_YEAR_DAYS, *range(7, _WEEKLY_YEAR_DAYS, 7)} | season_edges)
    distributions = [
        (
            label,
            Counter(bisect_right(boundaries, _weekly_calendar_day(value.month, value.day)) - 1 for value in dates),
            css_class,
        )
        for label, dates, css_class in series
    ]
    maximum = max(1, *(max(counts.values(), default=0) for _, counts, _ in distributions))
    bars: list[str] = []
    for row, (label, counts, css_class) in enumerate(distributions):
        baseline = 124 + row * 99
        bars.append(
            f"<text class='row-label' x='70' y='{baseline - 78}'>{label}</text>"
            f"<line class='baseline' x1='70' y1='{baseline}' x2='1030' y2='{baseline}'/>"
        )
        if counts:
            bars.append(
                f"<text class='tick' x='62' y='{baseline - 46}' text-anchor='end'>{maximum:,}</text>"
                f"<text class='tick' x='62' y='{baseline + 4}' text-anchor='end'>0</text>"
            )
        for week, count in sorted(counts.items()):
            first, end = boundaries[week], boundaries[week + 1]
            left, right = _season_x(first * 1440), _season_x(end * 1440)
            bin_width = right - left
            inset = bin_width * 0.12
            boundary_inset = max(inset, min(3.0, bin_width * 0.25))
            left_inset = boundary_inset if first in season_edges else inset
            right_inset = boundary_inset if end in season_edges else inset
            bar_height = 50 * count / maximum
            start_date = _WEEKLY_YEAR_START + timedelta(days=first)
            end_date = _WEEKLY_YEAR_START + timedelta(days=end - 1)
            start_label = f"{_MONTH_LABELS[(start_date.month - 10) % 12]} {start_date.day}"
            end_label = f"{_MONTH_LABELS[(end_date.month - 10) % 12]} {end_date.day}"
            events = "event" if count == 1 else "events"
            season_note = ""
            if season_intervals:
                inside = any(start <= first < stop for start, stop in season_intervals)
                season_note = " (inside sampling season)" if inside else " (outside sampling season)"
            bars.append(
                f"<rect class='date-bar {css_class}' x='{left + left_inset:.1f}' y='{baseline - bar_height:.1f}' "
                                f"width='{bin_width - left_inset - right_inset:.1f}' height='{bar_height:.3f}'>"
                f"<title>{label}, {start_label}–{end_label}: {count:,} {events}{season_note}</title></rect>"
            )
    return "".join(bars)


def _sampled_date_offset_summary(records: Sequence[SeasonEventRecord]) -> str:
    offsets = {
        record.sampled.absolute_minutes - record.hydrograph_start.absolute_minutes
        for record in records
    }
    if not offsets:
        return ""

    def days(minutes: int) -> str:
        return f"{minutes / 1440:,.4f}".rstrip("0").rstrip(".")

    label = "<strong>Hydrograph start to sampled event date:</strong>"
    shortest, longest = min(offsets), max(offsets)
    if shortest == longest:
        return f"{label} {days(shortest)} days (constant across this selection)."
    return f"{label} {days(shortest)} to {days(longest)} days ({len(offsets):,} distinct offsets)."


def _distribution_svg(
    records: Sequence[SeasonEventRecord],
    sampler: HydrologicSamplerConfig,
    shape_groups: Mapping[str, list[SeasonEventRecord]],
) -> str:
    height = 368
    windows = _configured_windows(sampler)
    labels = [label for label, _, _ in windows]
    legend = (
        "<p class='season-legend'><span class='season-key' aria-hidden='true'></span> "
        f"<strong>Configured sampling season:</strong> {'; '.join(labels)}. "
        "The shading marks when event dates can be sampled, not when hydrographs must start or end.</p>"
        if labels else ""
    )
    options = ["<option>All shape sets</option>"]
    summaries: list[str] = []
    offsets: list[str] = []
    plots: list[str] = []
    selections = [records, *(shape_groups[shape] for shape in sorted(shape_groups))]
    for shape in sorted(shape_groups):
        options.append(f"<option>{escape(shape or '(Unspecified)')}</option>")
    for index, selection in enumerate(selections):
        series = _date_series(selection)
        hidden = " hidden" if index else ""
        summary = f"{len(selection):,} {'event' if len(selection) == 1 else 'events'} shown."
        if windows:
            outside = [sum(_outside_configured_windows(date, windows) for date in dates) for _, dates, _ in series]
            summary += (f" Outside the configured season: {outside[0]:,} sampled dates, "
                        f"{outside[1]:,} hydrograph starts, {outside[2]:,} hydrograph ends.")
        else:
            summary += " Outside-season counts are unavailable without configured season dates."
        offsets.append(f"<span class='date-offset'{hidden}>{_sampled_date_offset_summary(selection)}</span>")
        summaries.append(f"<span class='date-summary'{hidden}>{summary}</span>")
        style = " style='display:none'" if index else ""
        plots.append(f"<g class='date-distribution'{style}>{_distribution_bars(series, windows)}</g>")
    controls = (
        "<div id='date-controls' hidden><div><label for='date-shape'>Shape set:</label> "
        f"<select id='date-shape'>{''.join(options)}</select></div>"
        f"<span aria-live='polite' aria-atomic='true'>{''.join(offsets)}</span></div>"
        if shape_groups else ""
    )
    return (
        f"{legend}{controls}<p id='date-status' role='status'>{''.join(summaries)}</p>"
        "<div class='chart-scroll' tabindex='0' role='region' aria-label='Weekly date chart'>"
        f"<svg class='calendar-chart' viewBox='0 0 1060 {height}' role='img' "
        "aria-label='Weekly counts of sampled event dates, hydrograph starts, and hydrograph ends'>"
        f"{_configured_bands(windows, height)}{_calendar_axes(height)}{''.join(plots)}</svg></div>"
    )


def _fmt(value: float) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _sampling_window_exceptions(records: Sequence[SeasonEventRecord]) -> str:
    rows: list[str] = []
    start_count = end_count = 0
    for record in records:
        lower, upper = record.sampling_start.absolute_minutes, record.sampling_end.absolute_minutes
        if lower > upper:
            continue
        starts_before = record.hydrograph_start.absolute_minutes < lower
        ends_after = record.hydrograph_end.absolute_minutes > upper
        if not (starts_before or ends_after):
            continue
        start_count += starts_before
        end_count += ends_after
        rows.append(
            f"<tr data-starts-before='{int(starts_before)}' data-ends-after='{int(ends_after)}'"
            f" data-realization='{record.realization}' data-lifecycle='{record.lifecycle}'>"
            f"<td>{record.realization}</td><td>{record.lifecycle}</td><td>{record.event.water_year}</td>"
            f"<td>{escape(record.hydrograph_start.text)}</td><td>{escape(record.sampled.text)}</td>"
            f"<td>{escape(record.hydrograph_end.text)}</td></tr>"
        )
    return (
        "<p class='note'>Find hydrographs that start before or end after their realized sampling window. "
        "An exact match to the window start or end does not count as before or after. Reversed windows are excluded. "
        "Peak date is the HSX sampled event date, not a peak measured from the flow time series.</p>"
        "<div id='window-exception-controls' hidden><div><label for='window-exception-filter'>Hydrograph timing:</label> "
        "<select id='window-exception-filter'><option value=''>Choose a timing condition</option>"
        f"<option value='start'>Starts before the sampling window ({start_count:,})</option>"
        f"<option value='end'>Ends after the sampling window ({end_count:,})</option></select></div>"
        "<div><label for='window-realization'>Realization:</label> "
        "<select id='window-realization' disabled><option value=''>All realizations</option></select></div>"
        "<div><label for='window-lifecycle'>Lifecycle:</label> "
        "<select id='window-lifecycle' disabled><option value=''>All lifecycles</option></select></div></div>"
        "<p id='window-exception-status' role='status' hidden></p>"
        "<table id='window-exception-table' hidden><thead><tr><th>Realization</th><th>Lifecycle</th><th>Event</th>"
        "<th>Hydrograph start</th><th>Peak date</th>"
        f"<th>Hydrograph end</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )


def render_sampling_season_report(inputs: SamplingSeasonInputs, archive_metadata: Mapping[str, str] | None = None) -> str:
    records = inputs.records
    durations = [record.duration_days for record in records]
    sampled_counts = Counter(record.sampled.date_label for record in records)
    duration_counts = Counter(durations)
    shape_groups: dict[str, list[SeasonEventRecord]] = defaultdict(list)
    realization_shapes: dict[int, Counter[str]] = defaultdict(Counter)
    for record in records:
        shape_groups[record.event.shape_set].append(record)
        realization_shapes[record.realization][record.event.shape_set] += 1

    season_rows = "".join(
        "<tr>"
        f"<td>{season.index}</td><td>{escape(season.name)}</td><td>{escape(season.start or '-')}</td>"
        f"<td>{escape(season.end or '-')}</td><td>{escape(season.shape or '-')}</td>"
        f"<td>{season.probability if season.probability is not None else '-'}</td>"
        f"<td>{escape(season.method)}</td></tr>"
        for season in inputs.sampler.seasons
        if season.probability != 0
    )
    shape_rows = "".join(
        f"<tr><td>{escape(shape)}</td><td>{len(items):,}</td>"
        f"<td>{len(items) / len(records):.2%}</td></tr>"
        for shape, items in sorted(shape_groups.items())
    )
    sampling_window_counts = Counter(
        (record.sampling_start.time_label, record.sampling_end.time_label)
        for record in records
    )
    sampling_window_rows = "".join(
        f"<tr><td>{escape(start)}</td><td>{escape(end)}</td><td>{count:,}</td>"
        f"<td>{count / len(records):.2%}</td></tr>"
        for (start, end), count in sorted(sampling_window_counts.items())
    )
    duration_rows = "".join(
        f"<tr><td>{_fmt(duration)}</td><td>{count:,}</td><td>{count / len(records):.2%}</td></tr>"
        for duration, count in sorted(duration_counts.items())
    )
    maximum_duration_count = max(duration_counts.values(), default=1)
    duration_bars = "".join(
        f"<div><span>{_fmt(duration)} days</span>"
        f"<span class='bar' style='width:{100 * count / maximum_duration_count:.2f}%'></span></div>"
        for duration, count in sorted(duration_counts.items())
    )
    location_lists = {record.event.locations for record in records}
    common_locations = next(iter(location_lists)) if len(location_lists) == 1 else ()
    location_note = (
        f"<p class='note'>Shared locations: {escape(', '.join(common_locations))}.</p>" if common_locations else ""
    )
    location_header = "" if common_locations else "<th>Location</th>"
    shape_names = sorted(shape_groups)
    realization_header = "".join(f"<th>{escape(shape)}</th>" for shape in shape_names)
    realization_rows = "".join(
        f"<tr><td>{realization}</td>" + "".join(
            f"<td>{counts[shape]:,}<br><span class='note'>{counts[shape] / sum(counts.values()):.1%}</span></td>"
            for shape in shape_names
        ) + "</tr>"
        for realization, counts in sorted(realization_shapes.items())
    )
    event_shape_options = "".join(
        f"<option value='shape:{escape(shape)}'>{escape(shape or '(Unspecified)')}</option>" for shape in shape_names
    )
    event_rows = "".join(
        f"<tr class='event-row' data-realization='{record.realization}' data-lifecycle='{record.lifecycle}' "
        f"data-shape='shape:{escape(record.event.shape_set)}'>"
        f"<td>{record.realization}</td><td>{record.lifecycle}</td><td>{record.event.water_year}</td>"
        f"<td>{escape(record.hydrograph_start.time_label)}</td><td>{escape(record.sampled.time_label)}</td>"
        f"<td>{escape(record.hydrograph_end.time_label)}</td><td>{_fmt(record.duration_days)}</td>"
        f"<td>{escape(record.event.shape_set)}</td>"
        + ("" if common_locations else f"<td>{escape(', '.join(record.event.locations))}</td>")
        + f"<td>{escape(_study_relative_source(record.event.source.path, inputs.study_root))}</td></tr>"
        for record in records
    )
    finding_rows = "".join(f"<li>{escape(item)}</li>" for item in inputs.date_findings) or "<li>No date parsing or consistency findings.</li>"
    title = f"{inputs.simulation.name} {REPORT_DISPLAY_NAME}"
    header = render_report_header(
        title,
        "Configured seasons from .hs; realized sampling and event timing from structured .hsx.",
        (("Run root", str(inputs.inventory.run_root)),),
        archive_metadata,
    )
    mean_duration = fmean(durations) if durations else 0.0
    median_duration = median(durations) if durations else 0.0
    return f"""<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{escape(title)}</title><style>{REPORT_HEADER_STYLE}
:root{{--ink:#172033;--muted:#5d687b;--line:#d8deea;--panel:#fff;--accent:#146c94;--start:#c47b16;--end:#7446a8}}*{{box-sizing:border-box}}body{{margin:0;background:#f4f6fa;color:var(--ink);font:14px/1.45 Segoe UI,Arial,sans-serif}}.wrap{{max-width:1450px;margin:auto;padding:24px}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:16px 0}}.card,.panel{{background:var(--panel);border:1px solid var(--line);border-radius:10px;box-shadow:0 2px 8px #1720330d}}.card{{padding:16px}}.card strong{{display:block;font-size:24px}}.panel{{padding:18px;margin:16px 0;overflow:auto}}.panel h2{{margin-top:0}}.note{{color:var(--muted)}}table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}th,td{{border-bottom:1px solid var(--line);padding:7px 9px;text-align:right;white-space:nowrap}}th{{background:#eef6fa;position:sticky;top:0}}th:first-child,td:first-child{{text-align:left}}.calendar-chart{{display:block;width:100%;min-width:680px;background:#fbfcfe;border:1px solid var(--line);border-radius:8px}}.configured-band{{fill:#2c7a58;opacity:.12}}.grid{{stroke:#e0e5ec;stroke-width:1}}.tick{{fill:var(--muted);font-size:12px}}.baseline{{stroke:#9ba7b8}}.row-label{{fill:var(--ink);font-size:12px;font-weight:600}}.bar{{display:block;height:11px;background:var(--accent);border-radius:3px}}details summary{{cursor:pointer;font-weight:700}}.section-summary{{font-size:1.5em;margin:0 0 8px}}input{{min-width:300px;padding:7px;border:1px solid #aeb8c7;border-radius:5px}}code{{overflow-wrap:anywhere}}@media(max-width:700px){{.wrap{{padding:10px}}}}
.chart-scroll{{overflow-x:auto}}#duration-chart{{max-width:36rem;margin-bottom:16px}}#duration-chart div{{display:grid;grid-template-columns:8rem minmax(0,1fr);align-items:center;margin:5px 0}}#date-controls:not([hidden]),#window-exception-controls:not([hidden]),#event-controls:not([hidden]){{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 14px}}#window-exception-controls{{margin-top:12px}}
.calendar-chart .row-label{{font-size:18px}}.calendar-chart .tick{{font-size:16px}}.date-bar.sampled{{fill:var(--accent)}}.date-bar.start{{fill:var(--start)}}.date-bar.end{{fill:var(--end)}}.season-key{{display:inline-block;width:1em;height:1em;vertical-align:-.12em;background:#d7e8df;border:1px solid #2c7a58}}.configured-band{{fill:#d7e8df;opacity:1;stroke:#658c78;stroke-width:1.5}}
</style></head><body><main class='wrap'>{header}
<section class='cards'><div class='card'><strong>{inputs.inventory.realization_count:,}</strong>Present realizations / {inputs.simulation.configured_realizations:,} configured</div><div class='card'><strong>{inputs.inventory.complete_lifecycle_count:,}</strong>Complete lifecycles / {inputs.simulation.configured_lifecycles:,} configured</div><div class='card'><strong>{len(records):,}</strong>Parsed events</div><div class='card'><strong>{len(sampled_counts):,}</strong>Sampled dates</div><div class='card'><strong>{len(shape_groups):,}</strong>Shape sets</div><div class='card'><strong>{_fmt(min(durations, default=0))}–{_fmt(max(durations, default=0))}</strong>Duration range (days)</div><div class='card'><strong>{_fmt(mean_duration)}</strong>Mean duration (days)</div><div class='card'><strong>{_fmt(median_duration)}</strong>Median duration (days)</div></section>
<section class='panel'><h2>Configured sampling seasons</h2><p class='note'>Configured references are descriptive; hydrograph bounds may extend beyond a configured sampled date.</p><table><thead><tr><th>Season</th><th>Name</th><th>Start</th><th>End</th><th>Shape</th><th>Probability</th><th>Method</th></tr></thead><tbody>{season_rows}</tbody></table></section>
<section class='panel' id='seasonal-date-distributions'><h2>Seasonal date distributions</h2><p class='note'>Bars show raw counts in seven-day bins starting October 1. Bins are shortened at sampling-season boundaries and at September 30. Hover over a bar for its dates and count. The rows share a count scale that adjusts to the selected shape set.</p>{_distribution_svg(records, inputs.sampler, shape_groups)}</section>
<section class='panel' id='realized-sampling-windows'><h2>Realized sampling windows</h2><table><thead><tr><th>Sampling start</th><th>Sampling end</th><th>Events</th><th>Share</th></tr></thead><tbody>{sampling_window_rows}</tbody></table>{_sampling_window_exceptions(records)}</section>
<section class='panel'><h2>Hydrograph duration distribution</h2><div id='duration-chart' aria-hidden='true'>{duration_bars}</div><table><thead><tr><th>Duration (days)</th><th>Events</th><th>Share</th></tr></thead><tbody>{duration_rows}</tbody></table></section>
<section class='panel' id='shape-set-usage'><h2>Shape-set usage</h2><p class='note'>Each event counts equally. See <a href='#event-details'>Event details</a> for individual dates, durations, and locations.</p><table><thead><tr><th>Shape set</th><th>Events</th><th>Share of events</th></tr></thead><tbody>{shape_rows}</tbody></table></section>
<section class='panel'><details id='realization-consistency'><summary class='section-summary'>Realization consistency ({len(realization_shapes):,} realization{'s' if len(realization_shapes) != 1 else ''})</summary><p class='note'>Counts and within-realization shares by shape set.</p><table><thead><tr><th>Realization</th>{realization_header}</tr></thead><tbody>{realization_rows}</tbody></table></details></section>
<section class='panel'><h2>Date diagnostics</h2><ul>{finding_rows}</ul></section>
<section class='panel' id='event-details'><details><summary>Event details ({len(records):,} records)</summary>
<p class='note'>Peak date is the HSX sampled event date, not a peak measured from the flow time series.</p>{location_note}
<div id='event-controls' hidden><div><label for='event-realization'>Realization:</label> <select id='event-realization'><option value=''>All realizations</option></select></div>
<div><label for='event-lifecycle'>Lifecycle:</label> <select id='event-lifecycle'><option value=''>All lifecycles</option></select></div>
<div><label for='event-shape'>Shape set:</label> <select id='event-shape'><option value=''>All shape sets</option>{event_shape_options}</select></div></div>
<p id='event-status' class='note' role='status' hidden></p>
<table id='event-table'><thead><tr><th>Realization</th><th>Lifecycle</th><th>Event</th><th>Hydrograph start</th><th>Peak date</th><th>Hydrograph end</th><th>Duration</th><th>Shape set</th>{location_header}<th>Source</th></tr></thead><tbody>{event_rows}</tbody></table></details></section>
</main><script>
const windowFilter = document.getElementById('window-exception-filter');
const windowTable = document.getElementById('window-exception-table');
const windowRows = [...windowTable.tBodies[0].rows];
const windowStatus = document.getElementById('window-exception-status');
const windowRealization = document.getElementById('window-realization');
const windowLifecycle = document.getElementById('window-lifecycle');
function updateScopeOptions(select, rows, field) {{
    const selected = select.value;
    const values = [...new Set(rows.map(row => row.dataset[field]))].sort((left, right) => Number(left) - Number(right));
    select.length = 1;
    for (const value of values) select.add(new Option(value, value));
    select.value = values.includes(selected) ? selected : '';
    select.disabled = !values.length;
}}
function showWindowExceptions() {{
    const mode = windowFilter.value;
    const byEndpoint = windowRows.filter(row =>
        (mode === 'start' && row.dataset.startsBefore === '1') ||
        (mode === 'end' && row.dataset.endsAfter === '1'));
    updateScopeOptions(windowRealization, byEndpoint, 'realization');
    const byRealization = byEndpoint.filter(row => !windowRealization.value || row.dataset.realization === windowRealization.value);
    updateScopeOptions(windowLifecycle, byRealization, 'lifecycle');
    const matches = new Set(byRealization.filter(row => !windowLifecycle.value || row.dataset.lifecycle === windowLifecycle.value));
    for (const row of windowRows) row.hidden = !matches.has(row);
    const shown = matches.size;
    windowTable.hidden = shown === 0;
    windowStatus.hidden = mode === '';
    windowStatus.textContent = shown ? `${{shown.toLocaleString('en-US')}} matching ${{shown === 1 ? 'event' : 'events'}}.` : 'No matching events.';
}}
for (const select of [windowFilter, windowRealization, windowLifecycle]) {{
    select.addEventListener('change', showWindowExceptions);
}}
showWindowExceptions();
document.getElementById('window-exception-controls').hidden = false;
const eventRealization = document.getElementById('event-realization');
const eventLifecycle = document.getElementById('event-lifecycle');
const eventShape = document.getElementById('event-shape');
const eventRows = [...document.querySelectorAll('#event-table .event-row')];
const eventStatus = document.getElementById('event-status');
function filterEventDetails() {{
    const byRealization = eventRows.filter(row => !eventRealization.value || row.dataset.realization === eventRealization.value);
    updateScopeOptions(eventLifecycle, byRealization, 'lifecycle');
    let shown = 0;
    for (const row of eventRows) {{
        row.hidden = (eventRealization.value !== '' && row.dataset.realization !== eventRealization.value) ||
            (eventLifecycle.value !== '' && row.dataset.lifecycle !== eventLifecycle.value) ||
            (eventShape.value !== '' && row.dataset.shape !== eventShape.value);
        if (!row.hidden) shown++;
    }}
    eventStatus.textContent = `${{shown.toLocaleString('en-US')}} of ${{eventRows.length.toLocaleString('en-US')}} events shown.`;
}}
updateScopeOptions(eventRealization, eventRows, 'realization');
for (const select of [eventRealization, eventLifecycle, eventShape]) select.addEventListener('change', filterEventDetails);
filterEventDetails();
document.getElementById('event-controls').hidden = false;
eventStatus.hidden = false;
const dateShape = document.getElementById('date-shape');
if (dateShape) {{
    const chart = document.getElementById('seasonal-date-distributions');
    const plots = chart.querySelectorAll('.date-distribution');
    const summaries = chart.querySelectorAll('.date-summary');
    const offsets = chart.querySelectorAll('.date-offset');
    function showDateDistribution() {{
        plots.forEach((plot, index) => {{
            const selected = index === dateShape.selectedIndex;
            plot.style.display = selected ? '' : 'none';
            summaries[index].hidden = !selected;
            offsets[index].hidden = !selected;
        }});
    }}
    dateShape.addEventListener('change', showDateDistribution);
    showDateDistribution();
    document.getElementById('date-controls').hidden = false;
}}
</script></body></html>"""


class SamplingSeasonReport:
    id = REPORT_ID
    display_name = REPORT_DISPLAY_NAME
    schema_version = REPORT_SCHEMA_VERSION
    renderer_revision = REPORT_RENDERER_REVISION

    def prepare(self, selection: ReportSelection) -> PreparedReport:
        simulation_document = parse_simulation_document(selection.simulation_file)
        simulation = simulation_document.value
        sampler_document = parse_sampler_document(
            resolve_study_path(selection.study, simulation.hydrologic_sampler.file)
        )
        sampler = sampler_document.value
        run_root = resolve_run_root(selection.study, (candidate.path for candidate in simulation.run_path_candidates))
        inventory = discover_hsx_results(run_root)
        coverage = {
            "configured_realizations": simulation.configured_realizations,
            "present_realizations": inventory.realization_count,
            "configured_lifecycles": simulation.configured_lifecycles,
            "present_lifecycles": inventory.lifecycle_count,
            "complete_lifecycles": inventory.complete_lifecycle_count,
            "hsx_files": inventory.hsx_count,
            "event_count": inventory.event_count,
        }
        if inventory.hsx_count == 0:
            raise ReportPreflightError(
                "no-hsx-results",
                "Cannot generate a Sampling Season Report because no .hsx files were found for the explicitly selected simulation",
                report_id=self.id,
                simulation=simulation.name,
                run_root=inventory.run_root,
                coverage=coverage,
            )
        records, date_findings = _build_records(inventory)
        inputs = SamplingSeasonInputs(simulation, sampler, inventory, records, date_findings, selection.study.resolve())
        lifecycle_findings = [
            finding.to_dict()
            for lifecycle in inventory.lifecycles
            for finding in lifecycle.findings
        ]
        parse_errors = sum(
            finding.severity == "error"
            for lifecycle in inventory.lifecycles
            for finding in lifecycle.findings
        )
        quality_findings = list(lifecycle_findings)
        if inventory.realization_count != simulation.configured_realizations:
            quality_findings.append(
                {
                    "severity": "warning",
                    "code": "realization-coverage-mismatch",
                    "message": (
                        f"Configured realizations: {simulation.configured_realizations}; "
                        f"present realizations: {inventory.realization_count}"
                    ),
                    "source": simulation.source.to_dict() if simulation.source else None,
                }
            )
        if inventory.lifecycle_count != simulation.configured_lifecycles:
            quality_findings.append(
                {
                    "severity": "warning",
                    "code": "lifecycle-coverage-mismatch",
                    "message": (
                        f"Configured lifecycles: {simulation.configured_lifecycles}; "
                        f"present lifecycles: {inventory.lifecycle_count}"
                    ),
                    "source": simulation.source.to_dict() if simulation.source else None,
                }
            )
        quality = {
            "is_valid": parse_errors == 0 and bool(records),
            "errors": parse_errors,
            "warnings": sum(
                item.get("severity") == "warning" for item in quality_findings
            )
            + len(date_findings),
            "information": 0,
            "findings": quality_findings,
        }
        return PreparedReport(
            report_id=self.id,
            study=selection.study.resolve(),
            simulation_name=simulation.name,
            run_root=inventory.run_root,
            sources=_sources(
                inputs, simulation_document.source.snapshot, sampler_document.source.snapshot,
            ),
            coverage=coverage,
            quality=quality,
            is_valid=bool(quality["is_valid"]),
            payload=inputs,
            limitations=(
                "Raw HSX files are fingerprinted but are not copied into this archive.",
                "Event exceedance probability is outside this report because HSX does not contain it.",
            ),
        )

    def render(self, prepared: PreparedReport, archive_metadata: Mapping[str, str] | None = None) -> str:
        if prepared.report_id != self.id:
            raise ValueError(f"Prepared report {prepared.report_id!r} does not belong to {self.id!r}")
        if not isinstance(prepared.payload, SamplingSeasonInputs):
            raise TypeError("Prepared report payload is not Sampling Season data")
        return render_sampling_season_report(prepared.payload, archive_metadata)


SAMPLING_SEASON_REPORT = SamplingSeasonReport()
