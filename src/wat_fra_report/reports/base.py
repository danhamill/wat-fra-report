"""Shared contracts for independently prepared report types."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Protocol

from wat_fra_report.source import SourceSnapshot


@dataclass(frozen=True)
class ReportSelection:
    """The explicitly selected study and simulation source."""

    study: Path
    simulation_file: Path


@dataclass(frozen=True)
class ReportSource:
    """Evidence captured during preparation; no snapshot means no file was consumed."""

    path: Path
    role: str
    logical_path: str
    archived_path: str | None = None
    snapshot: SourceSnapshot | None = field(kw_only=True)


@dataclass(frozen=True)
class PreparedReport:
    """Validated, report-specific inputs ready for rendering and archiving."""

    report_id: str
    study: Path
    simulation_name: str
    run_root: Path
    sources: tuple[ReportSource, ...]
    coverage: Mapping[str, Any]
    quality: Mapping[str, Any]
    is_valid: bool
    payload: object
    limitations: tuple[str, ...] = ()


class ReportPreflightError(Exception):
    """A structured report readiness failure raised before output is created."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        report_id: str,
        simulation: str,
        run_root: Path,
        coverage: Mapping[str, Any],
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.report_id = report_id
        self.simulation = simulation
        self.run_root = run_root
        self.coverage = coverage

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_type": self.report_id,
            "simulation": self.simulation,
            "run_root": str(self.run_root),
            "report_generated": False,
            "coverage": dict(self.coverage),
            "error": {"code": self.code, "message": self.message},
        }


class ReportDefinition(Protocol):
    """Implementation contract for one independently versioned report type."""

    @property
    def id(self) -> str: ...

    @property
    def display_name(self) -> str: ...

    @property
    def schema_version(self) -> int: ...

    @property
    def renderer_revision(self) -> int: ...

    def prepare(self, selection: ReportSelection) -> PreparedReport:
        """Resolve inputs and fail preflight before creating output."""
        ...

    def render(
        self,
        prepared: PreparedReport,
        archive_metadata: Mapping[str, str] | None = None,
    ) -> str:
        """Render a prepared report as self-contained HTML."""
        ...
