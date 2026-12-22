"""Independent report definitions and shared report contracts."""

from wat_fra_report.reports.base import (
    PreparedReport,
    ReportDefinition,
    ReportPreflightError,
    ReportSelection,
    ReportSource,
)
from wat_fra_report.reports.hydrologic_sampler_statistics import (
    HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
    render_hydrologic_sampler_statistics_report,
)
from wat_fra_report.reports.output_variable import (
    OUTPUT_VARIABLE_REPORT,
    render_output_variable_report,
)
from wat_fra_report.reports.registry import get_report_definition, report_definitions
from wat_fra_report.reports.sampling_season import SAMPLING_SEASON_REPORT

__all__ = [
    "HYDROLOGIC_SAMPLER_STATISTICS_REPORT",
    "OUTPUT_VARIABLE_REPORT",
    "PreparedReport",
    "ReportDefinition",
    "ReportPreflightError",
    "ReportSelection",
    "ReportSource",
    "SAMPLING_SEASON_REPORT",
    "get_report_definition",
    "render_hydrologic_sampler_statistics_report",
    "render_output_variable_report",
    "report_definitions",
]
