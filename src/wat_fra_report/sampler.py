"""Parser for HEC-WAT Hydrologic Sampling `.hs` configuration files."""

from __future__ import annotations

import math
from pathlib import Path
import xml.etree.ElementTree as ET

from wat_fra_report.models import (
    ConfiguredDistribution,
    HydrologicSamplerConfig,
    SamplingDuration,
    SamplingLocation,
    SamplingSeason,
    ShapeSet,
    SourceReference,
    StratificationSettings,
)
from wat_fra_report.source import ParsedDocument, read_source_document


class SamplerParseError(ValueError):
    """Raised when required Hydrologic Sampling configuration is invalid."""


_HEC_MISSING_LIMIT = -3.0e38


def _normalized_float(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        number = float(value)
    except ValueError as error:
        raise SamplerParseError(f"Invalid numeric value: {value!r}") from error
    if not math.isfinite(number) or number <= _HEC_MISSING_LIMIT:
        return None
    return number


def _required_float(element: ET.Element, attribute: str, source: Path) -> float:
    value = _normalized_float(element.get(attribute))
    if value is None:
        raise SamplerParseError(
            f"Missing required numeric {element.tag}.{attribute} in {source}"
        )
    return value


def _probabilities(element: ET.Element) -> tuple[float, ...]:
    values = {
        value
        for entry in element.findall("./ParticularProbabilities/Entry")
        if (value := _normalized_float(entry.get("Prob"))) is not None
    }
    return tuple(sorted(values))


def _parse_distributions(
    element: ET.Element,
    source: Path,
) -> tuple[ConfiguredDistribution, ...]:
    family = element.get("Distribution", "Unknown")
    equivalent_years = _normalized_float(element.get("EqYearsRecord"))
    randomize_skew = element.get("RandomizeSkew", "false").lower() == "true"
    probabilities = _probabilities(element)
    parsed: list[ConfiguredDistribution] = []

    distributions = element.find("./distributions")
    if distributions is None:
        return ()

    for duration_element in distributions:
        parameters_element = duration_element.find("./distributionParameters")
        if parameters_element is None:
            continue
        parameters = {
            name: _normalized_float(value)
            for name, value in parameters_element.attrib.items()
            if name not in {"Interpolation", "HasMinClip", "HasMaxClip"}
        }
        duration = SamplingDuration(
            name=duration_element.tag,
            granularity=duration_element.get("DurationGranul", "Unknown"),
            value=_required_float(duration_element, "DurationValue", source),
        )
        parsed.append(
            ConfiguredDistribution(
                family=family,
                duration=duration,
                parameters=parameters,
                particular_probabilities=probabilities,
                equivalent_years_record=equivalent_years,
                randomize_skew=randomize_skew,
                source=SourceReference(
                    source,
                    element=f"{element.tag}/distributions/{duration_element.tag}",
                ),
            )
        )
    return tuple(parsed)


def _parse_locations(hydro_events: ET.Element, source: Path) -> tuple[SamplingLocation, ...]:
    locations: list[SamplingLocation] = []
    for element in hydro_events.findall("./ArtLocationsPFF/LocationPFF"):
        name = element.get("CompPtName")
        if not name:
            raise SamplerParseError(f"LocationPFF lacks CompPtName in {source}")
        locations.append(
            SamplingLocation(
                name=name,
                parameter=element.get("Parameter", "Unknown"),
                kind="point_frequency_flow",
                distributions=_parse_distributions(element, source),
                source=SourceReference(source, element="LocationPFF"),
            )
        )

    for element in hydro_events.findall("./ArtFrequencyCurves/FrequencyCurve"):
        name = element.get("Watershed") or element.get("KeyLocation")
        if not name:
            raise SamplerParseError(f"FrequencyCurve lacks a location in {source}")
        locations.append(
            SamplingLocation(
                name=name,
                parameter=element.get("Parameter", "Precipitation"),
                kind="watershed_frequency_curve",
                distributions=_parse_distributions(element, source),
                source=SourceReference(source, element="FrequencyCurve"),
            )
        )
    return tuple(locations)


def _parse_shape_sets(hydro_events: ET.Element, source: Path) -> tuple[ShapeSet, ...]:
    parsed: list[ShapeSet] = []
    for collection in hydro_events.findall("./ShapeCollections/FlowShapeCollection"):
        location = collection.get("LocationEP", "")
        for element in collection.findall("./ArtShapeSets/ShapeSet"):
            files = tuple(
                entry.get("DSSFile", "")
                for entry in element.findall("./CompPtTable/Entry")
                if entry.get("DSSFile")
            )
            parsed.append(
                ShapeSet(
                    name=element.get("Name", ""),
                    location=location,
                    exceedance_minimum=_required_float(element, "FilterEPMin", source),
                    exceedance_maximum=_required_float(element, "FilterEPMax", source),
                    weight=_required_float(element, "Weight", source),
                    dss_files=files,
                    source=SourceReference(source, element="FlowShapeCollection/ShapeSet"),
                )
            )
    return tuple(parsed)


def _parse_stratification(
    root: ET.Element,
    source: Path,
) -> StratificationSettings | None:
    element = root.find("./StratificationSettings")
    if element is None:
        return None
    return StratificationSettings(
        distribution=element.get("StratificationDist"),
        location=element.get("StratificationLocTag"),
        first_bound=_normalized_float(element.get("StratificationFirstBound")),
        apply=element.get("ApplyStratification", "false").lower() == "true",
        source=SourceReference(source, element="StratificationSettings"),
    )


def parse_sampler_document(path: Path) -> ParsedDocument[HydrologicSamplerConfig]:
    """Parse Hydrologic Sampling configuration while preserving exact bytes."""
    try:
        document = read_source_document(path, xml=True)
    except FileNotFoundError as error:
        raise FileNotFoundError(
            f"Hydrologic Sampling file not found: {path.resolve()}"
        ) from error
    source = document.path
    try:
        root = ET.fromstring(document.content)
    except ET.ParseError as error:
        raise SamplerParseError(f"Invalid XML in {source}: {error}") from error
    if root.tag != "HydrologicSampling":
        raise SamplerParseError(
            f"Expected HydrologicSampling root in {source}, found {root.tag!r}"
        )

    season_windows = root.findall("./HydroSeasons/HydroSeason")
    season_events = root.findall("./SeasonHydroEvents/SeasonHydroEvent")
    probabilities = (
        _normalized_float(root.findtext("./ProbabilitySeasonOne")),
        _normalized_float(root.findtext("./ProbabilitySeasonTwo")),
    )
    seasons: list[SamplingSeason] = []
    for index, season_event in enumerate(season_events, start=1):
        hydro_events = season_event.find("./HydroEvents")
        if hydro_events is None:
            raise SamplerParseError(f"Season {index} lacks HydroEvents in {source}")
        window = season_windows[index - 1] if index <= len(season_windows) else None
        explicit_name = (season_event.findtext("./SeasonName") or "").strip()
        seasons.append(
            SamplingSeason(
                index=index,
                name=explicit_name or f"Season {index}",
                start=window.get("Start") if window is not None else None,
                end=window.get("End") if window is not None else None,
                shape=window.get("SeasonShape") if window is not None else None,
                probability=probabilities[index - 1] if index <= len(probabilities) else None,
                method=hydro_events.get("Method", "Unknown"),
                locations=_parse_locations(hydro_events, source),
                shape_sets=_parse_shape_sets(hydro_events, source),
            )
        )

    hydro_rate = root.find("./HydroRate")
    return ParsedDocument(
        document,
        HydrologicSamplerConfig(
            name=root.get("Name", source.stem),
            version=(root.findtext("./Version") or "").strip() or None,
            sampling_type=root.get("Type", "Unknown"),
            modality=hydro_rate.get("Modality") if hydro_rate is not None else None,
            sampled_season=(root.findtext("./SampledSeason") or "").strip() or None,
            seasons=tuple(seasons),
            source=SourceReference(source, element="HydrologicSampling"),
            stratification=_parse_stratification(root, source),
        ),
    )


def parse_sampler(path: Path) -> HydrologicSamplerConfig:
    """Parse one Hydrologic Sampling configuration file."""
    return parse_sampler_document(path).value
