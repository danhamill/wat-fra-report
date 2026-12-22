"""Result parsers, discovery, and shared run-root resolution."""

from wat_fra_report.results.hsr import (
    HsrParseError,
    discover_results,
    parse_hsr,
    parse_hsr_document,
)
from wat_fra_report.results.hsx import (
    HsxParseError,
    discover_hsx_results,
    parse_hsx,
    parse_hsx_document,
)
from wat_fra_report.results.run_root import RunRootResolutionError, resolve_run_root

__all__ = [
    "HsrParseError",
    "HsxParseError",
    "RunRootResolutionError",
    "discover_hsx_results",
    "discover_results",
    "parse_hsr",
    "parse_hsr_document",
    "parse_hsx",
    "parse_hsx_document",
    "resolve_run_root",
]
