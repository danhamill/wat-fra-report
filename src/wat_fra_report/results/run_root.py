"""Shared metadata-driven run-root resolution."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable


class RunRootResolutionError(ValueError):
    """Raised when run metadata does not identify one unambiguous result root."""


def resolve_run_root(study: Path, candidates: Iterable[str]) -> Path:
    """Select the single existing metadata-derived run root."""
    resolved_study = study.resolve()
    existing = {
        resolved_study.joinpath(*Path(candidate).parts).resolve()
        for candidate in candidates
        if resolved_study.joinpath(*Path(candidate).parts).is_dir()
    }
    if not existing:
        raise FileNotFoundError("No metadata-derived run root exists")
    if len(existing) > 1:
        paths = ", ".join(str(path) for path in sorted(existing))
        raise RunRootResolutionError(
            f"Conflicting metadata-derived run roots: {paths}"
        )
    return existing.pop()
