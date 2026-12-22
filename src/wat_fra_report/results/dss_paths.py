"""Parse and generate aggregate HEC-WAT DSS pathnames."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath


class DssPathMetadataError(ValueError):
    """Raised when `.simulation` DSS path metadata is invalid or inconsistent."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class WatRunIdentity:
    alternative: str
    analysis_period: str

    def __str__(self) -> str:
        return f"{self.alternative}:{self.analysis_period}"


@dataclass(frozen=True)
class AggregateDssFPart:
    realization_index: int
    index_width: int
    run_identity: WatRunIdentity
    record_context: str

    def for_realization(self, realization_index: int) -> str:
        if realization_index < 0:
            raise DssPathMetadataError(
                "dss-realization-index-invalid",
                f"DSS realization index must be non-negative, found {realization_index}",
            )
        encoded_index = f"{realization_index:0{self.index_width}d}"
        return f"C:{encoded_index}|{self.record_context}"


@dataclass(frozen=True)
class DssPathname:
    a: str
    b: str
    c: str
    d: str
    e: str
    f: str

    @property
    def parts(self) -> tuple[str, str, str, str, str, str]:
        return (self.a, self.b, self.c, self.d, self.e, self.f)

    def with_f_part(self, f_part: str) -> DssPathname:
        return DssPathname(self.a, self.b, self.c, self.d, self.e, f_part)

    def __str__(self) -> str:
        return f"/{'/'.join(self.parts)}/"


@dataclass(frozen=True)
class RealizationDssPath:
    realization_index: int
    realization_number: int
    pathname: DssPathname

    @property
    def dss_path(self) -> str:
        return str(self.pathname)


def parse_wat_run_identity(value: str) -> WatRunIdentity:
    """Parse `<HEC-WAT-alternative>:<analysis-period>` metadata."""
    parts = value.split(":")
    if len(parts) != 2 or not all(part.strip() for part in parts):
        raise DssPathMetadataError(
            "dss-run-identity-invalid",
            "Expected HEC-WAT run identity "
            f"'<alternative>:<analysis-period>', found {value!r}",
        )
    return WatRunIdentity(parts[0].strip(), parts[1].strip())


def parse_aggregate_f_part(value: str) -> AggregateDssFPart:
    """Parse the aggregate DSS realization context stored in a pathname F-part."""
    sections = value.split("|")
    if len(sections) != 2:
        raise DssPathMetadataError(
            "dss-f-part-invalid",
            "Expected aggregate DSS F-part "
            f"'C:<index>|<alternative>:<analysis-period>[:<record-context>]', found {value!r}",
        )

    index_section, record_context = sections
    if not index_section.startswith("C:"):
        raise DssPathMetadataError(
            "dss-f-part-invalid",
            f"Expected aggregate DSS F-part index prefix 'C:', found {value!r}",
        )
    encoded_index = index_section[2:]
    if not encoded_index or not encoded_index.isascii() or not encoded_index.isdigit():
        raise DssPathMetadataError(
            "dss-f-part-invalid",
            f"Expected a numeric aggregate DSS realization index, found {value!r}",
        )

    context_parts = record_context.split(":", 2)
    run_identity = parse_wat_run_identity(":".join(context_parts[:2]))
    if len(context_parts) == 3 and not context_parts[2].strip():
        raise DssPathMetadataError(
            "dss-f-part-invalid",
            f"Expected non-empty aggregate DSS record context after the run identity, found {value!r}",
        )
    return AggregateDssFPart(
        realization_index=int(encoded_index),
        index_width=len(encoded_index),
        run_identity=run_identity,
        record_context=record_context,
    )


def parse_dss_pathname(value: str) -> DssPathname:
    """Parse a slash-delimited six-part DSS pathname without normalizing its text."""
    if not value.startswith("/") or not value.endswith("/"):
        raise DssPathMetadataError(
            "dss-path-invalid",
            f"Expected DSS pathname to start and end with '/', found {value!r}",
        )
    parts = value[1:-1].split("/")
    if len(parts) != 6:
        raise DssPathMetadataError(
            "dss-path-invalid",
            f"Expected six DSS pathname parts, found {len(parts)} in {value!r}",
        )
    return DssPathname(*parts)


def generate_realization_pathnames(
    template: str,
    configured_realizations: int,
    simulation_f_part: str,
) -> tuple[RealizationDssPath, ...]:
    """Expand one declared aggregate pathname across configured realizations."""
    if configured_realizations <= 0:
        raise DssPathMetadataError(
            "dss-realization-count-invalid",
            "Configured realization count must be positive, "
            f"found {configured_realizations}",
        )

    pathname = parse_dss_pathname(template)
    template_f_part = parse_aggregate_f_part(pathname.f)
    simulation_identity = parse_wat_run_identity(simulation_f_part)
    if template_f_part.run_identity != simulation_identity:
        raise DssPathMetadataError(
            "dss-run-identity-mismatch",
            "Aggregate DSS pathname run identity "
            f"{str(template_f_part.run_identity)!r} does not match simulation FPart "
            f"{simulation_f_part!r}",
        )
    if template_f_part.realization_index >= configured_realizations:
        raise DssPathMetadataError(
            "dss-realization-index-invalid",
            "Template realization index "
            f"{template_f_part.realization_index} is outside configured range "
            f"0..{configured_realizations - 1}",
        )

    return tuple(
        RealizationDssPath(
            realization_index=index,
            realization_number=index + 1,
            pathname=pathname.with_f_part(template_f_part.for_realization(index)),
        )
        for index in range(configured_realizations)
    )


def generate_output_variable_pathnames(
    template: str,
    configured_realizations: int,
    simulation_f_part: str,
) -> tuple[RealizationDssPath, ...]:
    """Expand one declared `Output Variable` pathname across realizations."""
    pathname = parse_dss_pathname(template)
    if pathname.d.casefold() != "output variable":
        raise DssPathMetadataError(
            "dss-path-purpose-invalid",
            "Expected an 'Output Variable' D-part, "
            f"found {pathname.d!r}",
        )
    return generate_realization_pathnames(
        template,
        configured_realizations,
        simulation_f_part,
    )


def derive_frequency_thin_pathname(
    realization_template: str,
    simulation_f_part: str,
) -> DssPathname:
    """Derive the all-realization `Frequency Thin` path from a declared path."""
    pathname = parse_dss_pathname(realization_template)
    if pathname.d.casefold() != "frequency":
        raise DssPathMetadataError(
            "dss-path-purpose-invalid",
            "Expected a realization-specific 'Frequency' D-part, "
            f"found {pathname.d!r}",
        )

    realization_f_part = parse_aggregate_f_part(pathname.f)
    simulation_identity = parse_wat_run_identity(simulation_f_part)
    if realization_f_part.run_identity != simulation_identity:
        raise DssPathMetadataError(
            "dss-run-identity-mismatch",
            "Aggregate DSS pathname run identity "
            f"{str(realization_f_part.run_identity)!r} does not match simulation FPart "
            f"{simulation_f_part!r}",
        )

    return DssPathname(
        pathname.a,
        pathname.b,
        pathname.c,
        "Frequency Thin",
        pathname.e,
        realization_f_part.record_context,
    )


def derive_frequency_bound_pathnames(thin_path: DssPathname) -> tuple[DssPathname, DssPathname]:
    """Keep the declared aggregate context and change only the record purpose."""
    return (
        DssPathname(thin_path.a, thin_path.b, thin_path.c, "Frequency 05", thin_path.e, thin_path.f),
        DssPathname(thin_path.a, thin_path.b, thin_path.c, "Frequency 95", thin_path.e, thin_path.f),
    )


def resolve_aggregate_dss_file(
    study: Path,
    metadata_path: str,
    run_identity: WatRunIdentity,
) -> Path:
    """Resolve and validate a study-relative aggregate DSS metadata path."""
    normalized = metadata_path.strip().replace("\\", "/")
    posix_path = PurePosixPath(normalized)
    if (
        not normalized
        or posix_path.is_absolute()
        or PureWindowsPath(normalized).is_absolute()
        or ".." in posix_path.parts
    ):
        raise DssPathMetadataError(
            "dss-file-invalid",
            f"Aggregate DSS path must be study-relative, found {metadata_path!r}",
        )
    if posix_path.suffix.lower() != ".dss":
        raise DssPathMetadataError(
            "dss-file-invalid",
            f"Aggregate DSS path must name a .dss file, found {metadata_path!r}",
        )

    try:
        runs_index = next(
            index
            for index, part in enumerate(posix_path.parts)
            if part.lower() == "runs"
        )
    except StopIteration as error:
        raise DssPathMetadataError(
            "dss-file-invalid",
            f"Aggregate DSS path has no runs directory: {metadata_path!r}",
        ) from error

    if len(posix_path.parts) < runs_index + 4:
        raise DssPathMetadataError(
            "dss-file-invalid",
            "Aggregate DSS path must contain alternative, analysis-period, and "
            f"filename components: {metadata_path!r}",
        )
    path_identity = WatRunIdentity(
        posix_path.parts[runs_index + 1], posix_path.parts[runs_index + 2]
    )
    if path_identity != run_identity:
        raise DssPathMetadataError(
            "dss-run-identity-mismatch",
            "Aggregate DSS file run identity "
            f"{str(path_identity)!r} does not match {str(run_identity)!r}",
        )

    study_root = study.resolve()
    resolved = study_root.joinpath(*posix_path.parts).resolve()
    if not resolved.is_relative_to(study_root):
        raise DssPathMetadataError(
            "dss-file-invalid",
            f"Aggregate DSS path resolves outside the study: {metadata_path!r}",
        )
    return resolved
