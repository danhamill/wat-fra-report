"""Parser and discovery helpers for HEC-WAT simulation files."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
import xml.etree.ElementTree as ET

from wat_fra_report.models import (
    DssOutputDeclaration,
    ModelAlternative,
    RunPathCandidate,
    SimulationConfig,
    SourceReference,
)
from wat_fra_report.source import ParsedDocument, read_source_document


class SimulationParseError(ValueError):
    """Raised when required simulation metadata is absent or invalid."""


def _required(element: ET.Element, attribute: str, source: Path) -> str:
    value = element.get(attribute)
    if value is None or not value.strip():
        raise SimulationParseError(
            f"Missing required {element.tag}.{attribute} in {source}"
        )
    return value.strip()


def _integer(element: ET.Element, attribute: str, source: Path) -> int:
    value = _required(element, attribute, source)
    try:
        return int(value)
    except ValueError as error:
        raise SimulationParseError(
            f"Invalid integer {element.tag}.{attribute}={value!r} in {source}"
        ) from error


def _boolean(element: ET.Element, attribute: str, source: Path) -> bool:
    value = _required(element, attribute, source).lower()
    if value not in {"true", "false"}:
        raise SimulationParseError(
            f"Invalid boolean {element.tag}.{attribute}={value!r} in {source}"
        )
    return value == "true"


def _alternative(element: ET.Element, source: Path) -> ModelAlternative:
    return ModelAlternative(
        program=_required(element, "Program", source),
        name=_required(element, "Name", source),
        file=_required(element, "File", source),
        source=SourceReference(source, element=element.tag),
    )


def _optional_attribute(element: ET.Element, attribute: str) -> str | None:
    value = element.get(attribute)
    if value is None:
        return None
    normalized = value.strip()
    return normalized or None


def _optional_child_text(element: ET.Element, tag: str) -> str | None:
    child = element.find(f"./{tag}")
    if child is None or child.text is None:
        return None
    normalized = child.text.strip()
    return normalized or None


def _dss_outputs(
    owners: tuple[ET.Element, ...], source: Path, container: str
) -> tuple[DssOutputDeclaration, ...]:
    declarations: list[DssOutputDeclaration] = []
    for owner in owners:
        owner_program = _required(owner, "Program", source)
        owner_name = _required(owner, "Name", source)
        for element in owner.findall(f"./{container}/*"):
            declarations.append(
                DssOutputDeclaration(
                    owner_program=owner_program,
                    owner_name=owner_name,
                    element_tag=element.tag,
                    source=SourceReference(source, element=element.tag),
                    output_class=_optional_attribute(element, "Class"),
                    plugin=_optional_attribute(element, "Plugin"),
                    name=_optional_attribute(element, "Name"),
                    description=_optional_attribute(element, "Description"),
                    units=_optional_attribute(element, "Units"),
                    dss_file=_optional_attribute(element, "pdcFileName"),
                    dss_path=_optional_attribute(element, "pdcDSSPath"),
                    x_parameter=_optional_attribute(element, "pdcXParam"),
                    x_units=_optional_attribute(element, "pdcXUnits"),
                    y_parameter=_optional_attribute(element, "pdcYParam"),
                    y_units=_optional_attribute(element, "pdcYUnits"),
                    y_type=_optional_attribute(element, "pdcYType"),
                    label=_optional_attribute(element, "pdcLabel"),
                    statistic=_optional_child_text(element, "Statistic"),
                    data_location_name=_optional_child_text(
                        element, "DataLocationName"
                    ),
                    source_file=_optional_child_text(element, "SrcFile"),
                )
            )
    return tuple(declarations)


def _normalize_metadata_path(value: str) -> str:
    return str(PurePosixPath(value.replace("\\", "/")))


def _run_root_from_path(value: str) -> str | None:
    path = PurePosixPath(_normalize_metadata_path(value))
    parts = path.parts
    try:
        runs_index = next(
            index for index, part in enumerate(parts) if part.lower() == "runs"
        )
    except StopIteration:
        return None
    if len(parts) < runs_index + 3:
        return None
    return str(PurePosixPath(*parts[: runs_index + 3]))


def _run_path_candidates(root: ET.Element) -> tuple[RunPathCandidate, ...]:
    found: dict[str, RunPathCandidate] = {}

    for event in root.findall(".//SimulationEvent"):
        for attribute in ("LifecyclePath", "Path"):
            value = event.get(attribute)
            if value and (run_root := _run_root_from_path(value)):
                found.setdefault(
                    run_root,
                    RunPathCandidate(run_root, f"SimulationEvent.{attribute}"),
                )

    for element in root.iter():
        for attribute in ("pdcFileName",):
            value = element.get(attribute)
            if value and (run_root := _run_root_from_path(value)):
                found.setdefault(
                    run_root,
                    RunPathCandidate(run_root, f"{element.tag}.{attribute}"),
                )
        if element.tag == "SrcFile" and element.text:
            if run_root := _run_root_from_path(element.text.strip()):
                found.setdefault(
                    run_root,
                    RunPathCandidate(run_root, "SrcFile"),
                )

    return tuple(found.values())


def parse_simulation_document(path: Path) -> ParsedDocument[SimulationConfig]:
    """Parse a simulation while preserving its exact source bytes."""
    try:
        document = read_source_document(path, xml=True)
    except FileNotFoundError as error:
        raise FileNotFoundError(f"Simulation file not found: {path.resolve()}") from error
    source = document.path

    try:
        root = ET.fromstring(document.content)
    except ET.ParseError as error:
        raise SimulationParseError(f"Invalid XML in {source}: {error}") from error

    if root.tag != "WatSimulation":
        raise SimulationParseError(
            f"Expected WatSimulation root in {source}, found {root.tag!r}"
        )

    model_alternative_elements = tuple(root.findall("./ModelAlternatives/*"))
    model_alternatives = tuple(
        _alternative(element, source) for element in model_alternative_elements
    )
    sampler_element = root.find("./HydrologicEventAlt/ModelAlternative")
    if sampler_element is None:
        raise SimulationParseError(
            f"Missing HydrologicEventAlt/ModelAlternative in {source}"
        )
    hydrologic_sampler = _alternative(sampler_element, source)
    if hydrologic_sampler.program != "Hydrologic Sampling":
        raise SimulationParseError(
            "HydrologicEventAlt does not reference a Hydrologic Sampling alternative "
            f"in {source}: {hydrologic_sampler.program!r}"
        )

    return ParsedDocument(
        document,
        SimulationConfig(
            name=_required(root, "SimulationName", source),
            f_part=_required(root, "FPart", source),
            configured_realizations=_integer(root, "NumRealizations", source),
            configured_lifecycles=_integer(root, "NumLifeCycles", source),
            years_in_realization=_integer(root, "YearsInRealization", source),
            has_computed=_boolean(root, "HasComputed", source),
            compute_error=_boolean(root, "ComputeError", source),
            model_alternatives=model_alternatives,
            hydrologic_sampler=hydrologic_sampler,
            run_path_candidates=_run_path_candidates(root),
            source=SourceReference(source, element="WatSimulation"),
            frequency_outputs=_dss_outputs(
                (*model_alternative_elements, sampler_element),
                source,
                "FrequencyOutputVariables",
            ),
            output_variables=_dss_outputs(
                (*model_alternative_elements, sampler_element),
                source,
                "OutputVariables",
            ),
        ),
    )


def parse_simulation(path: Path) -> SimulationConfig:
    """Parse one explicitly selected HEC-WAT `.simulation` XML file."""
    return parse_simulation_document(path).value


def resolve_study_path(study: Path, referenced_path: str) -> Path:
    """Resolve a simulation-relative model path against the study root."""
    return study.resolve().joinpath(*PurePosixPath(referenced_path).parts)
