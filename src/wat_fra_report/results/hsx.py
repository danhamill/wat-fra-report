"""Lossless parsing and discovery for Hydrologic Sampling XML results."""

from __future__ import annotations

import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from wat_fra_report.models import (
    ParseFinding,
    SamplingSeasonEvent,
    SamplingSeasonInventory,
    SamplingSeasonLifecycleResult,
    SourceReference,
)
from wat_fra_report.source import ParsedDocument, read_source_document


class HsxParseError(ValueError):
    """Raised when an HSX source cannot be parsed or identified."""


_IDENTITY_PATTERN = re.compile(r"^(?:realization|lifecycle)\s+(?P<number>\d+)$", re.I)


def _folder_number(path: Path, prefix: str) -> int:
    for parent in (path, *path.parents):
        match = _IDENTITY_PATTERN.match(parent.name)
        if match and parent.name.lower().startswith(prefix.lower()):
            return int(match.group("number"))
    raise HsxParseError(f"Cannot infer {prefix} number from {path}")


def _float_or_none(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _required_attribute(
    element: ET.Element,
    name: str,
    source: Path,
    findings: list[ParseFinding],
) -> str:
    value = element.get(name)
    if value is not None and value.strip():
        return value.strip()
    findings.append(
        ParseFinding(
            "error",
            f"{element.tag} is missing required {name} attribute",
            SourceReference(source, element=element.tag, attribute=name),
        )
    )
    return ""


def parse_hsx_document(
    path: Path,
    realization: int | None = None,
    lifecycle: int | None = None,
) -> ParsedDocument[SamplingSeasonLifecycleResult]:
    """Parse one HSX lifecycle result while preserving its exact bytes."""
    try:
        document = read_source_document(path, xml=True)
    except FileNotFoundError as error:
        raise FileNotFoundError(f"HSX file not found: {path.resolve()}") from error
    source = document.path
    try:
        root = ET.fromstring(document.text)
    except ET.ParseError as error:
        raise HsxParseError(f"Invalid XML in {source}: {error}") from error
    if root.tag != "HSLifecycle":
        raise HsxParseError(f"Expected HSLifecycle root in {source}, found {root.tag!r}")

    realization_number = realization or _folder_number(source, "realization")
    lifecycle_number = lifecycle or _folder_number(source, "lifecycle")
    findings: list[ParseFinding] = []
    events: list[SamplingSeasonEvent] = []

    for water_year in root.findall("./WaterYears/WaterYear"):
        water_year_text = _required_attribute(
            water_year, "WaterYearNum", source, findings
        )
        try:
            water_year_number = int(water_year_text)
        except ValueError:
            findings.append(
                ParseFinding(
                    "error",
                    f"Invalid WaterYearNum: {water_year_text!r}",
                    SourceReference(source, element="WaterYear", attribute="WaterYearNum"),
                )
            )
            continue
        sampling_start = _required_attribute(water_year, "DateStart", source, findings)
        sampling_end = _required_attribute(water_year, "DateEnd", source, findings)
        weight_text = water_year.get("StratificationWeight")
        weight = _float_or_none(weight_text)
        if weight_text is not None and weight is None:
            findings.append(
                ParseFinding(
                    "warning",
                    f"Invalid StratificationWeight: {weight_text!r}",
                    SourceReference(
                        source,
                        element="WaterYear",
                        attribute="StratificationWeight",
                    ),
                )
            )

        event_elements = water_year.findall("./Events/Event")
        if not event_elements:
            findings.append(
                ParseFinding(
                    "warning",
                    f"Water year {water_year_number} contains no events",
                    SourceReference(source, element="WaterYear"),
                )
            )
        for event in event_elements:
            sampled_date = _required_attribute(event, "EventDate", source, findings)
            hydrograph_start = _required_attribute(
                event, "EventDateStart", source, findings
            )
            hydrograph_end = _required_attribute(event, "EventDateEnd", source, findings)
            shape_set = _required_attribute(event, "ShapeSetName", source, findings)
            day_text = event.get("EventDayOfYear")
            sampled_day: int | None = None
            if day_text is not None:
                try:
                    sampled_day = int(day_text)
                except ValueError:
                    findings.append(
                        ParseFinding(
                            "warning",
                            f"Invalid EventDayOfYear: {day_text!r}",
                            SourceReference(
                                source,
                                element="Event",
                                attribute="EventDayOfYear",
                            ),
                        )
                    )
            location_elements = event.findall("./Location")
            locations = tuple(
                value
                for location in location_elements
                if (value := (location.get("Name") or "").strip())
            )
            event_types = tuple(
                value
                for location in location_elements
                if (value := (location.get("LocType") or "").strip())
            )
            if not locations:
                findings.append(
                    ParseFinding(
                        "warning",
                        f"Water year {water_year_number} event has no named locations",
                        SourceReference(source, element="Event"),
                    )
                )
            events.append(
                SamplingSeasonEvent(
                    water_year=water_year_number,
                    sampling_window_start=sampling_start,
                    sampling_window_end=sampling_end,
                    sampled_date=sampled_date,
                    sampled_day_of_year=sampled_day,
                    hydrograph_start=hydrograph_start,
                    hydrograph_end=hydrograph_end,
                    shape_set=shape_set,
                    locations=locations,
                    event_types=event_types,
                    stratification_weight=weight,
                    source=SourceReference(source, element="Event"),
                )
            )

    if not events:
        findings.append(
            ParseFinding(
                "error",
                "No HSX events were parsed",
                SourceReference(source, element="WaterYears"),
            )
        )

    result = SamplingSeasonLifecycleResult(
        realization=realization_number,
        lifecycle=lifecycle_number,
        sampler_name=(root.get("HSAlternative") or "").strip() or None,
        sampler_type=(root.get("Type") or "").strip() or None,
        sampling_method=(root.get("Method") or "").strip() or None,
        events=tuple(events),
        findings=tuple(findings),
        source=SourceReference(source, element="HSLifecycle"),
        snapshot=document.snapshot,
    )
    return ParsedDocument(document, result)


def parse_hsx(
    path: Path,
    realization: int | None = None,
    lifecycle: int | None = None,
) -> SamplingSeasonLifecycleResult:
    """Parse one HSX lifecycle result."""
    return parse_hsx_document(path, realization, lifecycle).value


def discover_hsx_results(run_root: Path) -> SamplingSeasonInventory:
    """Discover and parse HSX results beneath a metadata-resolved run root."""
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
    results: list[SamplingSeasonLifecycleResult] = []
    hsx_count = 0
    for lifecycle_dir in sorted(lifecycle_dirs):
        hsx_files = tuple(
            path
            for path in lifecycle_dir.glob("Hydrologic Sampling/*.hsx")
            if path.is_file()
        )
        hsx_count += len(hsx_files)
        if len(hsx_files) == 1:
            results.append(parse_hsx(hsx_files[0]))
            continue

        realization_number = _folder_number(lifecycle_dir, "realization")
        lifecycle_number = _folder_number(lifecycle_dir, "lifecycle")
        expected_path = lifecycle_dir / "Hydrologic Sampling"
        message = (
            "Hydrologic Sampling XML result is missing"
            if not hsx_files
            else f"Multiple HSX files found: {len(hsx_files)}"
        )
        results.append(
            SamplingSeasonLifecycleResult(
                realization=realization_number,
                lifecycle=lifecycle_number,
                sampler_name=None,
                sampler_type=None,
                sampling_method=None,
                events=(),
                findings=(
                    ParseFinding("error", message, SourceReference(expected_path)),
                ),
                source=SourceReference(expected_path),
            )
        )

    return SamplingSeasonInventory(
        run_root=root,
        realization_count=len(realization_dirs),
        lifecycle_count=len(lifecycle_dirs),
        hsx_count=hsx_count,
        complete_lifecycle_count=sum(result.is_complete for result in results),
        event_count=sum(len(result.events) for result in results),
        lifecycles=tuple(results),
    )
