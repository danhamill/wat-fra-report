"""Parsing and discovery for run-specific Hydrologic Sampling results."""

from __future__ import annotations

import math
from pathlib import Path
import re

from wat_fra_report.models import (
    HydrologicEvent,
    LifecycleResult,
    ParseFinding,
    RealizedDistribution,
    ResultInventory,
    SourceReference,
)
from wat_fra_report.source import ParsedDocument, read_source_document


class HsrParseError(ValueError):
    """Raised when an HSR path or required identity is invalid."""


_DISTRIBUTION_PATTERN = re.compile(
    r"^\s*(?P<location>.+?):\s*(?P<family>[^:]+):\s*"
    r"(?P<duration>\w+)\((?P<parameters>[^)]*)\)\s*$"
)
_PARAMETER_PATTERN = re.compile(r"(?P<name>[A-Za-z][A-Za-z0-9]*)=(?P<value>[^,]+)")
_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?"
_EVENT_PATTERN = re.compile(
    r"^\s*(?P<start>\d{2}[A-Za-z]{3}\d{4},\s+\d{2}:\d{2})\s+"
    r"(?P<end>\d{2}[A-Za-z]{3}\d{4},\s+\d{2}:\d{2})\s+"
    rf"(?P<probability>{_NUMBER})\s+"
    r"(?P<shape>\S+)\s+(?P<type>\S+)\s+(?P<location>.+?)\s+"
    rf"(?:(?P<scaling_target>{_NUMBER})\*\s+)?(?P<magnitude>{_NUMBER})\s*$"
)
_IDENTITY_PATTERN = re.compile(r"^(?:realization|lifecycle)\s+(?P<number>\d+)$", re.I)


def _float_or_none(value: str) -> float | None:
    try:
        number = float(value.strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _folder_number(path: Path, prefix: str) -> int:
    for parent in (path, *path.parents):
        match = _IDENTITY_PATTERN.match(parent.name)
        if match and parent.name.lower().startswith(prefix.lower()):
            return int(match.group("number"))
    raise HsrParseError(f"Cannot infer {prefix} number from {path}")


def _header_value(line: str, label: str) -> str | None:
    prefix = f"{label}:"
    stripped = line.strip()
    if stripped.startswith(prefix):
        return stripped[len(prefix) :].strip()
    return None


def parse_hsr_document(
    path: Path,
    realization: int | None = None,
    lifecycle: int | None = None,
) -> ParsedDocument[LifecycleResult]:
    """Parse one HSR result while preserving its exact source bytes."""
    try:
        document = read_source_document(path)
    except FileNotFoundError as error:
        raise FileNotFoundError(f"HSR file not found: {path.resolve()}") from error
    source = document.path
    realization_number = realization or _folder_number(source, "realization")
    lifecycle_number = lifecycle or _folder_number(source, "lifecycle")

    sampler_name: str | None = None
    sampler_type: str | None = None
    sampling_method: str | None = None
    distributions: list[RealizedDistribution] = []
    events: list[HydrologicEvent] = []
    findings: list[ParseFinding] = []

    current_water_year: int | None = None
    expected_events: int | None = None
    current_duration: str | None = None
    stratification_weight: float | None = None
    parsed_in_block = 0
    in_distribution_section = False
    in_event_table = False

    def finish_block(line_number: int) -> None:
        nonlocal expected_events, parsed_in_block
        if current_water_year is not None and expected_events is not None:
            if parsed_in_block != expected_events:
                findings.append(
                    ParseFinding(
                        severity="warning",
                        message=(
                            f"Water year {current_water_year} declares {expected_events} "
                            f"events but {parsed_in_block} event rows were parsed"
                        ),
                        source=SourceReference(source, line=line_number),
                    )
                )
        expected_events = None
        parsed_in_block = 0

    lines = document.text.splitlines()
    for line_number, line in enumerate(lines, start=1):
        if (value := _header_value(line, "Hydrologic Sampling Alternative")) is not None:
            sampler_name = value
            continue
        if (value := _header_value(line, "Hydrologic Sampling Type")) is not None:
            sampler_type = value
            continue
        if (value := _header_value(line, "Hydrologic Sampling Method")) is not None:
            sampling_method = value
            continue
        if line.strip() == "Realization-Specific Primary Flow Distributions:":
            in_distribution_section = True
            continue
        if line.strip() in {
            "Realization-Specific Precipitation Distribution:",
            "Shape Sets:",
            "Stratification Bin Edges:",
            "Sampled Data:",
        }:
            if line.strip() != "Realization-Specific Precipitation Distribution:":
                in_distribution_section = False

        if in_distribution_section and (match := _DISTRIBUTION_PATTERN.match(line)):
            parameters = {
                item.group("name"): _float_or_none(item.group("value"))
                for item in _PARAMETER_PATTERN.finditer(match.group("parameters"))
            }
            distributions.append(
                RealizedDistribution(
                    location=match.group("location").strip(),
                    family=match.group("family").strip(),
                    duration=match.group("duration"),
                    parameters=parameters,
                    source=SourceReference(source, line=line_number),
                )
            )
            continue

        if (value := _header_value(line, "Water Year")) is not None:
            finish_block(line_number)
            try:
                current_water_year = int(value)
            except ValueError:
                findings.append(
                    ParseFinding(
                        "error",
                        f"Invalid water year: {value!r}",
                        SourceReference(source, line=line_number),
                    )
                )
                current_water_year = None
            current_duration = None
            stratification_weight = None
            in_event_table = False
            continue
        if (value := _header_value(line, "Number of Events")) is not None:
            try:
                expected_events = int(value)
            except ValueError:
                findings.append(
                    ParseFinding(
                        "error",
                        f"Invalid Number of Events: {value!r}",
                        SourceReference(source, line=line_number),
                    )
                )
            continue
        if (value := _header_value(line, "Stratification Weight")) is not None:
            stratification_weight = _float_or_none(value)
            continue
        if (value := _header_value(line, "Duration")) is not None:
            current_duration = value
            continue
        if "Start Date&Time" in line and "Exc.Prb." in line:
            in_event_table = True
            continue

        if in_event_table and (match := _EVENT_PATTERN.match(line)):
            if current_water_year is None:
                findings.append(
                    ParseFinding(
                        "error",
                        "Event row has no valid water year",
                        SourceReference(source, line=line_number),
                    )
                )
                continue
            probability = float(match.group("probability"))
            if not 0.0 <= probability <= 1.0:
                findings.append(
                    ParseFinding(
                        "error",
                        f"Exceedance probability outside [0, 1]: {probability}",
                        SourceReference(source, line=line_number),
                    )
                )
            events.append(
                HydrologicEvent(
                    water_year=current_water_year,
                    start=match.group("start"),
                    end=match.group("end"),
                    exceedance_probability=probability,
                    shape_set=match.group("shape"),
                    event_type=match.group("type"),
                    location=match.group("location").strip(),
                    magnitude=float(match.group("magnitude")),
                    scaling_target=_float_or_none(match.group("scaling_target") or ""),
                    duration=current_duration,
                    stratification_weight=stratification_weight,
                    source=SourceReference(source, line=line_number),
                )
            )
            parsed_in_block += 1
            continue

        if in_event_table and re.match(r"^\s*\d{2}[A-Za-z]{3}\d{4},", line):
            findings.append(
                ParseFinding(
                    "warning",
                    "Malformed hydrologic event row",
                    SourceReference(source, line=line_number),
                )
            )

    finish_block(len(lines))
    if not events:
        findings.append(
            ParseFinding(
                "error",
                "No valid hydrologic event rows were parsed",
                SourceReference(source),
            )
        )

    return ParsedDocument(
        document,
        LifecycleResult(
            realization=realization_number,
            lifecycle=lifecycle_number,
            sampler_name=sampler_name,
            sampler_type=sampler_type,
            sampling_method=sampling_method,
            distributions=tuple(distributions),
            events=tuple(events),
            findings=tuple(findings),
            source=SourceReference(source),
            snapshot=document.snapshot,
        ),
    )


def parse_hsr(
    path: Path,
    realization: int | None = None,
    lifecycle: int | None = None,
) -> LifecycleResult:
    """Parse one lifecycle HSR result while retaining line provenance."""
    return parse_hsr_document(path, realization, lifecycle).value


def discover_results(run_root: Path) -> ResultInventory:
    """Discover and parse HSR results below a metadata-resolved run root."""
    root = run_root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Run root not found: {root}")

    realization_dirs = tuple(
        path
        for path in root.iterdir()
        if path.is_dir() and re.match(r"^realization\s+\d+$", path.name, re.I)
    )
    lifecycle_dirs = tuple(
        path
        for realization_dir in realization_dirs
        for path in realization_dir.iterdir()
        if path.is_dir() and re.match(r"^lifecycle\s+\d+$", path.name, re.I)
    )
    results: list[LifecycleResult] = []
    hsr_count = 0
    for lifecycle_dir in sorted(lifecycle_dirs):
        hsr_files = tuple(
            path
            for path in lifecycle_dir.glob("Hydrologic Sampling/*.hsr")
            if path.is_file()
        )
        hsr_count += len(hsr_files)
        if len(hsr_files) == 1:
            results.append(parse_hsr(hsr_files[0]))
            continue

        realization_number = _folder_number(lifecycle_dir, "realization")
        lifecycle_number = _folder_number(lifecycle_dir, "lifecycle")
        expected_path = lifecycle_dir / "Hydrologic Sampling"
        message = (
            "Hydrologic Sampling result is missing"
            if not hsr_files
            else f"Multiple HSR files found: {len(hsr_files)}"
        )
        results.append(
            LifecycleResult(
                realization=realization_number,
                lifecycle=lifecycle_number,
                sampler_name=None,
                sampler_type=None,
                sampling_method=None,
                distributions=(),
                events=(),
                findings=(
                    ParseFinding(
                        "error",
                        message,
                        SourceReference(expected_path),
                    ),
                ),
                source=SourceReference(expected_path),
            )
        )

    return ResultInventory(
        run_root=root,
        realization_count=len(realization_dirs),
        lifecycle_count=len(lifecycle_dirs),
        hsr_count=hsr_count,
        complete_lifecycle_count=sum(result.is_complete for result in results),
        event_count=sum(len(result.events) for result in results),
        lifecycles=tuple(results),
    )
