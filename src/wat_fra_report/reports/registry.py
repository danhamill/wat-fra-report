"""Explicit registry of supported report definitions."""

from __future__ import annotations

from wat_fra_report.reports.base import ReportDefinition
from wat_fra_report.reports.hydrologic_sampler_statistics import (
    HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
)
from wat_fra_report.reports.output_variable import OUTPUT_VARIABLE_REPORT
from wat_fra_report.reports.sampling_season import SAMPLING_SEASON_REPORT


_REPORTS: dict[str, ReportDefinition] = {
    OUTPUT_VARIABLE_REPORT.id: OUTPUT_VARIABLE_REPORT,
    HYDROLOGIC_SAMPLER_STATISTICS_REPORT.id: HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
    SAMPLING_SEASON_REPORT.id: SAMPLING_SEASON_REPORT,
}


def get_report_definition(report_id: str) -> ReportDefinition:
    """Return a registered report definition by stable identifier."""
    try:
        return _REPORTS[report_id]
    except KeyError as error:
        raise ValueError(f"Unknown report type: {report_id}") from error


def report_definitions() -> tuple[ReportDefinition, ...]:
    """Return registered report definitions in stable identifier order."""
    return tuple(_REPORTS[report_id] for report_id in sorted(_REPORTS))
