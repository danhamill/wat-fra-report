"""Normalized Phase 1 inventory models."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from wat_fra_report.source import SourceSnapshot


@dataclass(frozen=True)
class SourceReference:
    path: Path
    element: str | None = None
    attribute: str | None = None
    line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["path"] = str(self.path)
        return result


@dataclass(frozen=True)
class ModelAlternative:
    program: str
    name: str
    file: str
    source: SourceReference

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class RunPathCandidate:
    path: str
    origin: str


@dataclass(frozen=True)
class SamplingDuration:
    name: str
    granularity: str
    value: float
    probability: float | None = None


@dataclass(frozen=True)
class ConfiguredDistribution:
    family: str
    duration: SamplingDuration
    parameters: dict[str, float | None]
    particular_probabilities: tuple[float, ...]
    equivalent_years_record: float | None
    randomize_skew: bool
    source: SourceReference

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class SamplingLocation:
    name: str
    parameter: str
    kind: str
    distributions: tuple[ConfiguredDistribution, ...]
    source: SourceReference

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "parameter": self.parameter,
            "kind": self.kind,
            "distributions": [item.to_dict() for item in self.distributions],
            "source": self.source.to_dict(),
        }


@dataclass(frozen=True)
class ShapeSet:
    name: str
    location: str
    exceedance_minimum: float
    exceedance_maximum: float
    weight: float
    dss_files: tuple[str, ...]
    source: SourceReference

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class SamplingSeason:
    index: int
    name: str
    start: str | None
    end: str | None
    shape: str | None
    probability: float | None
    method: str
    locations: tuple[SamplingLocation, ...]
    shape_sets: tuple[ShapeSet, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "start": self.start,
            "end": self.end,
            "shape": self.shape,
            "probability": self.probability,
            "method": self.method,
            "locations": [item.to_dict() for item in self.locations],
            "shape_sets": [item.to_dict() for item in self.shape_sets],
        }


@dataclass(frozen=True)
class StratificationSettings:
    distribution: str | None
    location: str | None
    first_bound: float | None
    apply: bool
    source: SourceReference

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class HydrologicSamplerConfig:
    name: str
    version: str | None
    sampling_type: str
    modality: str | None
    sampled_season: str | None
    seasons: tuple[SamplingSeason, ...]
    source: SourceReference
    stratification: StratificationSettings | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "sampling_type": self.sampling_type,
            "modality": self.modality,
            "sampled_season": self.sampled_season,
            "seasons": [item.to_dict() for item in self.seasons],
            "stratification": (
                self.stratification.to_dict() if self.stratification else None
            ),
            "source": self.source.to_dict(),
        }


@dataclass(frozen=True)
class ParseFinding:
    severity: str
    message: str
    source: SourceReference

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class RealizedDistribution:
    location: str
    family: str
    duration: str
    parameters: dict[str, float | None]
    source: SourceReference

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class HydrologicEvent:
    water_year: int
    start: str
    end: str
    exceedance_probability: float
    shape_set: str
    event_type: str
    location: str
    magnitude: float
    duration: str | None
    stratification_weight: float | None
    source: SourceReference
    scaling_target: float | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class LifecycleResult:
    realization: int
    lifecycle: int
    sampler_name: str | None
    sampler_type: str | None
    sampling_method: str | None
    distributions: tuple[RealizedDistribution, ...]
    events: tuple[HydrologicEvent, ...]
    findings: tuple[ParseFinding, ...]
    source: SourceReference
    snapshot: SourceSnapshot | None = None

    @property
    def is_complete(self) -> bool:
        return bool(self.events) and not any(
            finding.severity == "error" for finding in self.findings
        )

    def to_dict(self, include_events: bool = True) -> dict[str, Any]:
        result = {
            "realization": self.realization,
            "lifecycle": self.lifecycle,
            "sampler_name": self.sampler_name,
            "sampler_type": self.sampler_type,
            "sampling_method": self.sampling_method,
            "distributions": [item.to_dict() for item in self.distributions],
            "event_count": len(self.events),
            "findings": [item.to_dict() for item in self.findings],
            "is_complete": self.is_complete,
            "source": self.source.to_dict(),
        }
        if include_events:
            result["events"] = [item.to_dict() for item in self.events]
        return result


@dataclass(frozen=True)
class ResultInventory:
    run_root: Path
    realization_count: int
    lifecycle_count: int
    hsr_count: int
    complete_lifecycle_count: int
    event_count: int
    lifecycles: tuple[LifecycleResult, ...]

    def to_dict(self, include_events: bool = False) -> dict[str, Any]:
        return {
            "run_root": str(self.run_root),
            "realization_count": self.realization_count,
            "lifecycle_count": self.lifecycle_count,
            "hsr_count": self.hsr_count,
            "complete_lifecycle_count": self.complete_lifecycle_count,
            "event_count": self.event_count,
            "lifecycles": [
                item.to_dict(include_events=include_events) for item in self.lifecycles
            ],
        }


@dataclass(frozen=True)
class SamplingSeasonEvent:
    water_year: int
    sampling_window_start: str
    sampling_window_end: str
    sampled_date: str
    sampled_day_of_year: int | None
    hydrograph_start: str
    hydrograph_end: str
    shape_set: str
    locations: tuple[str, ...]
    event_types: tuple[str, ...]
    stratification_weight: float | None
    source: SourceReference

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class SamplingSeasonLifecycleResult:
    realization: int
    lifecycle: int
    sampler_name: str | None
    sampler_type: str | None
    sampling_method: str | None
    events: tuple[SamplingSeasonEvent, ...]
    findings: tuple[ParseFinding, ...]
    source: SourceReference
    snapshot: SourceSnapshot | None = None

    @property
    def is_complete(self) -> bool:
        return bool(self.events) and not any(
            finding.severity == "error" for finding in self.findings
        )

    def to_dict(self, include_events: bool = True) -> dict[str, Any]:
        result = {
            "realization": self.realization,
            "lifecycle": self.lifecycle,
            "sampler_name": self.sampler_name,
            "sampler_type": self.sampler_type,
            "sampling_method": self.sampling_method,
            "event_count": len(self.events),
            "findings": [item.to_dict() for item in self.findings],
            "is_complete": self.is_complete,
            "source": self.source.to_dict(),
        }
        if include_events:
            result["events"] = [item.to_dict() for item in self.events]
        return result


@dataclass(frozen=True)
class SamplingSeasonInventory:
    run_root: Path
    realization_count: int
    lifecycle_count: int
    hsx_count: int
    complete_lifecycle_count: int
    event_count: int
    lifecycles: tuple[SamplingSeasonLifecycleResult, ...]

    def to_dict(self, include_events: bool = False) -> dict[str, Any]:
        return {
            "run_root": str(self.run_root),
            "realization_count": self.realization_count,
            "lifecycle_count": self.lifecycle_count,
            "hsx_count": self.hsx_count,
            "complete_lifecycle_count": self.complete_lifecycle_count,
            "event_count": self.event_count,
            "lifecycles": [
                item.to_dict(include_events=include_events) for item in self.lifecycles
            ],
        }


@dataclass(frozen=True)
class ValidationFinding:
    severity: str
    code: str
    message: str
    source: SourceReference
    realization: int | None = None
    lifecycle: int | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class RunQualitySummary:
    errors: int
    warnings: int
    information: int
    findings: tuple[ValidationFinding, ...]

    @property
    def is_valid(self) -> bool:
        return self.errors == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "information": self.information,
            "findings": [item.to_dict() for item in self.findings],
        }


@dataclass(frozen=True)
class DssOutputDeclaration:
    owner_program: str
    owner_name: str
    element_tag: str
    source: SourceReference
    output_class: str | None = None
    plugin: str | None = None
    name: str | None = None
    description: str | None = None
    units: str | None = None
    dss_file: str | None = None
    dss_path: str | None = None
    x_parameter: str | None = None
    x_units: str | None = None
    y_parameter: str | None = None
    y_units: str | None = None
    y_type: str | None = None
    label: str | None = None
    statistic: str | None = None
    data_location_name: str | None = None
    source_file: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["source"] = self.source.to_dict()
        return result


@dataclass(frozen=True)
class SimulationConfig:
    name: str
    f_part: str
    configured_realizations: int
    configured_lifecycles: int
    years_in_realization: int
    has_computed: bool
    compute_error: bool
    model_alternatives: tuple[ModelAlternative, ...]
    hydrologic_sampler: ModelAlternative
    run_path_candidates: tuple[RunPathCandidate, ...] = field(default_factory=tuple)
    source: SourceReference | None = None
    frequency_outputs: tuple[DssOutputDeclaration, ...] = field(default_factory=tuple)
    output_variables: tuple[DssOutputDeclaration, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "f_part": self.f_part,
            "configured_realizations": self.configured_realizations,
            "configured_lifecycles": self.configured_lifecycles,
            "years_in_realization": self.years_in_realization,
            "has_computed": self.has_computed,
            "compute_error": self.compute_error,
            "model_alternatives": [item.to_dict() for item in self.model_alternatives],
            "hydrologic_sampler": self.hydrologic_sampler.to_dict(),
            "run_path_candidates": [asdict(item) for item in self.run_path_candidates],
            "source": self.source.to_dict() if self.source else None,
            "frequency_outputs": [item.to_dict() for item in self.frequency_outputs],
            "output_variables": [item.to_dict() for item in self.output_variables],
        }
