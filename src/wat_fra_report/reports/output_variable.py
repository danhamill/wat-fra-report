"""Self-contained Output Variable Report generation from aggregate DSS results."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
import json
import math
from pathlib import Path
from statistics import NormalDist
from typing import Any, Mapping, Sequence

import pandas as pd

from wat_fra_report.models import SimulationConfig
from wat_fra_report.reports.base import (
    PreparedReport,
    ReportPreflightError,
    ReportSelection,
    ReportSource,
)
from wat_fra_report.reports.header import REPORT_HEADER_STYLE, render_report_header
from wat_fra_report.results.dss_paired import DssReadError, read_paired_data_records
from wat_fra_report.results.dss_paths import (
    DssPathMetadataError,
    derive_frequency_bound_pathnames,
    derive_frequency_thin_pathname,
    generate_output_variable_pathnames,
    generate_realization_pathnames,
    parse_dss_pathname,
    parse_wat_run_identity,
    resolve_aggregate_dss_file,
)
from wat_fra_report.results.dss_tables import DssResultTables, DssTableFinding, build_dss_result_tables
from wat_fra_report.simulation import parse_simulation_document
from wat_fra_report.source import SourceSnapshot


REPORT_ID = "output-variable-report"
REPORT_DISPLAY_NAME = "Output Variable Report"
REPORT_SCHEMA_VERSION = 1
REPORT_RENDERER_REVISION = 16
_PARAMETER_LABELS_AND_DEFAULT_UNITS = {
    "flow": ("Flow", "cfs"),
    "stor": ("Storage", "ac-ft"),
    "storage": ("Storage", "ac-ft"),
    "elev": ("Elevation", "ft"),
    "elevation": ("Elevation", "ft"),
}

_CONVERGENCE_QUANTILES = ((50, 1.0 / 50.0), (100, 1.0 / 100.0), (200, 1.0 / 200.0))
_STANDARD_NORMAL = NormalDist()

_CATEGORY_LABELS = {
    "elevation": "Elevation",
    "outflow": "Outflow",
    "inflow": "Inflow",
    "other": "Other",
}
_CATEGORY_ORDER = {name: index for index, name in enumerate(_CATEGORY_LABELS)}


@dataclass(frozen=True)
class OutputVariableInputs:
    """Normalized inputs consumed only by this report type."""

    simulation: SimulationConfig
    tables: DssResultTables


def _preflight_error(
    code: str,
    message: str,
    simulation: SimulationConfig,
    study: Path,
    coverage: Mapping[str, Any],
) -> ReportPreflightError:
    try:
        identity = parse_wat_run_identity(simulation.f_part)
        run_root = study / "runs" / identity.alternative / identity.analysis_period
    except DssPathMetadataError:
        run_root = study / "runs"
    return ReportPreflightError(
        code,
        message,
        report_id=REPORT_ID,
        simulation=simulation.name,
        run_root=run_root,
        coverage=coverage,
    )


def _resolve_aggregate_dss(simulation: SimulationConfig, study: Path) -> Path:
    identity = parse_wat_run_identity(simulation.f_part)
    resolved: dict[str, Path] = {}
    invalid_sources: list[DssPathMetadataError] = []
    declarations = (*simulation.frequency_outputs, *simulation.output_variables)
    for declaration in declarations:
        if declaration.dss_file is None:
            continue
        try:
            source = resolve_aggregate_dss_file(study, declaration.dss_file, identity)
        except DssPathMetadataError as error:
            invalid_sources.append(error)
            continue
        resolved.setdefault(str(source).casefold(), source)
    if not resolved:
        if invalid_sources:
            raise invalid_sources[0]
        raise DssPathMetadataError(
            "dss-declaration-file-missing",
            "No aggregate DSS declaration contains pdcFileName",
        )
    if len(resolved) != 1:
        raise DssPathMetadataError(
            "dss-files-multiple",
            "Aggregate DSS declarations resolve to more than one file",
        )
    return next(iter(resolved.values()))


def _requested_pathnames(simulation: SimulationConfig) -> tuple[str, ...]:
    pathnames: dict[str, str] = {}
    for declaration in simulation.frequency_outputs:
        if declaration.dss_path is None:
            continue
        try:
            realization_paths = generate_realization_pathnames(
                declaration.dss_path,
                simulation.configured_realizations,
                simulation.f_part,
            )
            thin_path = derive_frequency_thin_pathname(declaration.dss_path, simulation.f_part)
        except DssPathMetadataError:
            continue
        for item in realization_paths:
            pathnames.setdefault(item.dss_path.casefold(), item.dss_path)
        for aggregate_path in (thin_path, *derive_frequency_bound_pathnames(thin_path)):
            path = str(aggregate_path)
            pathnames.setdefault(path.casefold(), path)

    for declaration in simulation.output_variables:
        if declaration.dss_path is None:
            continue
        try:
            realization_paths = generate_output_variable_pathnames(
                declaration.dss_path,
                simulation.configured_realizations,
                simulation.f_part,
            )
        except DssPathMetadataError:
            continue
        for item in realization_paths:
            pathnames.setdefault(item.dss_path.casefold(), item.dss_path)
    return tuple(pathnames.values())


def _coverage(tables: DssResultTables, simulation: SimulationConfig) -> dict[str, int]:
    frequency = tables.frequency_coverage
    output = tables.output_variable_coverage
    realization_values = {
        int(str(value))
        for frame in (tables.frequency_points, tables.output_variable_cells)
        for value in frame["realization_number"].dropna().unique()
    }
    output_cells = tables.output_variable_cells
    missing_cells = (
        int(str(output_cells["is_missing"].fillna(False).sum()))
        if not output_cells.empty
        else 0
    )
    return {
        "configured_realizations": simulation.configured_realizations,
        "present_realizations": len(realization_values),
        "configured_lifecycles": simulation.configured_lifecycles,
        "present_lifecycles": int(str(output_cells["lifecycle_number"].nunique())),
        "event_count": 0,
        "frequency_declared_outputs": frequency.declared_outputs,
        "frequency_invalid_declarations": frequency.invalid_declarations,
        "frequency_expected_records": frequency.expected_records,
        "frequency_present_records": frequency.present_records,
        "frequency_missing_records": frequency.missing_records,
        "frequency_invalid_records": frequency.invalid_records,
        "frequency_incomplete_records": frequency.incomplete_records,
        "frequency_point_rows": frequency.row_count,
        "output_variable_declared_outputs": output.declared_outputs,
        "output_variable_invalid_declarations": output.invalid_declarations,
        "output_variable_expected_records": output.expected_records,
        "output_variable_present_records": output.present_records,
        "output_variable_missing_records": output.missing_records,
        "output_variable_invalid_records": output.invalid_records,
        "output_variable_incomplete_records": output.incomplete_records,
        "output_variable_cell_rows": output.row_count,
        "output_variable_missing_cells": missing_cells,
    }


def _finding_dict(finding: DssTableFinding) -> dict[str, Any]:
    return {
        "family": finding.family,
        "code": finding.code,
        "severity": finding.severity,
        "message": finding.message,
        "owner_program": finding.owner_program,
        "owner_name": finding.owner_name,
        "output_name": finding.output_name,
        "realization_number": finding.realization_number,
        "source_pathname": finding.source_pathname,
    }


def _quality(tables: DssResultTables) -> dict[str, Any]:
    findings = tables.findings
    errors = sum(item.severity == "error" for item in findings)
    warnings = sum(item.severity == "warning" for item in findings)
    return {
        "is_valid": errors == 0,
        "errors": errors,
        "warnings": warnings,
        "information": 0,
        "findings": [_finding_dict(item) for item in findings],
    }


def _is_missing_scalar(value: object) -> bool:
    return value is None or value is pd.NA or (
        isinstance(value, float) and math.isnan(value)
    )


def _has_usable_frequency_points(frame: pd.DataFrame) -> bool:
    return any(
        not _is_missing_scalar(probability)
        and not _is_missing_scalar(value)
        and math.isfinite(float(probability))
        and 0.0 < float(probability) < 1.0
        and math.isfinite(float(value))
        for probability, value in frame[["probability", "value"]].itertuples(
            index=False,
            name=None,
        )
    )


def _has_usable_output_variable_cells(frame: pd.DataFrame) -> bool:
    return any(
        not _is_missing_scalar(value) and math.isfinite(float(value))
        for value in frame["value"]
    )


def _text(value: object) -> str:
    return "" if _is_missing_scalar(value) else str(value)


def _curve_category(
    owner_program: str,
    output_name: str,
    y_parameter: str,
    dependent_type: str,
) -> str:
    searchable = " ".join((output_name, y_parameter, dependent_type)).casefold()
    tokens = set(searchable.replace("-", " ").replace("_", " ").split())
    if "elev" in searchable:
        return "elevation"
    if "inflow" in searchable or owner_program.casefold() == "hydrologic sampling":
        return "inflow"
    if (
        "outflow" in searchable
        or " pool out " in f" {searchable} "
        or {"flow", "out"}.issubset(tokens)
    ):
        return "outflow"
    if owner_program.casefold() == "ressim" and "flow" in searchable:
        return "outflow"
    return "other"


def _curve_points(frame: pd.DataFrame, *, logarithmic: bool) -> list[list[float]]:
    points: list[list[float]] = []
    for probability, value in frame[["probability", "value"]].itertuples(
        index=False,
        name=None,
    ):
        if _is_missing_scalar(probability) or _is_missing_scalar(value):
            continue
        probability_value = float(probability)
        result_value = float(value)
        if (
            not math.isfinite(probability_value)
            or not 0.0 < probability_value < 1.0
            or not math.isfinite(result_value)
            or (logarithmic and result_value <= 0.0)
        ):
            continue
        points.append([probability_value, result_value])
    return points


def _curves(
    frame: pd.DataFrame,
    *,
    logarithmic: bool,
    realization_specific: bool,
) -> list[dict[str, Any]]:
    group_columns = ["curve_index", "curve_label"]
    if realization_specific:
        group_columns.insert(0, "realization_number")
    curves: list[dict[str, Any]] = []
    for key, curve in frame.groupby(group_columns, sort=True, dropna=False):
        keys: tuple[object, ...] = key if isinstance(key, tuple) else (key,)
        realization_number: int | None = None
        if realization_specific:
            realization_number = (
                None if _is_missing_scalar(keys[0]) else int(str(keys[0]))
            )
        points = _curve_points(curve, logarithmic=logarithmic)
        if not points:
            continue
        curve_index_position = 1 if realization_specific else 0
        curves.append(
            {
                "realization": realization_number,
                "curveIndex": int(str(keys[curve_index_position])),
                "label": _text(keys[-1]),
                "points": points,
            }
        )
    return curves


def _frequency_payload(tables: DssResultTables) -> dict[str, Any]:
    frame = tables.frequency_points
    outputs: list[dict[str, Any]] = []
    output_columns = ["owner_program", "owner_name", "output_name"]
    for index, (identity, output) in enumerate(
        frame.groupby(output_columns, sort=True, dropna=False)
    ):
        identity_values: tuple[object, ...] = (
            identity if isinstance(identity, tuple) else (identity,)
        )
        owner_program, owner_name, output_name = (
            _text(value) for value in identity_values
        )
        first = output.iloc[0]
        y_parameter = _text(first["declared_y_parameter"])
        dependent_type = _text(first["dss_dependent_type"])
        declared_type = _text(first["declared_y_type"])
        logarithmic = "log" in f"{declared_type} {dependent_type}".casefold()
        category = _curve_category(
            owner_program,
            output_name,
            y_parameter,
            dependent_type,
        )
        explicit_units = next(
            (units for column in ("dss_dependent_units", "declared_y_units", "declared_units")
             for value in output[column].unique() if (units := _text(value).strip())),
            "",
        )
        parameter_key = (y_parameter.strip() or dependent_type.strip()).casefold()
        result_parameter, default_units = _PARAMETER_LABELS_AND_DEFAULT_UNITS.get(
            parameter_key, (y_parameter.strip() or "Result", "")
        )
        units = explicit_units or default_units
        units_assumed = bool(units and not explicit_units)
        y_axis_label = f"{result_parameter} ({units})" if units else result_parameter
        best_frame = output.loc[output["record_scope"] == "frequency_thin"]
        realization_frame = output.loc[output["record_scope"] == "frequency"]
        best_estimate = _curves(
            best_frame,
            logarithmic=logarithmic,
            realization_specific=False,
        )
        realizations = _curves(
            realization_frame,
            logarithmic=logarithmic,
            realization_specific=True,
        )
        if not best_estimate and not realizations:
            continue
        outputs.append(
            {
                "id": f"frequency-output-{index}",
                "category": category,
                "categoryLabel": _CATEGORY_LABELS[category],
                "ownerProgram": owner_program,
                "ownerName": owner_name,
                "name": output_name or "Unnamed output",
                "units": units,
                "unitsAssumed": units_assumed,
                "yAxisLabel": y_axis_label,
                "scale": "log" if logarithmic else "linear",
                "bestEstimate": best_estimate,
                "frequency05": _curves(output.loc[output["record_scope"] == "frequency_05"],
                                       logarithmic=logarithmic, realization_specific=False),
                "frequency95": _curves(output.loc[output["record_scope"] == "frequency_95"],
                                       logarithmic=logarithmic, realization_specific=False),
                "realizations": realizations,
            }
        )
    outputs.sort(
        key=lambda item: (
            _CATEGORY_ORDER[item["category"]],
            item["name"].casefold(),
            item["ownerName"].casefold(),
        )
    )
    return {"outputs": outputs}


def _interpolate_at_aep(
    points: list[list[float]],
    aep: float,
) -> float | None:
    """Interpolate a curve result at an AEP after transforming AEP to z-space."""
    if not 0.0 < aep < 1.0:
        raise ValueError("AEP must be strictly between zero and one")
    transformed = sorted(
        (
            _STANDARD_NORMAL.inv_cdf(1.0 - probability),
            result,
        )
        for probability, result in points
        if 0.0 < probability < 1.0
        and math.isfinite(probability)
        and math.isfinite(result)
    )
    if not transformed:
        return None
    target = _STANDARD_NORMAL.inv_cdf(1.0 - aep)
    z_values = [item[0] for item in transformed]
    position = bisect_left(z_values, target)
    if position < len(transformed) and math.isclose(
        transformed[position][0], target, rel_tol=0.0, abs_tol=1e-12
    ):
        return transformed[position][1]
    if position == 0 or position == len(transformed):
        return None
    lower_z, lower_result = transformed[position - 1]
    upper_z, upper_result = transformed[position]
    if math.isclose(lower_z, upper_z, rel_tol=0.0, abs_tol=1e-15):
        return lower_result
    weight = (target - lower_z) / (upper_z - lower_z)
    return lower_result + weight * (upper_result - lower_result)


def _convergence_payload(frequency_payload: Mapping[str, Any]) -> dict[str, Any]:
    outputs: list[dict[str, Any]] = []
    for output in frequency_payload["outputs"]:
        if output["category"] != "outflow":
            continue
        curve_indices = sorted(
            {
                curve["curveIndex"]
                for curve in [*output["bestEstimate"], *output["realizations"]]
            }
        )
        for curve_index in curve_indices:
            best_curves = [
                curve
                for curve in output["bestEstimate"]
                if curve["curveIndex"] == curve_index
            ]
            realization_curves = sorted(
                (
                    curve
                    for curve in output["realizations"]
                    if curve["curveIndex"] == curve_index
                    and curve["realization"] is not None
                ),
                key=lambda curve: curve["realization"],
            )
            quantiles: list[dict[str, Any]] = []
            for return_period, aep in _CONVERGENCE_QUANTILES:
                reference = (
                    _interpolate_at_aep(best_curves[0]["points"], aep)
                    if best_curves
                    else None
                )
                values: list[dict[str, float | int]] = []
                running_total = 0.0
                for curve in realization_curves:
                    value = _interpolate_at_aep(curve["points"], aep)
                    if value is None:
                        continue
                    running_total += value
                    values.append(
                        {
                            "realization": curve["realization"],
                            "value": value,
                            "runningMean": running_total / (len(values) + 1),
                        }
                    )
                quantiles.append(
                    {
                        "returnPeriod": return_period,
                        "aep": aep,
                        "reference": reference,
                        "values": values,
                        "omittedRealizations": len(realization_curves) - len(values),
                    }
                )
            if not any(quantile["values"] for quantile in quantiles):
                continue
            label = output["name"]
            if len(curve_indices) > 1:
                curve_label = (
                    realization_curves[0]["label"]
                    if realization_curves
                    else best_curves[0]["label"]
                )
                label = f"{label} · {curve_label or f'Curve {curve_index + 1}'}"
            outputs.append(
                {
                    "id": f"{output['id']}-curve-{curve_index}",
                    "name": label,
                    "ownerName": output["ownerName"],
                    "units": output["units"],
                    "yAxisLabel": output["yAxisLabel"],
                    "quantiles": quantiles,
                }
            )
    return {"outputs": outputs}


def _output_missing_payload(tables: DssResultTables) -> dict[str, Any]:
    frame = tables.output_variable_cells
    if frame.empty:
        missing = frame
    else:
        missing = frame.loc[frame["is_missing"].fillna(False)]
    issues: list[dict[str, Any]] = []
    columns = (
        "owner_program",
        "owner_name",
        "output_name",
        "realization_number",
        "lifecycle_label",
        "lifecycle_number",
        "event_ordinate",
        "event_number",
        "source_pathname",
    )
    for row in missing.loc[:, list(columns)].itertuples(index=False, name=None):
        values = dict(zip(columns, row, strict=True))
        realization = (
            None
            if _is_missing_scalar(values["realization_number"])
            else int(values["realization_number"])
        )
        issues.append(
            {
                "kind": "missing-cell",
                "severity": "error",
                "ownerProgram": _text(values["owner_program"]),
                "ownerName": _text(values["owner_name"]),
                "output": _text(values["output_name"]),
                "realization": realization,
                "lifecycleLabel": _text(values["lifecycle_label"]),
                "lifecycleNumber": (
                    None
                    if _is_missing_scalar(values["lifecycle_number"])
                    else int(values["lifecycle_number"])
                ),
                "eventOrdinate": (
                    None
                    if _is_missing_scalar(values["event_ordinate"])
                    else float(values["event_ordinate"])
                ),
                "eventNumber": (
                    None
                    if _is_missing_scalar(values["event_number"])
                    else int(values["event_number"])
                ),
                "pathname": _text(values["source_pathname"]),
                "message": (
                    "WAT did not report this event/lifecycle result. "
                    f"Rerun realization {realization}."
                    if realization is not None
                    else "WAT did not report this event/lifecycle result."
                ),
            }
        )

    for finding in tables.findings:
        if finding.family != "output_variable" or finding.code != "dss-record-missing":
            continue
        issues.append(
            {
                "kind": "missing-record",
                "severity": finding.severity,
                "ownerProgram": finding.owner_program or "",
                "ownerName": finding.owner_name or "",
                "output": finding.output_name or "",
                "realization": finding.realization_number,
                "lifecycleLabel": "",
                "lifecycleNumber": None,
                "eventOrdinate": None,
                "eventNumber": None,
                "pathname": finding.source_pathname or "",
                "message": finding.message,
            }
        )

    issues.sort(
        key=lambda item: (
            item["output"].casefold(),
            item["realization"] if item["realization"] is not None else -1,
            item["lifecycleNumber"] if item["lifecycleNumber"] is not None else -1,
            item["eventNumber"] if item["eventNumber"] is not None else -1,
            item["kind"],
        )
    )
    affected_outputs = sorted(
        {item["output"] for item in issues if item["output"]},
        key=str.casefold,
    )
    affected_realizations = sorted(
        {
            item["realization"]
            for item in issues
            if item["realization"] is not None
        }
    )
    coverage = tables.output_variable_coverage
    return {
        "missingCells": len(missing),
        "missingRecords": coverage.missing_records,
        "incompleteRecords": coverage.incomplete_records,
        "affectedOutputs": affected_outputs,
        "affectedRealizations": affected_realizations,
        "issues": issues,
    }


def _json_for_script(value: object) -> str:
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _format_number(value: int) -> str:
    return f"{value:,}"


def _table_context(columns: Sequence[tuple[str, Sequence[str]]]) -> tuple[str, str, list[str]]:
    shared: list[str] = []
    headers: list[str] = []
    cells = [""] * len(columns[0][1])
    for label, values in columns:
        if len(set(values)) == 1:
            shared.append(f"<strong>{escape(label)}:</strong> {escape(values[0])}")
        else:
            headers.append(f"<th>{escape(label)}</th>")
            for index, value in enumerate(values):
                cells[index] += f"<td>{escape(value)}</td>"
    context = f'<p class="note">{" · ".join(shared)}</p>' if shared else ""
    return context, "".join(headers), cells


def _frequency_finding_message(item: Mapping[str, Any]) -> str:
    return item["message"].removesuffix(f": {item['source_pathname']}") if item["source_pathname"] else item["message"]


def _frequency_finding_detail(item: Mapping[str, Any], message: str) -> str:
    pathname = item["source_pathname"]
    if not pathname:
        return escape(message) or "–"
    try:
        purpose = parse_dss_pathname(pathname).d
    except DssPathMetadataError:
        purpose = ""
    label = f"<strong>{escape(purpose)}</strong> · " if purpose else ""
    return (
        f'{label}{escape(message)}<details class="frequency-finding-path"><summary>DSS pathname</summary>'
        f'<code>{escape(pathname)}</code></details>'
    )


def render_output_variable_report(
    simulation: SimulationConfig,
    tables: DssResultTables,
    archive_metadata: Mapping[str, str] | None = None,
) -> str:
    """Render aggregate DSS frequency curves and Output Variable missing data."""
    frequency_payload = _frequency_payload(tables)
    convergence_payload = _convergence_payload(frequency_payload)
    missing_payload = _output_missing_payload(tables)
    coverage = _coverage(tables, simulation)
    quality = _quality(tables)
    outputs = frequency_payload["outputs"]
    realization_numbers = {
        curve["realization"]
        for output in outputs
        for curve in output["realizations"]
        if curve["realization"] is not None
    }
    best_output_count = sum(bool(output["bestEstimate"]) for output in outputs)
    generated = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    title = f"FRA Simulation: {simulation.name} - Output Variable Report"
    has_missing_output_data = bool(
        missing_payload["missingCells"] or missing_payload["missingRecords"]
    )
    missing_status = "MISSING DATA" if has_missing_output_data else "COMPLETE"
    missing_summary = (
        "Unexpected no-data usually means one or more events did not report during "
        "the WAT compute. Review the issue table and rerun affected realizations."
        if has_missing_output_data
        else "No missing Output Variable records or cells were detected."
    )
    estimate_status = ["Present" if output["bestEstimate"] else "Missing" for output in outputs]
    realization_counts = [len({curve["realization"] for curve in output["realizations"]}) for output in outputs]
    inventory_context, inventory_headers, inventory_cells = _table_context(
        (("Best estimate", estimate_status), ("Realizations", [f"{count:,}" for count in realization_counts]))
    )
    inventory_rows = "".join(
        "<tr>"
        f"<td>{escape(output['categoryLabel'])}</td>"
        f"<td>{escape(output['name'])}</td>"
        f"<td>{escape(output['ownerProgram'])}</td>"
        f"<td>{escape(output['ownerName'])}</td>"
        f"<td>{escape(output['units'] or '-')}{' (assumed)' if output['unitsAssumed'] else ''}</td>"
        f"<td>{escape(output['scale'])}</td>{cells}</tr>"
        for output, cells in zip(outputs, inventory_cells, strict=True)
    ) or "<tr><td colspan='8'>No plottable frequency outputs</td></tr>"
    findings = [item for item in quality["findings"] if item["family"] == "frequency"]
    finding_context, finding_headers, finding_cells = _table_context(
        (("Severity", [item["severity"] for item in findings]), ("Code", [item["code"] for item in findings]))
    )
    finding_messages = [_frequency_finding_message(item) for item in findings]
    if len(set(finding_messages)) == 1:
        finding_context += f'<p class="note">{escape(finding_messages[0])}</p>'
        finding_messages = [""] * len(findings)
    finding_rows = "".join(
        f"<tr>{cells}<td>{escape(item['output_name'] or '-')}</td>"
        f"<td>{_frequency_finding_detail(item, message)}</td></tr>"
        for item, cells, message in zip(findings, finding_cells, finding_messages, strict=True)
    ) or "<tr><td colspan='4'>No frequency findings</td></tr>"
    convergence_plots = "".join(
        f'<article class="convergence-plot" data-return-period="{return_period}"><h3>1/{return_period}-year '
        f'({aep * 100:g}% AEP)</h3><canvas class="convergence-chart" '
        f'id="convergence-chart-{return_period}" width="1100" height="340" '
        f'role="img" aria-label="1/{return_period}-year outflow convergence chart">'
        "Convergence chart requires canvas support.</canvas>"
        f'<p class="note" id="convergence-summary-{return_period}"></p></article>'
        for return_period, aep in _CONVERGENCE_QUANTILES
    )

    style = """
:root{color-scheme:light;--ink:#172033;--muted:#5d687b;--line:#d8deea;--panel:#fff;--accent:#146c94;--best:#c2413b;--soft:#eef6fa;--error:#a61b1b;--warning:#8a5900}*{box-sizing:border-box}body{margin:0;background:#f4f6fa;color:var(--ink);font:14px/1.45 Segoe UI,Arial,sans-serif}.wrap{max-width:1500px;margin:auto;padding:24px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:16px 0}.card,.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;box-shadow:0 2px 8px #1720330d}.card{padding:16px}.card .value{font-size:25px;font-weight:700}.card .label,.note{color:var(--muted)}.panel{padding:18px;margin:16px 0;overflow:auto}.panel h2{margin-top:0}.missing-banner{padding:18px;margin:16px 0;border:2px solid;border-radius:10px;background:var(--panel)}.missing-banner.complete{border-color:#26834a;background:#f0faf4}.missing-banner.incomplete{border-color:var(--error);background:#fff5f5}.missing-banner h2{margin:0 0 6px}.controls{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:14px 0}.controls select,.controls input,.controls button{min-width:150px;padding:8px;border:1px solid #aeb8c7;border-radius:6px;background:#fff}.controls button{min-width:auto;cursor:pointer}.frequency-chart,.convergence-chart{display:block;width:100%;max-width:1200px;margin:12px auto;background:#fbfcfe;border:1px solid var(--line);border-radius:8px}.frequency-chart{aspect-ratio:11/5.2}.convergence-chart{aspect-ratio:11/3.4}.convergence-grid{display:grid;grid-template-columns:1fr;gap:18px}.convergence-plot{padding-top:8px;border-top:1px solid var(--line)}.convergence-plot h3{margin-bottom:2px}.chart-title{font-size:19px;font-weight:700;margin:12px 0 2px}.chart-legend{display:flex;gap:18px;flex-wrap:wrap;margin:10px 0}.legend:before{content:'';display:inline-block;width:22px;height:3px;margin-right:6px;vertical-align:middle}.legend.best:before,.legend.reference:before{background:var(--best)}.legend.realization:before{height:2px;background:var(--accent)}.legend.realized-value:before{height:8px;width:8px;border-radius:50%;background:#8392a8}.legend.running:before{background:var(--accent)}.legend.bound:before{background:repeating-linear-gradient(to right,#6542a6 0 5px,transparent 5px 8px)}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid var(--line);padding:7px 9px;text-align:right;white-space:nowrap}th{background:var(--soft);position:sticky;top:0}th:first-child,td:first-child{text-align:left}#missing-data-table td:last-child,.frequency-finding-path{white-space:normal;overflow-wrap:anywhere;text-align:left}.pagination{display:flex;align-items:center;gap:10px}.severity{font-weight:700;text-transform:uppercase}.severity.error{color:var(--error)}.severity.warning{color:var(--warning)}.status-valid{color:#157347}.status-invalid{color:var(--error)}code{background:#edf0f5;padding:2px 4px;border-radius:3px}@media(max-width:760px){.wrap{padding:10px}.controls{align-items:stretch;flex-direction:column}.controls select,.controls input,.controls button{width:100%}}
"""
    script = f"""
const frequencyData={_json_for_script(frequency_payload)};
const convergenceData={_json_for_script(convergence_payload)};
const missingData={_json_for_script(missing_payload)};
const outputSelect=document.getElementById('frequency-output');
const realizationSelect=document.getElementById('frequency-realization');
const canvas=document.getElementById('frequency-chart');
const context=canvas.getContext('2d');
const title=document.getElementById('frequency-title');
const metadata=document.getElementById('frequency-metadata');
const count=document.getElementById('frequency-count');
function inverseNormal(probability){{
  if(probability<=0||probability>=1)return NaN;
  const a=[-39.69683028665376,220.9460984245205,-275.9285104469687,138.357751867269,-30.66479806614716,2.506628277459239];
  const b=[-54.47609879822406,161.5858368580409,-155.6989798598866,66.80131188771972,-13.28068155288572];
  const c=[-0.007784894002430293,-0.3223964580411365,-2.400758277161838,-2.549732539343734,4.374664141464968,2.938163982698783];
  const d=[0.007784695709041462,0.3224671290700398,2.445134137142996,3.754408661907416];
  const low=0.02425,high=1-low;let q,r;
  if(probability<low){{q=Math.sqrt(-2*Math.log(probability));return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5])/((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1);}}
  if(probability>high){{q=Math.sqrt(-2*Math.log(1-probability));return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5])/((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1);}}
  q=probability-0.5;r=q*q;return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q/(((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1);
}}
function selectedOutput(){{return frequencyData.outputs.find(item=>item.id===outputSelect.value);}}
function populateOutputs(){{
  outputSelect.replaceChildren(...frequencyData.outputs.map(item=>new Option(item.name+' · '+item.ownerName,item.id)));
  populateRealizations();
}}
function populateRealizations(){{
  const output=selectedOutput();
  const options=[];
  if(output?.bestEstimate.length&&output.frequency05.length&&output.frequency95.length){{options.push(new Option('Best estimate + confidence bounds','bounds'));}}
  const values=[...new Set((output?.realizations ?? []).map(curve=>curve.realization))].sort((a,b)=>a-b);
  if(values.length){{
    options.push(new Option('All realizations','all'));
    for(const value of values)options.push(new Option('Realization '+value,'realization:'+value));
  }}
  realizationSelect.replaceChildren(...options);realizationSelect.disabled=!options.length;draw();
}}
function niceTicks(minimum,maximum,countValue=6){{
  if(!(maximum>minimum))return [minimum];const rough=(maximum-minimum)/Math.max(countValue-1,1);const magnitude=10**Math.floor(Math.log10(rough));const fraction=rough/magnitude;const step=(fraction<=1?1:fraction<=2?2:fraction<=5?5:10)*magnitude;const ticks=[];for(let value=Math.ceil(minimum/step)*step;value<=maximum+step*1e-9;value+=step)ticks.push(value);return ticks;
}}
function formatValue(value){{if(!Number.isFinite(value))return '-';if(Math.abs(value)>=1000)return value.toLocaleString(undefined,{{maximumFractionDigits:0}});return value.toLocaleString(undefined,{{maximumSignificantDigits:4}});}}
function probabilityLabel(probability){{const percent=probability*100;return percent>=1?percent.toFixed(0):percent.toPrecision(2);}}
function draw(){{
  const output=selectedOutput();context.clearRect(0,0,canvas.width,canvas.height);if(!output){{title.textContent='No frequency output available';metadata.textContent='';count.textContent='';return;}}
  const choice=realizationSelect.value;
  const realized=choice==='all'?output.realizations:choice.startsWith('realization:')?output.realizations.filter(curve=>String(curve.realization)===choice.slice(12)):[];
  const bounds=choice==='bounds'?[...output.frequency05,...output.frequency95]:[];
  const displayed=[...realized,...bounds.map(curve=>({{...curve,bound:true}})),...output.bestEstimate.map(curve=>({{...curve,best:true}}))];
  document.getElementById('frequency-bound-legend').hidden=choice!=='bounds';
  title.textContent=output.name;metadata.textContent=output.categoryLabel+' · '+output.ownerProgram+' / '+output.ownerName+' · '+(output.units||'units not declared')+(output.unitsAssumed?' (assumed)':'')+' · '+output.scale+' value scale';
  let pointCount=0,minX=Infinity,maxX=-Infinity,minY=Infinity,maxY=-Infinity;for(const curve of displayed){{for(const point of curve.points){{const xValue=inverseNormal(1-point[0]);const yValue=output.scale==='log'?Math.log10(point[1]):point[1];if(!Number.isFinite(xValue)||!Number.isFinite(yValue))continue;pointCount++;minX=Math.min(minX,xValue);maxX=Math.max(maxX,xValue);minY=Math.min(minY,yValue);maxY=Math.max(maxY,yValue);}}}}
  if(!pointCount){{context.fillStyle='#5d687b';context.font='16px Segoe UI';context.fillText('No finite points are available for this selection.',80,80);count.textContent='0 curves shown';return;}}
  if(!(maxX>minX)){{minX-=0.5;maxX+=0.5;}}if(!(maxY>minY)){{const padding=Math.max(Math.abs(maxY)*0.05,1);minY-=padding;maxY+=padding;}}else{{const padding=(maxY-minY)*0.07;minY-=padding;maxY+=padding;}}
  const left=88,right=24,top=22,bottom=62,width=canvas.width-left-right,height=canvas.height-top-bottom;const x=value=>left+(value-minX)/(maxX-minX)*width;const y=value=>top+(maxY-value)/(maxY-minY)*height;
  context.font='12px Segoe UI';context.lineWidth=1;context.strokeStyle='#dfe4ec';context.fillStyle='#5d687b';context.textAlign='center';context.textBaseline='top';const standard=[0.99,0.9,0.5,0.2,0.1,0.05,0.02,0.01,0.005,0.002,0.001,0.0005,0.0002,0.0001];for(const probability of standard){{const value=inverseNormal(1-probability);if(value<minX||value>maxX)continue;const position=x(value);context.beginPath();context.moveTo(position,top);context.lineTo(position,top+height);context.stroke();context.fillText(probabilityLabel(probability),position,top+height+8);}}
  const yTicks=output.scale==='log'?Array.from({{length:Math.floor(maxY)-Math.ceil(minY)+1}},(_,index)=>Math.ceil(minY)+index):niceTicks(minY,maxY);context.textAlign='right';context.textBaseline='middle';for(const value of yTicks){{if(value<minY||value>maxY)continue;const position=y(value);context.beginPath();context.moveTo(left,position);context.lineTo(left+width,position);context.stroke();context.fillText(formatValue(output.scale==='log'?10**value:value),left-9,position);}}
  context.strokeStyle='#657286';context.lineWidth=1.2;context.beginPath();context.moveTo(left,top);context.lineTo(left,top+height);context.lineTo(left+width,top+height);context.stroke();context.fillStyle='#172033';context.textAlign='center';context.textBaseline='alphabetic';context.font='600 13px Segoe UI';context.fillText('Annual exceedance probability (%)',left+width/2,canvas.height-10);context.save();context.translate(18,top+height/2);context.rotate(-Math.PI/2);  context.fillText(output.yAxisLabel,0,0);context.restore();
  for(const curve of displayed){{context.setLineDash(curve.bound?[6,4]:[]);context.strokeStyle=curve.best?'#c2413b':curve.bound?'#6542a6':'#146c94';context.globalAlpha=curve.best||curve.bound?1:(choice==='all'?0.22:0.85);context.lineWidth=curve.best?3:1.5;context.beginPath();let started=false;for(const point of curve.points){{const xValue=inverseNormal(1-point[0]);const yValue=output.scale==='log'?Math.log10(point[1]):point[1];if(!Number.isFinite(xValue)||!Number.isFinite(yValue))continue;const xPosition=x(xValue),yPosition=y(yValue);if(!started){{context.moveTo(xPosition,yPosition);started=true;}}else context.lineTo(xPosition,yPosition);}}if(started)context.stroke();}}
  context.setLineDash([]);context.globalAlpha=1;const bestText=output.bestEstimate.length?output.bestEstimate.length+' Frequency Thin best-estimate curve'+(output.bestEstimate.length===1?'':'s'):'Frequency Thin best estimate missing';const realizedText=realized.length?'; '+realized.length+' realization curve'+(realized.length===1?'':'s'):'; no realization curve selected';count.textContent=bestText+(choice==='bounds'?'; Frequency 05 and Frequency 95 confidence bounds':realizedText);
}}
function drawConvergenceChart(chart,quantile,yAxisLabel){{
  const chartContext=chart.getContext('2d');chartContext.clearRect(0,0,chart.width,chart.height);const values=quantile.values;const summary=document.getElementById('convergence-summary-'+quantile.returnPeriod);if(!values.length){{chartContext.fillStyle='#5d687b';chartContext.font='16px Segoe UI';chartContext.fillText('No realization curves span this AEP.',80,80);summary.textContent=quantile.omittedRealizations+' realization curves omitted because the AEP is outside their native grid.';return;}}
  let minX=Math.min(...values.map(item=>item.realization)),maxX=Math.max(...values.map(item=>item.realization));const yValues=values.flatMap(item=>[item.value,item.runningMean]);if(Number.isFinite(quantile.reference))yValues.push(quantile.reference);let minY=Math.min(...yValues),maxY=Math.max(...yValues);if(!(maxX>minX)){{minX-=0.5;maxX+=0.5;}}if(!(maxY>minY)){{const padding=Math.max(Math.abs(maxY)*0.05,1);minY-=padding;maxY+=padding;}}else{{const padding=(maxY-minY)*0.1;minY-=padding;maxY+=padding;}}
  const left=88,right=24,top=20,bottom=55,width=chart.width-left-right,height=chart.height-top-bottom;const x=value=>left+(value-minX)/(maxX-minX)*width;const y=value=>top+(maxY-value)/(maxY-minY)*height;chartContext.font='12px Segoe UI';chartContext.lineWidth=1;chartContext.strokeStyle='#dfe4ec';chartContext.fillStyle='#5d687b';const xTicks=niceTicks(minX,maxX,7);chartContext.textAlign='center';chartContext.textBaseline='top';for(const value of xTicks){{const position=x(value);chartContext.beginPath();chartContext.moveTo(position,top);chartContext.lineTo(position,top+height);chartContext.stroke();chartContext.fillText(formatValue(value),position,top+height+8);}}const yTicks=niceTicks(minY,maxY);chartContext.textAlign='right';chartContext.textBaseline='middle';for(const value of yTicks){{const position=y(value);chartContext.beginPath();chartContext.moveTo(left,position);chartContext.lineTo(left+width,position);chartContext.stroke();chartContext.fillText(formatValue(value),left-9,position);}}
  chartContext.strokeStyle='#657286';chartContext.lineWidth=1.2;chartContext.beginPath();chartContext.moveTo(left,top);chartContext.lineTo(left,top+height);chartContext.lineTo(left+width,top+height);chartContext.stroke();chartContext.fillStyle='#172033';chartContext.textAlign='center';chartContext.textBaseline='alphabetic';chartContext.font='600 13px Segoe UI';chartContext.fillText('Realization',left+width/2,chart.height-9);chartContext.save();chartContext.translate(18,top+height/2);chartContext.rotate(-Math.PI/2);  chartContext.fillText(yAxisLabel,0,0);chartContext.restore();
  chartContext.fillStyle='#8392a8';chartContext.globalAlpha=0.65;for(const item of values){{chartContext.beginPath();chartContext.arc(x(item.realization),y(item.value),2.5,0,Math.PI*2);chartContext.fill();}}chartContext.globalAlpha=1;chartContext.strokeStyle='#146c94';chartContext.lineWidth=3;chartContext.beginPath();for(const [index,item] of values.entries()){{const xPosition=x(item.realization),yPosition=y(item.runningMean);if(index===0)chartContext.moveTo(xPosition,yPosition);else chartContext.lineTo(xPosition,yPosition);}}chartContext.stroke();if(Number.isFinite(quantile.reference)){{const referenceY=y(quantile.reference);chartContext.strokeStyle='#c2413b';chartContext.lineWidth=2;chartContext.setLineDash([8,6]);chartContext.beginPath();chartContext.moveTo(left,referenceY);chartContext.lineTo(left+width,referenceY);chartContext.stroke();chartContext.setLineDash([]);}}
  const finalMean=values[values.length-1].runningMean;const difference=Number.isFinite(quantile.reference)?finalMean-quantile.reference:null;summary.textContent=values.length+' realization quantiles · final running mean '+formatValue(finalMean)+(Number.isFinite(quantile.reference)?' · Frequency Thin '+formatValue(quantile.reference)+' · difference '+formatValue(difference):' · Frequency Thin reference unavailable')+(quantile.omittedRealizations?' · '+quantile.omittedRealizations+' realization curves omitted outside the native AEP range':'');
}}
function attachConvergence(){{
  const select=document.getElementById('convergence-output');const plotSelect=document.getElementById('convergence-quantile');const empty=document.getElementById('convergence-empty');const grid=document.getElementById('convergence-grid');const plots=[...document.querySelectorAll('.convergence-plot')];if(!convergenceData.outputs.length){{select.disabled=true;plotSelect.disabled=true;empty.hidden=false;grid.hidden=true;return;}}select.replaceChildren(...convergenceData.outputs.map(item=>new Option(item.name+' · '+item.ownerName,item.id)));function drawOutput(){{const output=convergenceData.outputs.find(item=>item.id===select.value);if(!output)return;for(const quantile of output.quantiles)drawConvergenceChart(document.getElementById('convergence-chart-'+quantile.returnPeriod),quantile,output.yAxisLabel);}}function filterPlots(){{for(const plot of plots)plot.hidden=plotSelect.value!=='all'&&plot.dataset.returnPeriod!==plotSelect.value;}}select.addEventListener('change',drawOutput);plotSelect.addEventListener('change',filterPlots);drawOutput();filterPlots();
}}
function attachMissingDataTable(){{
  const outputFilter=document.getElementById('missing-output-filter');const realizationFilter=document.getElementById('missing-realization-filter');const search=document.getElementById('missing-search');const body=document.querySelector('#missing-data-table tbody');const previous=document.getElementById('missing-prev');const next=document.getElementById('missing-next');const pageLabel=document.getElementById('missing-page');const issueCount=document.getElementById('missing-issue-count');const pageSize=100;let page=0;
  outputFilter.replaceChildren(new Option('All outputs','all'),...missingData.affectedOutputs.map(value=>new Option(value,value)));realizationFilter.replaceChildren(new Option('All realizations','all'),...missingData.affectedRealizations.map(value=>new Option('Realization '+value,String(value))));
  function cell(row,value){{const element=document.createElement('td');element.textContent=value===null||value===undefined||value===''?'-':String(value);row.appendChild(element);}}
  function filtered(){{const term=search.value.trim().toLowerCase();return missingData.issues.filter(issue=>(outputFilter.value==='all'||issue.output===outputFilter.value)&&(realizationFilter.value==='all'||String(issue.realization)===realizationFilter.value)&&(!term||Object.values(issue).some(value=>String(value??'').toLowerCase().includes(term))));}}
  function renderIssues(){{
    const issues=filtered(), pages=Math.max(1,Math.ceil(issues.length/pageSize));
    const showOutput=outputFilter.value==='all', showRealization=realizationFilter.value==='all';
    document.getElementById('missing-output-column').hidden=!showOutput;
    document.getElementById('missing-realization-column').hidden=!showRealization;
    page=Math.min(page,pages-1);body.replaceChildren();
    for(const issue of issues.slice(page*pageSize,(page+1)*pageSize)){{
      const row=document.createElement('tr');
      cell(row,issue.kind==='missing-cell'?'Missing cell':'Missing record');
      if(showOutput) cell(row,issue.output);
      cell(row,issue.ownerProgram+' / '+issue.ownerName);
      if(showRealization) cell(row,issue.realization);
      cell(row,issue.lifecycleNumber??issue.lifecycleLabel);cell(row,issue.eventNumber??issue.eventOrdinate);
      cell(row,issue.pathname);body.appendChild(row);
    }}
    if(!issues.length){{
      const row=document.createElement('tr');const empty=document.createElement('td');
      empty.colSpan=5+Number(showOutput)+Number(showRealization);
      empty.textContent='No missing Output Variable data matches the selected filters.';row.appendChild(empty);body.appendChild(row);
    }}
    previous.disabled=page===0;next.disabled=page>=pages-1;
    pageLabel.textContent='Page '+(page+1)+' of '+pages;issueCount.textContent=issues.length+' of '+missingData.issues.length+' missing-data issues';
  }}
  for(const control of [outputFilter,realizationFilter])control.addEventListener('change',()=>{{page=0;renderIssues();}});search.addEventListener('input',()=>{{page=0;renderIssues();}});previous.addEventListener('click',()=>{{page--;renderIssues();}});next.addEventListener('click',()=>{{page++;renderIssues();}});renderIssues();
}}
outputSelect.addEventListener('change',populateRealizations);realizationSelect.addEventListener('change',draw);populateOutputs();attachConvergence();attachMissingDataTable();
"""
    header = render_report_header(
        title,
        f"Generated {generated} from normalized, read-only aggregate HEC-DSS paired data.",
        (("Aggregate DSS", str(tables.source)), ("Source SHA-256", tables.source_state.sha256)),
        archive_metadata,
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title><style>{REPORT_HEADER_STYLE}{style}</style></head>
<body><main class="wrap">{header}
<section class="missing-banner {'incomplete' if has_missing_output_data else 'complete'}" id="output-variable-completeness"><h2>Output Variable data completeness: {missing_status}</h2><p>{escape(missing_summary)}</p><div class="cards"><div class="card"><div class="value">{missing_payload['missingCells']:,}</div><div class="label">Missing event/lifecycle cells</div></div><div class="card"><div class="value">{missing_payload['missingRecords']:,}</div><div class="label">Missing realization records</div></div><div class="card"><div class="value">{missing_payload['incompleteRecords']:,}</div><div class="label">Incomplete records</div></div><div class="card"><div class="value">{len(missing_payload['affectedRealizations']):,}</div><div class="label">Affected realizations</div></div><div class="card"><div class="value">{len(missing_payload['affectedOutputs']):,}</div><div class="label">Affected outputs</div></div></div></section>
<section class="cards"><div class="card"><div class="value">{len(outputs):,}</div><div class="label">Plottable frequency outputs</div></div><div class="card"><div class="value">{best_output_count:,}</div><div class="label">Frequency Thin best estimates</div></div><div class="card"><div class="value">{len(realization_numbers):,}</div><div class="label">Realizations represented</div></div><div class="card"><div class="value">{_format_number(coverage['frequency_point_rows'])}</div><div class="label">Native frequency points retained</div></div><div class="card"><div class="value status-{'valid' if quality['is_valid'] else 'invalid'}">{'VALID' if quality['is_valid'] else 'INCOMPLETE'}</div><div class="label">Aggregate quality: {quality['errors']} errors, {quality['warnings']} warnings</div></div></section>
<section class="panel" id="frequency-curves"><h2>Frequency curves</h2><p class="note"><code>Frequency Thin</code> is displayed as the best-estimate curve. Choose confidence bounds when available, or plot all or one of the realization curves. The best estimate is included whenever available. Every curve uses its native probability grid; no interpolation or cross-realization alignment is performed. The X-axis uses the same normal probability scale as the Hydrologic Sampler report, with rarer annual exceedance probabilities on the right.</p><div class="controls"><label for="frequency-output">Output variable:</label><select id="frequency-output"></select><label for="frequency-realization">Curves to show:</label><select id="frequency-realization"></select></div><div id="frequency-title" class="chart-title"></div><div id="frequency-metadata" class="note"></div><div class="chart-legend"><span class="legend best">Best estimate (Frequency Thin)</span><span class="legend realization">Realization Frequency curve</span><span class="legend bound" id="frequency-bound-legend" hidden>Confidence bounds (Frequency 05 and 95)</span></div><canvas id="frequency-chart" class="frequency-chart" width="1100" height="520" role="img" aria-label="Aggregate DSS frequency curve chart">Frequency chart requires canvas support.</canvas><p id="frequency-count" class="note"></p></section>
<section class="panel" id="outflow-convergence"><h2>Outflow quantile convergence</h2><p class="note">For each realization, the 1/50-year, 1/100-year, and 1/200-year outflow quantiles are linearly interpolated between native curve results after annual exceedance probability is transformed to standard-normal z-space. Realization quantiles are shown with their running mean and the corresponding <code>Frequency Thin</code> best estimate. Values outside a curve's native AEP range are not extrapolated.</p><div class="controls"><label for="convergence-output">Outflow variable:</label><select id="convergence-output"></select><label for="convergence-quantile">Plots:</label><select id="convergence-quantile"><option value="all">All plots</option><option value="50">1/50-year</option><option value="100">1/100-year</option><option value="200">1/200-year</option></select></div><div class="chart-legend"><span class="legend realized-value">Realization quantile</span><span class="legend running">Running mean</span><span class="legend reference">Frequency Thin best estimate</span></div><p class="note" id="convergence-empty" hidden>No plottable outflow frequency results are available.</p><div class="convergence-grid" id="convergence-grid">{convergence_plots}</div></section>
<section class="panel" id="output-variable-missing-data"><h2>Missing Output Variable data</h2><p class="note">This table lists event/lifecycle cells containing native HEC-DSS no-data and declared realization records that are absent from the aggregate DSS. Missing cells remain at their native coordinates. If WAT did not report a result, review the affected realization and rerun it if needed.</p><div class="controls"><label for="missing-output-filter">Output:</label><select id="missing-output-filter"></select><label for="missing-realization-filter">Realization:</label><select id="missing-realization-filter"></select><label for="missing-search">Search:</label><input id="missing-search" type="search" placeholder="Lifecycle, event, pathname, message"><span id="missing-issue-count" class="note"></span></div><table id="missing-data-table"><thead><tr><th>Issue</th><th id="missing-output-column">Output</th><th>Program / alternative</th><th id="missing-realization-column">Realization</th><th>Lifecycle</th><th>Event</th><th>DSS pathname</th></tr></thead><tbody></tbody></table><div class="controls pagination"><button id="missing-prev" type="button">Previous</button><span id="missing-page" class="note"></span><button id="missing-next" type="button">Next</button></div></section>
<section class="panel"><h2>Frequency output inventory</h2>{inventory_context}<table><thead><tr><th>Curve type</th><th>Output</th><th>Program</th><th>Model alternative</th><th>Units</th><th>Value scale</th>{inventory_headers}</tr></thead><tbody>{inventory_rows}</tbody></table></section>
<section class="panel"><h2>Frequency quality findings</h2>{finding_context}<table><thead><tr>{finding_headers}<th>Output</th><th>Finding</th></tr></thead><tbody>{finding_rows}</tbody></table></section>
<section class="panel"><h2>Method and limitations</h2><p>The selected <code>.simulation</code> supplies the aggregate DSS file, declared outputs, realization count, and pathname templates. The report reads existing paired-data records without modifying the DSS and verifies its size, modification time, and SHA-256 before and after access.</p><p>Output Variable completeness is reported from native event/lifecycle cells and expected realization records. The report does not map those cells to HSX events, read lifecycle time series, interpolate differing frequency probability grids, or calculate new cross-realization statistics.</p></section></main><script>{script}</script></body></html>"""


class OutputVariableReport:
    """Prepare and render the Output Variable Report."""

    id = REPORT_ID
    display_name = REPORT_DISPLAY_NAME
    schema_version = REPORT_SCHEMA_VERSION
    renderer_revision = REPORT_RENDERER_REVISION

    def prepare(self, selection: ReportSelection) -> PreparedReport:
        study = selection.study.resolve()
        simulation_document = parse_simulation_document(selection.simulation_file)
        simulation = simulation_document.value
        initial_coverage = {
            "configured_realizations": simulation.configured_realizations,
            "frequency_declared_outputs": len(simulation.frequency_outputs),
            "output_variable_declared_outputs": len(simulation.output_variables),
        }
        if not simulation.frequency_outputs and not simulation.output_variables:
            raise _preflight_error(
                "no-aggregate-dss-declarations",
                "The selected simulation has no FrequencyOutputVariables or "
                "OutputVariables declarations",
                simulation,
                study,
                initial_coverage,
            )
        try:
            dss_source = _resolve_aggregate_dss(simulation, study)
            pathnames = _requested_pathnames(simulation)
        except DssPathMetadataError as error:
            raise _preflight_error(
                error.code,
                str(error),
                simulation,
                study,
                initial_coverage,
            ) from error
        if not pathnames:
            raise _preflight_error(
                "no-valid-aggregate-dss-paths",
                "No declaration contains a valid aggregate DSS pathname",
                simulation,
                study,
                initial_coverage,
            )
        try:
            read_result = read_paired_data_records(
                dss_source,
                pathnames,
                allow_missing=True,
            )
        except DssReadError as error:
            raise _preflight_error(
                error.code,
                error.message,
                simulation,
                study,
                initial_coverage,
            ) from error

        tables = build_dss_result_tables(simulation, read_result)
        coverage = _coverage(tables, simulation)
        if not (
            _has_usable_frequency_points(tables.frequency_points)
            or _has_usable_output_variable_cells(tables.output_variable_cells)
        ):
            raise _preflight_error(
                "no-usable-aggregate-dss-results",
                "No usable Frequency, Frequency Thin, or Output Variable data were found",
                simulation,
                study,
                coverage,
            )
        quality = _quality(tables)
        inputs = OutputVariableInputs(simulation, tables)
        if simulation.source is None:
            raise ValueError("Selected simulation has no source reference")
        return PreparedReport(
            report_id=self.id,
            study=study,
            simulation_name=simulation.name,
            run_root=dss_source.parent,
            sources=(
                ReportSource(
                    simulation.source.path,
                    "simulation_configuration",
                    f"simulation/{simulation.source.path.name}",
                    f"sources/simulation/{simulation.source.path.name}",
                    snapshot=simulation_document.source.snapshot,
                ),
                ReportSource(
                    dss_source,
                    "aggregate_dss_results",
                    f"aggregate-dss/{dss_source.name}",
                    snapshot=SourceSnapshot(
                        read_result.source_state.size,
                        read_result.source_state.modified_ns,
                        read_result.source_state.sha256,
                    ),
                ),
            ),
            coverage=coverage,
            quality=quality,
            is_valid=bool(quality["is_valid"]),
            payload=inputs,
            limitations=(
                "The aggregate DSS is fingerprinted but is not copied into the archive.",
                "Output Variable cells are reported without HSX event enrichment.",
                "Frequency curves retain native grids; convergence quantiles use documented z-space interpolation without extrapolation.",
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
        if not isinstance(prepared.payload, OutputVariableInputs):
            raise TypeError("Prepared report payload is not Output Variable data")
        inputs = prepared.payload
        return render_output_variable_report(
            inputs.simulation,
            inputs.tables,
            archive_metadata,
        )


OUTPUT_VARIABLE_REPORT = OutputVariableReport()
