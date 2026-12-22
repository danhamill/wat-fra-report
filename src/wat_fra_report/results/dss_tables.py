"""Build separate pandas tables for aggregate DSS paired-data result families."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import pandas as pd

from wat_fra_report.models import DssOutputDeclaration, SimulationConfig
from wat_fra_report.results.dss_output_variables import (
    MissingValuePolicy,
    OutputVariableFinding,
    normalize_output_variable_record,
)
from wat_fra_report.results.dss_paired import (
    DssFileState,
    PairedDataReadResult,
    PairedDataRecord,
)
from wat_fra_report.results.dss_paths import (
    DssPathMetadataError,
    derive_frequency_bound_pathnames,
    derive_frequency_thin_pathname,
    generate_output_variable_pathnames,
    generate_realization_pathnames,
    parse_dss_pathname,
)

DssResultFamily = Literal["frequency", "output_variable"]
DssFindingSeverity = Literal["error", "warning"]
FrequencyScope = Literal["frequency", "frequency_thin", "frequency_05", "frequency_95"]
_FREQUENCY_D_PARTS: dict[FrequencyScope, str] = {
    "frequency": "Frequency", "frequency_thin": "Frequency Thin",
    "frequency_05": "Frequency 05", "frequency_95": "Frequency 95",
}

FREQUENCY_POINT_COLUMNS = (
    "simulation",
    "owner_program",
    "owner_name",
    "output_name",
    "statistic",
    "data_location_name",
    "declared_units",
    "record_scope",
    "realization_index",
    "realization_number",
    "curve_index",
    "curve_label",
    "probability",
    "value",
    "is_missing",
    "declared_x_parameter",
    "declared_x_units",
    "declared_y_parameter",
    "declared_y_units",
    "declared_y_type",
    "dss_independent_units",
    "dss_independent_type",
    "dss_dependent_units",
    "dss_dependent_type",
    "source_dss",
    "source_pathname",
)

OUTPUT_VARIABLE_CELL_COLUMNS = (
    "simulation",
    "owner_program",
    "owner_name",
    "output_name",
    "statistic",
    "data_location_name",
    "declared_units",
    "realization_index",
    "realization_number",
    "event_ordinate",
    "event_number",
    "lifecycle_label",
    "lifecycle_number",
    "lifecycle_position",
    "value",
    "is_missing",
    "declared_x_parameter",
    "declared_x_units",
    "declared_y_parameter",
    "declared_y_units",
    "declared_y_type",
    "dss_independent_units",
    "dss_independent_type",
    "dss_dependent_units",
    "dss_dependent_type",
    "source_dss",
    "source_pathname",
)

_FREQUENCY_DTYPES = {
    "simulation": "string",
    "owner_program": "string",
    "owner_name": "string",
    "output_name": "string",
    "statistic": "string",
    "data_location_name": "string",
    "declared_units": "string",
    "record_scope": "string",
    "realization_index": "Int64",
    "realization_number": "Int64",
    "curve_index": "Int64",
    "curve_label": "string",
    "probability": "Float64",
    "value": "Float64",
    "is_missing": "boolean",
    "declared_x_parameter": "string",
    "declared_x_units": "string",
    "declared_y_parameter": "string",
    "declared_y_units": "string",
    "declared_y_type": "string",
    "dss_independent_units": "string",
    "dss_independent_type": "string",
    "dss_dependent_units": "string",
    "dss_dependent_type": "string",
    "source_dss": "string",
    "source_pathname": "string",
}

_OUTPUT_VARIABLE_DTYPES = {
    "simulation": "string",
    "owner_program": "string",
    "owner_name": "string",
    "output_name": "string",
    "statistic": "string",
    "data_location_name": "string",
    "declared_units": "string",
    "realization_index": "Int64",
    "realization_number": "Int64",
    "event_ordinate": "Float64",
    "event_number": "Int64",
    "lifecycle_label": "string",
    "lifecycle_number": "Int64",
    "lifecycle_position": "Int64",
    "value": "Float64",
    "is_missing": "boolean",
    "declared_x_parameter": "string",
    "declared_x_units": "string",
    "declared_y_parameter": "string",
    "declared_y_units": "string",
    "declared_y_type": "string",
    "dss_independent_units": "string",
    "dss_independent_type": "string",
    "dss_dependent_units": "string",
    "dss_dependent_type": "string",
    "source_dss": "string",
    "source_pathname": "string",
}


@dataclass(frozen=True)
class DssTableFinding:
    family: DssResultFamily
    code: str
    severity: DssFindingSeverity
    message: str
    owner_program: str | None = None
    owner_name: str | None = None
    output_name: str | None = None
    realization_index: int | None = None
    realization_number: int | None = None
    lifecycle_label: str | None = None
    lifecycle_number: int | None = None
    event_number: int | None = None
    source_pathname: str | None = None


@dataclass(frozen=True)
class DssFamilyCoverage:
    family: DssResultFamily
    declared_outputs: int
    invalid_declarations: int
    expected_records: int
    present_records: int
    missing_records: int
    invalid_records: int
    incomplete_records: int
    row_count: int

    @property
    def is_complete(self) -> bool:
        return (
            self.invalid_declarations == 0
            and self.missing_records == 0
            and self.invalid_records == 0
            and self.incomplete_records == 0
            and self.present_records == self.expected_records
        )


@dataclass
class DssResultTables:
    source: Path
    source_state: DssFileState
    frequency_points: pd.DataFrame
    output_variable_cells: pd.DataFrame
    frequency_coverage: DssFamilyCoverage
    output_variable_coverage: DssFamilyCoverage
    findings: tuple[DssTableFinding, ...]


@dataclass
class _CoverageCounter:
    declared_outputs: int = 0
    invalid_declarations: int = 0
    expected_records: int = 0
    present_records: int = 0
    missing_records: int = 0
    invalid_records: int = 0
    incomplete_records: int = 0

    def freeze(self, family: DssResultFamily, row_count: int) -> DssFamilyCoverage:
        return DssFamilyCoverage(
            family=family,
            declared_outputs=self.declared_outputs,
            invalid_declarations=self.invalid_declarations,
            expected_records=self.expected_records,
            present_records=self.present_records,
            missing_records=self.missing_records,
            invalid_records=self.invalid_records,
            incomplete_records=self.incomplete_records,
            row_count=row_count,
        )


def _new_columns(names: tuple[str, ...]) -> dict[str, list[Any]]:
    return {name: [] for name in names}


def _append_row(columns: dict[str, list[Any]], row: dict[str, Any]) -> None:
    for name in columns:
        columns[name].append(row.get(name))


def _frame(columns: dict[str, list[Any]], dtypes: dict[str, str]) -> pd.DataFrame:
    return pd.DataFrame(columns).astype(dtypes)


def _finding(
    family: DssResultFamily,
    code: str,
    severity: DssFindingSeverity,
    message: str,
    declaration: DssOutputDeclaration | None = None,
    *,
    realization_index: int | None = None,
    lifecycle_label: str | None = None,
    lifecycle_number: int | None = None,
    event_number: int | None = None,
    source_pathname: str | None = None,
) -> DssTableFinding:
    return DssTableFinding(
        family=family,
        code=code,
        severity=severity,
        message=message,
        owner_program=declaration.owner_program if declaration else None,
        owner_name=declaration.owner_name if declaration else None,
        output_name=declaration.name if declaration else None,
        realization_index=realization_index,
        realization_number=(realization_index + 1 if realization_index is not None else None),
        lifecycle_label=lifecycle_label,
        lifecycle_number=lifecycle_number,
        event_number=event_number,
        source_pathname=source_pathname,
    )


def _source_matches_metadata(source: Path, metadata_path: str) -> bool:
    metadata_parts = PurePosixPath(metadata_path.strip().replace("\\", "/")).parts
    if not metadata_parts:
        return False
    source_parts = source.resolve().parts
    if len(metadata_parts) > len(source_parts):
        return False
    return tuple(part.casefold() for part in source_parts[-len(metadata_parts) :]) == tuple(
        part.casefold() for part in metadata_parts
    )


def _validate_declaration_source(
    family: DssResultFamily,
    declaration: DssOutputDeclaration,
    source: Path,
    findings: list[DssTableFinding],
) -> bool:
    if declaration.dss_file is None:
        findings.append(
            _finding(
                family,
                "dss-declaration-file-missing",
                "error",
                "DSS output declaration does not contain pdcFileName",
                declaration,
            )
        )
        return True
    if not _source_matches_metadata(source, declaration.dss_file):
        findings.append(
            _finding(
                family,
                "dss-source-file-mismatch",
                "warning",
                f"Read source {source} does not match declared DSS file "
                f"{declaration.dss_file!r}",
                declaration,
            )
        )
    return False


def _metadata_findings(
    family: DssResultFamily,
    declaration: DssOutputDeclaration,
    record: PairedDataRecord,
    realization_index: int | None,
) -> list[DssTableFinding]:
    comparisons = (
        ("X units", declaration.x_units, record.independent_units),
        ("Y units", declaration.y_units, record.dependent_units),
        ("Y type", declaration.y_type, record.dependent_type),
    )
    findings: list[DssTableFinding] = []
    for field_name, declared, actual in comparisons:
        if declared is None or declared.casefold() == actual.casefold():
            continue
        findings.append(
            _finding(
                family,
                "dss-record-metadata-mismatch",
                "warning",
                f"{field_name} metadata differs for {record.pathname}: "
                f"declared={declared!r}, DSS={actual!r}",
                declaration,
                realization_index=realization_index,
                source_pathname=record.pathname,
            )
        )
    return findings


def _declaration_values(declaration: DssOutputDeclaration) -> dict[str, str | None]:
    return {
        "owner_program": declaration.owner_program,
        "owner_name": declaration.owner_name,
        "output_name": declaration.name,
        "statistic": declaration.statistic,
        "data_location_name": declaration.data_location_name,
        "declared_units": declaration.units,
        "declared_x_parameter": declaration.x_parameter,
        "declared_x_units": declaration.x_units,
        "declared_y_parameter": declaration.y_parameter,
        "declared_y_units": declaration.y_units,
        "declared_y_type": declaration.y_type,
    }


def _record_values(record: PairedDataRecord, source: Path) -> dict[str, str]:
    return {
        "dss_independent_units": record.independent_units,
        "dss_independent_type": record.independent_type,
        "dss_dependent_units": record.dependent_units,
        "dss_dependent_type": record.dependent_type,
        "source_dss": str(source),
        "source_pathname": record.pathname,
    }


def _is_strictly_ordered(values: tuple[float, ...]) -> bool:
    if len(values) < 2:
        return True
    return all(left < right for left, right in zip(values, values[1:], strict=False)) or all(
        left > right for left, right in zip(values, values[1:], strict=False)
    )


def _normalize_frequency_record(
    simulation: SimulationConfig,
    declaration: DssOutputDeclaration,
    record: PairedDataRecord,
    source: Path,
    scope: FrequencyScope,
    realization_index: int | None,
    columns: dict[str, list[Any]],
    findings: list[DssTableFinding],
) -> tuple[bool, bool]:
    pathname = parse_dss_pathname(record.pathname)
    expected_d_part = _FREQUENCY_D_PARTS[scope]
    invalid = False
    incomplete = False
    if pathname.d.casefold() != expected_d_part.casefold():
        findings.append(
            _finding(
                "frequency",
                "dss-path-purpose-invalid",
                "error",
                f"Expected D-part {expected_d_part!r}, found {pathname.d!r}",
                declaration,
                realization_index=realization_index,
                source_pathname=record.pathname,
            )
        )
        invalid = True

    probabilities = record.ordinates
    if any(not isfinite(value) or not 0.0 <= value <= 1.0 for value in probabilities):
        findings.append(
            _finding(
                "frequency",
                "frequency-probability-invalid",
                "error",
                f"Frequency probabilities must be finite and bounded by 0 and 1: "
                f"{record.pathname}",
                declaration,
                realization_index=realization_index,
                source_pathname=record.pathname,
            )
        )
        invalid = True
    if not _is_strictly_ordered(probabilities):
        findings.append(
            _finding(
                "frequency",
                "frequency-probability-order-invalid",
                "error",
                f"Frequency probabilities are not strictly ordered: {record.pathname}",
                declaration,
                realization_index=realization_index,
                source_pathname=record.pathname,
            )
        )
        invalid = True

    missing_count = record.missing_value_count
    if missing_count:
        one_missing_bound_endpoint = (
            scope in ("frequency_05", "frequency_95")
            and missing_count == 1
            and len(probabilities) >= 3
            and (None in record.values[0] or None in record.values[-1])
        )
        findings.append(
            _finding(
                "frequency",
                "frequency-value-missing",
                "warning" if one_missing_bound_endpoint else "error",
                f"Frequency record contains {missing_count} HEC-DSS "
                f"no-data {'value' if missing_count == 1 else 'values'}: {record.pathname}",
                declaration,
                realization_index=realization_index,
                source_pathname=record.pathname,
            )
        )
        incomplete = True
    if any(
        value is not None and not isfinite(value)
        for row in record.values
        for value in row
    ):
        findings.append(
            _finding(
                "frequency",
                "frequency-value-nonfinite",
                "error",
                f"Frequency record contains non-finite result values: {record.pathname}",
                declaration,
                realization_index=realization_index,
                source_pathname=record.pathname,
            )
        )
        invalid = True
        incomplete = True

    findings.extend(
        _metadata_findings("frequency", declaration, record, realization_index)
    )
    declaration_values = _declaration_values(declaration)
    record_values = _record_values(record, source)
    for ordinate_index, probability in enumerate(probabilities):
        for curve_index, curve_label in enumerate(record.labels):
            value = record.values[ordinate_index][curve_index]
            _append_row(
                columns,
                {
                    "simulation": simulation.name,
                    **declaration_values,
                    "record_scope": scope,
                    "realization_index": realization_index,
                    "realization_number": (
                        realization_index + 1 if realization_index is not None else None
                    ),
                    "curve_index": curve_index,
                    "curve_label": curve_label,
                    "probability": probability,
                    "value": value,
                    "is_missing": value is None,
                    **record_values,
                },
            )
    return invalid, incomplete


def _translate_output_finding(
    finding: OutputVariableFinding,
    declaration: DssOutputDeclaration,
    source_pathname: str,
) -> DssTableFinding:
    return _finding(
        "output_variable",
        finding.code,
        finding.severity,
        finding.message,
        declaration,
        realization_index=finding.realization_index,
        lifecycle_label=finding.lifecycle_label,
        lifecycle_number=finding.lifecycle_number,
        event_number=finding.event_number,
        source_pathname=source_pathname,
    )


def _frequency_table(
    simulation: SimulationConfig,
    records_by_path: dict[str, PairedDataRecord],
    source: Path,
) -> tuple[pd.DataFrame, DssFamilyCoverage, list[DssTableFinding]]:
    columns = _new_columns(FREQUENCY_POINT_COLUMNS)
    findings: list[DssTableFinding] = []
    coverage = _CoverageCounter(declared_outputs=len(simulation.frequency_outputs))
    claimed_paths: set[str] = set()

    for declaration in simulation.frequency_outputs:
        declaration_invalid = _validate_declaration_source(
            "frequency", declaration, source, findings
        )
        if declaration.dss_path is None:
            declaration_invalid = True
            findings.append(
                _finding(
                    "frequency",
                    "dss-declaration-path-missing",
                    "error",
                    "Frequency declaration does not contain pdcDSSPath",
                    declaration,
                )
            )
            coverage.invalid_declarations += int(declaration_invalid)
            continue
        try:
            realization_paths = generate_realization_pathnames(
                declaration.dss_path,
                simulation.configured_realizations,
                simulation.f_part,
            )
            thin_path = derive_frequency_thin_pathname(declaration.dss_path, simulation.f_part)
            lower_path, upper_path = derive_frequency_bound_pathnames(thin_path)
        except DssPathMetadataError as error:
            coverage.invalid_declarations += 1
            findings.append(
                _finding(
                    "frequency",
                    error.code,
                    "error",
                    str(error),
                    declaration,
                    source_pathname=declaration.dss_path,
                )
            )
            continue

        specs: list[
            tuple[str, FrequencyScope, int | None]
        ] = [
            (item.dss_path, "frequency", item.realization_index)
            for item in realization_paths
        ]
        specs.append((str(thin_path), "frequency_thin", None))
        if str(lower_path).casefold() in records_by_path:
            specs.append((str(lower_path), "frequency_05", None))
        if str(upper_path).casefold() in records_by_path:
            specs.append((str(upper_path), "frequency_95", None))
        coverage.expected_records += len(specs)
        for expected_path, scope, realization_index in specs:
            folded_path = expected_path.casefold()
            if folded_path in claimed_paths:
                findings.append(
                    _finding(
                        "frequency",
                        "dss-path-duplicate",
                        "error",
                        f"Multiple frequency declarations resolve to {expected_path}",
                        declaration,
                        realization_index=realization_index,
                        source_pathname=expected_path,
                    )
                )
                declaration_invalid = True
                continue
            claimed_paths.add(folded_path)
            record = records_by_path.get(folded_path)
            if record is None:
                coverage.missing_records += 1
                findings.append(
                    _finding(
                        "frequency",
                        "dss-record-missing",
                        "error",
                        f"Expected frequency record was not supplied: {expected_path}",
                        declaration,
                        realization_index=realization_index,
                        source_pathname=expected_path,
                    )
                )
                continue
            coverage.present_records += 1
            try:
                invalid, incomplete = _normalize_frequency_record(
                    simulation,
                    declaration,
                    record,
                    source,
                    scope,
                    realization_index,
                    columns,
                    findings,
                )
            except DssPathMetadataError as error:
                invalid = True
                incomplete = False
                findings.append(
                    _finding(
                        "frequency",
                        error.code,
                        "error",
                        str(error),
                        declaration,
                        realization_index=realization_index,
                        source_pathname=record.pathname,
                    )
                )
            coverage.invalid_records += int(invalid)
            coverage.incomplete_records += int(incomplete)
        coverage.invalid_declarations += int(declaration_invalid)

    frame = _frame(columns, _FREQUENCY_DTYPES)
    return frame, coverage.freeze("frequency", len(frame)), findings


def _output_variable_table(
    simulation: SimulationConfig,
    records_by_path: dict[str, PairedDataRecord],
    source: Path,
    missing_value_policy: MissingValuePolicy | None,
) -> tuple[pd.DataFrame, DssFamilyCoverage, list[DssTableFinding]]:
    columns = _new_columns(OUTPUT_VARIABLE_CELL_COLUMNS)
    findings: list[DssTableFinding] = []
    coverage = _CoverageCounter(declared_outputs=len(simulation.output_variables))
    claimed_paths: set[str] = set()

    for declaration in simulation.output_variables:
        declaration_invalid = _validate_declaration_source(
            "output_variable", declaration, source, findings
        )
        if declaration.dss_path is None:
            declaration_invalid = True
            findings.append(
                _finding(
                    "output_variable",
                    "dss-declaration-path-missing",
                    "error",
                    "Output Variable declaration does not contain pdcDSSPath",
                    declaration,
                )
            )
            coverage.invalid_declarations += int(declaration_invalid)
            continue
        try:
            realization_paths = generate_output_variable_pathnames(
                declaration.dss_path,
                simulation.configured_realizations,
                simulation.f_part,
            )
        except DssPathMetadataError as error:
            coverage.invalid_declarations += 1
            findings.append(
                _finding(
                    "output_variable",
                    error.code,
                    "error",
                    str(error),
                    declaration,
                    source_pathname=declaration.dss_path,
                )
            )
            continue

        coverage.expected_records += len(realization_paths)
        for expected in realization_paths:
            folded_path = expected.dss_path.casefold()
            if folded_path in claimed_paths:
                findings.append(
                    _finding(
                        "output_variable",
                        "dss-path-duplicate",
                        "error",
                        f"Multiple Output Variable declarations resolve to "
                        f"{expected.dss_path}",
                        declaration,
                        realization_index=expected.realization_index,
                        source_pathname=expected.dss_path,
                    )
                )
                declaration_invalid = True
                continue
            claimed_paths.add(folded_path)
            record = records_by_path.get(folded_path)
            if record is None:
                coverage.missing_records += 1
                findings.append(
                    _finding(
                        "output_variable",
                        "dss-record-missing",
                        "error",
                        f"Expected Output Variable record was not supplied: "
                        f"{expected.dss_path}",
                        declaration,
                        realization_index=expected.realization_index,
                        source_pathname=expected.dss_path,
                    )
                )
                continue

            coverage.present_records += 1
            try:
                normalized = normalize_output_variable_record(
                    declaration,
                    record,
                    source_dss=source,
                    realization_index=expected.realization_index,
                    configured_realizations=simulation.configured_realizations,
                    configured_lifecycles=simulation.configured_lifecycles,
                    years_in_realization=simulation.years_in_realization,
                    missing_value_policy=missing_value_policy,
                )
            except DssPathMetadataError as error:
                coverage.invalid_records += 1
                findings.append(
                    _finding(
                        "output_variable",
                        error.code,
                        "error",
                        str(error),
                        declaration,
                        realization_index=expected.realization_index,
                        source_pathname=record.pathname,
                    )
                )
                continue

            translated = tuple(
                _translate_output_finding(item, declaration, record.pathname)
                for item in normalized.findings
            )
            findings.extend(translated)
            structural_errors = tuple(
                item
                for item in translated
                if item.severity == "error"
                and item.code != "output-variable-value-missing"
            )
            coverage.invalid_records += int(bool(structural_errors))
            coverage.incomplete_records += int(normalized.missing_value_count > 0)
            findings.extend(
                _metadata_findings(
                    "output_variable",
                    declaration,
                    record,
                    expected.realization_index,
                )
            )

            declaration_values = _declaration_values(declaration)
            record_values = _record_values(record, source)
            for cell in normalized.cells:
                _append_row(
                    columns,
                    {
                        "simulation": simulation.name,
                        **declaration_values,
                        "realization_index": cell.realization_index,
                        "realization_number": cell.realization_number,
                        "event_ordinate": cell.event_ordinate,
                        "event_number": cell.event_number,
                        "lifecycle_label": cell.lifecycle_label,
                        "lifecycle_number": cell.lifecycle_number,
                        "lifecycle_position": cell.lifecycle_position,
                        "value": cell.value,
                        "is_missing": cell.is_missing,
                        **record_values,
                    },
                )
        coverage.invalid_declarations += int(declaration_invalid)

    frame = _frame(columns, _OUTPUT_VARIABLE_DTYPES)
    duplicate_key = (
        "owner_program",
        "owner_name",
        "output_name",
        "realization_index",
        "lifecycle_label",
        "event_ordinate",
    )
    duplicate_count = int(frame.duplicated(subset=list(duplicate_key), keep=False).sum())
    if duplicate_count:
        findings.append(
            _finding(
                "output_variable",
                "output-variable-cell-duplicate",
                "error",
                f"Output Variable table contains {duplicate_count} rows with duplicate "
                "output/realization/lifecycle/event coordinates",
            )
        )
    return frame, coverage.freeze("output_variable", len(frame)), findings


def build_dss_result_tables(
    simulation: SimulationConfig,
    read_result: PairedDataReadResult,
    *,
    missing_value_policy: MissingValuePolicy | None = None,
) -> DssResultTables:
    """Build independent frequency-point and output-variable-cell DataFrames."""
    records_by_path = {
        record.pathname.casefold(): record for record in read_result.records
    }
    if len(records_by_path) != len(read_result.records):
        raise ValueError("Paired-data read result contains duplicate DSS pathnames")

    frequency, frequency_coverage, frequency_findings = _frequency_table(
        simulation,
        records_by_path,
        read_result.source,
    )
    output_variables, output_coverage, output_findings = _output_variable_table(
        simulation,
        records_by_path,
        read_result.source,
        missing_value_policy,
    )
    return DssResultTables(
        source=read_result.source,
        source_state=read_result.source_state,
        frequency_points=frequency,
        output_variable_cells=output_variables,
        frequency_coverage=frequency_coverage,
        output_variable_coverage=output_coverage,
        findings=tuple((*frequency_findings, *output_findings)),
    )
