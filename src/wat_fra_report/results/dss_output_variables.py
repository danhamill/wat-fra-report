"""Normalize aggregate `Output Variable` paired-data records."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from pathlib import Path
import re
from typing import Literal

from wat_fra_report.models import DssOutputDeclaration
from wat_fra_report.results.dss_paired import PairedDataRecord
from wat_fra_report.results.dss_paths import (
    DssPathMetadataError,
    parse_aggregate_f_part,
    parse_dss_pathname,
)

FindingSeverity = Literal["error", "warning"]
_LIFECYCLE_LABEL = re.compile(r"lifecycle\s+([1-9][0-9]*)", re.IGNORECASE)


@dataclass(frozen=True)
class MissingValuePolicy:
    severity: FindingSeverity = "error"
    explanation: str | None = None

    def __post_init__(self) -> None:
        if self.severity == "warning" and not (
            self.explanation and self.explanation.strip()
        ):
            raise ValueError(
                "A documented explanation is required to downgrade missing values"
            )


@dataclass(frozen=True)
class OutputVariableFinding:
    code: str
    severity: FindingSeverity
    message: str
    output_name: str | None
    realization_index: int
    realization_number: int
    lifecycle_label: str | None = None
    lifecycle_number: int | None = None
    event_number: int | None = None


@dataclass(frozen=True)
class OutputVariableCell:
    owner_program: str
    owner_name: str
    output_name: str | None
    statistic: str | None
    data_location_name: str | None
    realization_index: int
    realization_number: int
    event_ordinate: float
    event_number: int | None
    lifecycle_label: str
    lifecycle_number: int | None
    lifecycle_position: int | None
    value: float | None
    value_units: str
    value_type: str
    declared_units: str | None
    source_dss: Path
    source_pathname: str

    @property
    def is_missing(self) -> bool:
        return self.value is None


@dataclass(frozen=True)
class OutputVariableTable:
    cells: tuple[OutputVariableCell, ...]
    findings: tuple[OutputVariableFinding, ...]
    expected_lifecycles_per_realization: int | None
    expected_events_per_lifecycle: int | None

    @property
    def missing_value_count(self) -> int:
        return sum(cell.is_missing for cell in self.cells)

    @property
    def is_complete(self) -> bool:
        return self.missing_value_count == 0 and not any(
            finding.severity == "error" for finding in self.findings
        )


def _finding(
    code: str,
    message: str,
    declaration: DssOutputDeclaration,
    realization_index: int,
    *,
    lifecycle_label: str | None = None,
    lifecycle_number: int | None = None,
    event_number: int | None = None,
    severity: FindingSeverity = "error",
) -> OutputVariableFinding:
    return OutputVariableFinding(
        code=code,
        severity=severity,
        message=message,
        output_name=declaration.name,
        realization_index=realization_index,
        realization_number=realization_index + 1,
        lifecycle_label=lifecycle_label,
        lifecycle_number=lifecycle_number,
        event_number=event_number,
    )


def _configured_dimensions(
    declaration: DssOutputDeclaration,
    realization_index: int,
    configured_realizations: int,
    configured_lifecycles: int,
    years_in_realization: int,
) -> tuple[int | None, int | None, list[OutputVariableFinding]]:
    findings: list[OutputVariableFinding] = []
    lifecycles_per_realization: int | None = None
    events_per_lifecycle: int | None = None

    if configured_realizations <= 0:
        raise ValueError("Configured realization count must be positive")
    if not 0 <= realization_index < configured_realizations:
        raise ValueError(
            f"Realization index {realization_index} is outside configured range "
            f"0..{configured_realizations - 1}"
        )

    lifecycles_per_realization, lifecycle_remainder = divmod(
        configured_lifecycles,
        configured_realizations,
    )
    if lifecycle_remainder or lifecycles_per_realization <= 0:
        findings.append(
            _finding(
                "output-variable-lifecycle-ratio-invalid",
                "Configured lifecycles do not divide evenly into positive "
                "lifecycles per realization; native table dimensions were preserved",
                declaration,
                realization_index,
            )
        )
        lifecycles_per_realization = None
    else:
        events_per_lifecycle, event_remainder = divmod(
            years_in_realization,
            lifecycles_per_realization,
        )
        if event_remainder or events_per_lifecycle <= 0:
            findings.append(
                _finding(
                    "output-variable-event-ratio-invalid",
                    "Years in realization do not divide evenly into positive events "
                    "per lifecycle; native event ordinates were preserved",
                    declaration,
                    realization_index,
                )
            )
            events_per_lifecycle = None

    return lifecycles_per_realization, events_per_lifecycle, findings


def _event_numbers(
    record: PairedDataRecord,
    declaration: DssOutputDeclaration,
    realization_index: int,
) -> tuple[tuple[int | None, ...], list[OutputVariableFinding]]:
    numbers: list[int | None] = []
    findings: list[OutputVariableFinding] = []
    for ordinate in record.ordinates:
        if isfinite(ordinate) and ordinate > 0 and ordinate.is_integer():
            numbers.append(int(ordinate))
        else:
            numbers.append(None)
            findings.append(
                _finding(
                    "output-variable-event-ordinate-invalid",
                    f"Event ordinate must be a positive integer, found {ordinate!r}",
                    declaration,
                    realization_index,
                )
            )

    valid_numbers = tuple(number for number in numbers if number is not None)
    if len(set(valid_numbers)) != len(valid_numbers):
        findings.append(
            _finding(
                "output-variable-event-ordinate-duplicate",
                "Event ordinates contain duplicate event numbers",
                declaration,
                realization_index,
            )
        )
    if all(number is not None for number in numbers) and any(
        current <= previous
        for previous, current in zip(valid_numbers, valid_numbers[1:], strict=False)
    ):
        findings.append(
            _finding(
                "output-variable-event-order-invalid",
                "Event ordinates are not strictly ascending",
                declaration,
                realization_index,
            )
        )
    return tuple(numbers), findings


def _lifecycle_metadata(
    record: PairedDataRecord,
    declaration: DssOutputDeclaration,
    realization_index: int,
    lifecycles_per_realization: int | None,
) -> tuple[
    tuple[tuple[int | None, int | None], ...],
    list[OutputVariableFinding],
]:
    findings: list[OutputVariableFinding] = []
    folded_labels = tuple(label.casefold() for label in record.labels)
    if len(set(folded_labels)) != len(folded_labels):
        findings.append(
            _finding(
                "output-variable-lifecycle-label-duplicate",
                "Lifecycle curve labels are not unique",
                declaration,
                realization_index,
            )
        )

    metadata: list[tuple[int | None, int | None]] = []
    for curve_index, label in enumerate(record.labels):
        match = _LIFECYCLE_LABEL.fullmatch(label.strip())
        if match is None:
            metadata.append((None, None))
            findings.append(
                _finding(
                    "output-variable-lifecycle-label-invalid",
                    f"Could not parse global lifecycle number from {label!r}",
                    declaration,
                    realization_index,
                    lifecycle_label=label,
                )
            )
            continue

        lifecycle_number = int(match.group(1))
        lifecycle_position: int | None = None
        if lifecycles_per_realization is not None:
            expected_number = realization_index * lifecycles_per_realization + curve_index + 1
            if lifecycle_number == expected_number:
                lifecycle_position = curve_index + 1
            else:
                findings.append(
                    _finding(
                        "output-variable-lifecycle-label-mismatch",
                        f"Lifecycle label {label!r} identifies {lifecycle_number}, "
                        f"expected global lifecycle {expected_number} for this column",
                        declaration,
                        realization_index,
                        lifecycle_label=label,
                        lifecycle_number=lifecycle_number,
                    )
                )
        metadata.append((lifecycle_number, lifecycle_position))

    return tuple(metadata), findings


def normalize_output_variable_record(
    declaration: DssOutputDeclaration,
    record: PairedDataRecord,
    *,
    source_dss: Path,
    realization_index: int,
    configured_realizations: int,
    configured_lifecycles: int,
    years_in_realization: int,
    missing_value_policy: MissingValuePolicy | None = None,
) -> OutputVariableTable:
    """Normalize one event-by-lifecycle record while preserving invalid native data."""
    pathname = parse_dss_pathname(record.pathname)
    if pathname.d.casefold() != "output variable":
        raise DssPathMetadataError(
            "dss-path-purpose-invalid",
            "Expected an 'Output Variable' D-part, "
            f"found {pathname.d!r}",
        )
    policy = missing_value_policy or MissingValuePolicy()
    lifecycles_per_realization, events_per_lifecycle, findings = _configured_dimensions(
        declaration,
        realization_index,
        configured_realizations,
        configured_lifecycles,
        years_in_realization,
    )
    record_f_part = parse_aggregate_f_part(pathname.f)
    if record_f_part.realization_index != realization_index:
        raise DssPathMetadataError(
            "dss-realization-index-mismatch",
            "Output Variable pathname realization index "
            f"{record_f_part.realization_index} does not match requested index "
            f"{realization_index}",
        )

    if (
        lifecycles_per_realization is not None
        and record.curve_count != lifecycles_per_realization
    ):
        findings.append(
            _finding(
                "output-variable-lifecycle-count-mismatch",
                f"Paired table has {record.curve_count} lifecycle columns; "
                f"configured metadata expects {lifecycles_per_realization}",
                declaration,
                realization_index,
            )
        )
    if events_per_lifecycle is not None and record.ordinate_count != events_per_lifecycle:
        findings.append(
            _finding(
                "output-variable-event-count-mismatch",
                f"Paired table has {record.ordinate_count} event rows; "
                f"configured metadata expects {events_per_lifecycle}",
                declaration,
                realization_index,
            )
        )

    event_numbers, event_findings = _event_numbers(
        record,
        declaration,
        realization_index,
    )
    lifecycle_metadata, lifecycle_findings = _lifecycle_metadata(
        record,
        declaration,
        realization_index,
        lifecycles_per_realization,
    )
    findings.extend(event_findings)
    findings.extend(lifecycle_findings)

    cells: list[OutputVariableCell] = []
    output_display = declaration.name or pathname.e
    for event_index, (ordinate, event_number) in enumerate(
        zip(record.ordinates, event_numbers, strict=True)
    ):
        for curve_index, label in enumerate(record.labels):
            lifecycle_number, lifecycle_position = lifecycle_metadata[curve_index]
            value = record.values[event_index][curve_index]
            cell = OutputVariableCell(
                owner_program=declaration.owner_program,
                owner_name=declaration.owner_name,
                output_name=declaration.name,
                statistic=declaration.statistic,
                data_location_name=declaration.data_location_name,
                realization_index=realization_index,
                realization_number=realization_index + 1,
                event_ordinate=ordinate,
                event_number=event_number,
                lifecycle_label=label,
                lifecycle_number=lifecycle_number,
                lifecycle_position=lifecycle_position,
                value=value,
                value_units=record.dependent_units,
                value_type=record.dependent_type,
                declared_units=declaration.units,
                source_dss=source_dss,
                source_pathname=record.pathname,
            )
            cells.append(cell)
            if value is None:
                event_display = event_number if event_number is not None else repr(ordinate)
                explanation = (
                    f" Documented condition: {policy.explanation.strip()}."
                    if policy.explanation
                    else ""
                )
                findings.append(
                    _finding(
                        "output-variable-value-missing",
                        f"Output {output_display!r}, realization {realization_index + 1}, "
                        f"lifecycle {label!r}, event {event_display} contains HEC-DSS "
                        "no-data; the realization is incomplete. Rerun realization "
                        f"{realization_index + 1} to obtain complete output.{explanation}",
                        declaration,
                        realization_index,
                        lifecycle_label=label,
                        lifecycle_number=lifecycle_number,
                        event_number=event_number,
                        severity=policy.severity,
                    )
                )
            elif not isfinite(value):
                findings.append(
                    _finding(
                        "output-variable-value-nonfinite",
                        f"Output {output_display!r}, realization {realization_index + 1}, "
                        f"lifecycle {label!r}, event {event_number!r} has non-finite "
                        f"value {value!r}",
                        declaration,
                        realization_index,
                        lifecycle_label=label,
                        lifecycle_number=lifecycle_number,
                        event_number=event_number,
                    )
                )

    return OutputVariableTable(
        cells=tuple(cells),
        findings=tuple(findings),
        expected_lifecycles_per_realization=lifecycles_per_realization,
        expected_events_per_lifecycle=events_per_lifecycle,
    )
