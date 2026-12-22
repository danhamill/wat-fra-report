"""Read paired-data records from an existing HEC-DSS file without exposing writes."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from stat import S_ISREG
from typing import Any, Sequence

from hecdss import HecDss
from hecdss.hecdss import DSS_UNDEFINED_VALUE
from hecdss.record_type import RecordType


@dataclass(frozen=True)
class DssFileState:
    size: int
    modified_ns: int
    sha256: str


@dataclass(frozen=True)
class PairedDataRecord:
    pathname: str
    ordinates: tuple[float, ...]
    values: tuple[tuple[float | None, ...], ...]
    labels: tuple[str, ...]
    independent_units: str
    dependent_units: str
    independent_type: str
    dependent_type: str

    @property
    def ordinate_count(self) -> int:
        return len(self.ordinates)

    @property
    def curve_count(self) -> int:
        return len(self.values[0]) if self.values else 0

    @property
    def missing_value_count(self) -> int:
        return sum(value is None for row in self.values for value in row)


@dataclass(frozen=True)
class PairedDataReadResult:
    source: Path
    source_state: DssFileState
    records: tuple[PairedDataRecord, ...]


class DssReadError(Exception):
    """A structured failure while opening or reading an existing DSS file."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        source: Path,
        pathname: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.source = source
        self.pathname = pathname

    def to_dict(self) -> dict[str, str]:
        result = {
            "code": self.code,
            "message": self.message,
            "source": str(self.source),
        }
        if self.pathname is not None:
            result["pathname"] = self.pathname
        return result


def _file_digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _capture_file_state(path: Path) -> DssFileState:
    before = path.stat()
    digest = _file_digest(path)
    after = path.stat()
    if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns:
        raise DssReadError(
            "dss-file-changed",
            f"DSS file changed while its source state was being captured: {path}",
            source=path,
        )
    return DssFileState(after.st_size, after.st_mtime_ns, digest)


def is_dss_undefined(value: float) -> bool:
    """Return whether a native paired-data value is the HEC-DSS undefined sentinel."""
    return value == float(DSS_UNDEFINED_VALUE)


def _normalize_value(value: Any) -> float | None:
    normalized = float(value)
    return None if is_dss_undefined(normalized) else normalized


def _normalize_record(pathname: str, paired: object, source: Path) -> PairedDataRecord:
    ordinates_array = getattr(paired, "ordinates", None)
    values_array = getattr(paired, "values", None)
    ordinate_shape = tuple(getattr(ordinates_array, "shape", ()))
    value_shape = tuple(getattr(values_array, "shape", ()))
    if (
        ordinates_array is None
        or values_array is None
        or len(ordinate_shape) != 1
        or len(value_shape) != 2
        or ordinate_shape[0] == 0
        or value_shape[0] != ordinate_shape[0]
        or value_shape[1] == 0
    ):
        raise DssReadError(
            "dss-shape-invalid",
            "Invalid paired-data dimensions for "
            f"{pathname!r}: ordinates={ordinate_shape}, values={value_shape}",
            source=source,
            pathname=pathname,
        )

    labels = tuple(str(label) for label in getattr(paired, "labels", ()))
    if len(labels) != value_shape[1]:
        raise DssReadError(
            "dss-shape-invalid",
            "Paired-data curve-label count does not match its value columns for "
            f"{pathname!r}: labels={len(labels)}, curves={value_shape[1]}",
            source=source,
            pathname=pathname,
        )

    ordinates = tuple(float(value) for value in ordinates_array.tolist())
    values = tuple(
        tuple(_normalize_value(value) for value in row) for row in values_array.tolist()
    )
    return PairedDataRecord(
        pathname=pathname,
        ordinates=ordinates,
        values=values,
        labels=labels,
        independent_units=str(getattr(paired, "units_independent", "")),
        dependent_units=str(getattr(paired, "units_dependent", "")),
        independent_type=str(getattr(paired, "type_independent", "")),
        dependent_type=str(getattr(paired, "type_dependent", "")),
    )


def _read_records(
    source: Path,
    pathnames: tuple[str, ...],
    allow_missing: bool,
) -> tuple[PairedDataRecord, ...]:
    with HecDss(str(source)) as dss:
        catalog = dss.get_catalog()
        catalog_paths = {
            pathname.casefold(): pathname for pathname in catalog.uncondensed_paths
        }
        records: list[PairedDataRecord] = []
        for requested_path in pathnames:
            catalog_path = catalog_paths.get(requested_path.casefold())
            if catalog_path is None:
                if allow_missing:
                    continue
                raise DssReadError(
                    "dss-path-missing",
                    f"DSS pathname was not found in {source}: {requested_path}",
                    source=source,
                    pathname=requested_path,
                )
            if catalog.get_record_type(catalog_path) != RecordType.PairedData:
                raise DssReadError(
                    "dss-record-not-paired-data",
                    f"DSS pathname is not paired data: {catalog_path}",
                    source=source,
                    pathname=catalog_path,
                )

            paired = dss.get(catalog_path)
            if paired is None:
                raise DssReadError(
                    "dss-read-failed",
                    f"HEC-DSS returned no paired data for {catalog_path}",
                    source=source,
                    pathname=catalog_path,
                )
            records.append(_normalize_record(catalog_path, paired, source))
        return tuple(records)


def read_paired_data_records(
    dss_file: Path,
    pathnames: Sequence[str],
    *,
    allow_missing: bool = False,
) -> PairedDataReadResult:
    """Read requested paired records once and prove the existing DSS stayed stable."""
    source = dss_file.resolve()
    try:
        initial_stat = source.stat()
    except FileNotFoundError as error:
        raise DssReadError(
            "dss-file-missing",
            f"DSS file does not exist: {source}",
            source=source,
        ) from error
    except PermissionError as error:
        raise DssReadError(
            "dss-file-busy",
            f"DSS file cannot be accessed because it is locked or unavailable: {source}",
            source=source,
        ) from error
    except OSError as error:
        raise DssReadError(
            "dss-read-failed",
            f"Cannot inspect DSS file {source}: {error}",
            source=source,
        ) from error
    if not S_ISREG(initial_stat.st_mode):
        raise DssReadError(
            "dss-file-missing",
            f"DSS path is not a regular file: {source}",
            source=source,
        )

    if isinstance(pathnames, str):
        raise TypeError("DSS pathnames must be provided as a sequence, not one string")
    requested = tuple(pathnames)
    if not requested:
        raise ValueError("At least one DSS pathname is required")
    if any(not pathname.strip() for pathname in requested):
        raise ValueError("DSS pathnames must not be empty")
    folded = tuple(pathname.casefold() for pathname in requested)
    if len(set(folded)) != len(folded):
        raise ValueError("DSS pathnames must be unique")

    try:
        before = _capture_file_state(source)
    except DssReadError:
        raise
    except PermissionError as error:
        raise DssReadError(
            "dss-file-busy",
            f"DSS file cannot be accessed because it is locked or unavailable: {source}",
            source=source,
        ) from error
    except OSError as error:
        raise DssReadError(
            "dss-read-failed",
            f"Cannot capture DSS source state for {source}: {error}",
            source=source,
        ) from error

    pending_error: DssReadError | None = None
    records: tuple[PairedDataRecord, ...] = ()
    try:
        records = _read_records(source, requested, allow_missing)
    except DssReadError as error:
        pending_error = error
    except PermissionError as error:
        pending_error = DssReadError(
            "dss-file-busy",
            f"DSS file cannot be opened because it is locked or unavailable: {source}",
            source=source,
        )
        pending_error.__cause__ = error
    except Exception as error:
        pending_error = DssReadError(
            "dss-read-failed",
            f"Failed to read paired data from {source}: {error}",
            source=source,
        )
        pending_error.__cause__ = error

    try:
        after = _capture_file_state(source)
    except DssReadError:
        raise
    except OSError as error:
        raise DssReadError(
            "dss-file-changed",
            f"DSS file became unavailable after reading: {source}",
            source=source,
        ) from error

    if before != after:
        raise DssReadError(
            "dss-file-changed",
            f"DSS file changed while paired data was being read: {source}",
            source=source,
        ) from pending_error
    if pending_error is not None:
        raise pending_error

    return PairedDataReadResult(source, before, records)
