from __future__ import annotations

from dataclasses import dataclass, replace
import json
from pathlib import Path
import sys
from typing import Mapping

import pytest

from wat_fra_report.archive import archive_report
from wat_fra_report.source import read_source_document
from wat_fra_report.reports import (
    PreparedReport,
    ReportSelection,
    ReportSource,
    get_report_definition,
    report_definitions,
)


@dataclass(frozen=True)
class _SimulationOnlyReport:
    renderer_revision: int
    id: str = "simulation-only"
    display_name: str = "Simulation Only Report"
    schema_version: int = 1

    def prepare(self, selection: ReportSelection) -> PreparedReport:
        source = selection.simulation_file.resolve()
        return PreparedReport(
            report_id=self.id,
            study=selection.study.resolve(),
            simulation_name=source.stem,
            run_root=selection.study / "runs" / source.stem,
            sources=(
                ReportSource(
                    source,
                    "simulation_configuration",
                    f"simulation/{source.name}",
                    f"sources/simulation/{source.name}",
                    snapshot=read_source_document(source).snapshot,
                ),
            ),
            coverage={},
            quality={"is_valid": True},
            is_valid=True,
            payload=None,
        )

    def render(
        self,
        prepared: PreparedReport,
        archive_metadata: Mapping[str, str] | None = None,
    ) -> str:
        return f"<!doctype html><title>{self.display_name}</title>"


def test_registry_exposes_named_sampler_report() -> None:
    definitions = report_definitions()

    assert [definition.id for definition in definitions] == [
        "hydrologic-sampler-statistics",
        "output-variable-report",
        "sampling-season",
    ]
    assert get_report_definition(definitions[0].id) is definitions[0]
    with pytest.raises(ValueError, match="Unknown report type"):
        get_report_definition("unknown")


def test_generic_archive_does_not_require_sampler_or_hsr_sources(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "wat" / "sims" / "Only.simulation"
    simulation_file.parent.mkdir(parents=True)
    simulation_file.write_text("Name=Only\n", encoding="utf-8")
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = definition.prepare(ReportSelection(study, simulation_file))

    archived = archive_report(tmp_path / "reports", definition, prepared)
    manifest = json.loads(archived.manifest.read_text(encoding="utf-8"))

    assert archived.report.is_file()
    assert archived.report_type == "simulation-only"
    assert archived.report.parent.parent.name == "simulation-only"
    assert [source["role"] for source in manifest["sources"]] == [
        "simulation_configuration"
    ]
    assert not list(study.rglob("*.hs"))
    assert not list(study.rglob("*.hsr"))


def test_archive_rejects_configuration_changed_after_preparation(tmp_path: Path) -> None:
    study = tmp_path / "study"
    study.mkdir()
    simulation_file = study / "Only.simulation"
    simulation_file.write_bytes(b"Name=Only\n")
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = definition.prepare(ReportSelection(study, simulation_file))
    simulation_file.write_bytes(b"Name=Else\n")
    archive_root = tmp_path / "reports"

    with pytest.raises(ValueError, match="Archive source changed after preparation"):
        archive_report(archive_root, definition, prepared)

    assert not list(archive_root.rglob("manifest.json"))
    assert not list(archive_root.rglob(".building-*"))


def test_renderer_revision_changes_bundle_but_not_state_identity(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "Only.simulation"
    study.mkdir()
    simulation_file.write_text("Name=Only\n", encoding="utf-8")
    selection = ReportSelection(study, simulation_file)
    first_definition = _SimulationOnlyReport(renderer_revision=1)
    second_definition = _SimulationOnlyReport(renderer_revision=2)

    first = archive_report(
        tmp_path / "reports",
        first_definition,
        first_definition.prepare(selection),
    )
    second = archive_report(
        tmp_path / "reports",
        second_definition,
        second_definition.prepare(selection),
    )

    assert first.state_fingerprint == second.state_fingerprint
    assert first.bundle_fingerprint != second.bundle_fingerprint
    assert first.report != second.report


def test_archive_rejects_prepared_report_for_another_definition(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "Only.simulation"
    study.mkdir()
    simulation_file.write_text("Name=Only\n", encoding="utf-8")
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = replace(
        definition.prepare(ReportSelection(study, simulation_file)),
        report_id="different-report",
    )

    with pytest.raises(ValueError, match="does not belong"):
        archive_report(tmp_path / "reports", definition, prepared)


def test_archive_rejects_incomplete_existing_bundle(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "Only.simulation"
    study.mkdir()
    simulation_file.write_text("Name=Only\n", encoding="utf-8")
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = definition.prepare(ReportSelection(study, simulation_file))
    archived = archive_report(tmp_path / "reports", definition, prepared)
    archived.report.unlink()

    with pytest.raises(FileExistsError, match="Incomplete archive bundle"):
        archive_report(tmp_path / "reports", definition, prepared)


def test_catalog_ignores_malformed_bundle_manifests(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "Only.simulation"
    study.mkdir()
    simulation_file.write_text("Name=Only\n", encoding="utf-8")
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = definition.prepare(ReportSelection(study, simulation_file))
    archived = archive_report(tmp_path / "reports", definition, prepared)
    malformed = archived.report.parent.parent / "run-malformed" / "manifest.json"
    malformed.parent.mkdir()
    malformed.write_text("{not json", encoding="utf-8")

    reused = archive_report(tmp_path / "reports", definition, prepared)
    catalog = json.loads(reused.catalog_json.read_text(encoding="utf-8"))

    assert len(catalog["snapshots"]) == 1
    assert catalog["snapshots"][0]["bundle_fingerprint"] == archived.bundle_fingerprint


def test_archive_rejects_output_inside_external_run_root(tmp_path: Path) -> None:
    study = tmp_path / "study"
    run_root = tmp_path / "external-runs" / "Only"
    simulation_file = study / "Only.simulation"
    study.mkdir()
    run_root.mkdir(parents=True)
    simulation_file.write_text("Name=Only\n", encoding="utf-8")
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = replace(
        definition.prepare(ReportSelection(study, simulation_file)),
        run_root=run_root,
    )

    with pytest.raises(ValueError, match="disposable run directory"):
        archive_report(run_root / "reports", definition, prepared)


def test_archive_rejects_derived_directory_link_into_study(tmp_path: Path) -> None:
    study = tmp_path / "study"
    study.mkdir()
    simulation_file = study / "Only.simulation"
    simulation_file.write_bytes(b"Name=Only\n")
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = definition.prepare(ReportSelection(study, simulation_file))
    archive_root = tmp_path / "reports"
    archive_root.mkdir()
    link = archive_root / study.name
    try:
        if sys.platform == "win32":
            from _winapi import CreateJunction  # type: ignore[attr-defined]

            CreateJunction(str(study), str(link))
        else:
            link.symlink_to(study, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"Directory links are unavailable: {error}")

    with pytest.raises(ValueError, match="read-only HEC-WAT study"):
        archive_report(archive_root, definition, prepared)

    assert set(study.iterdir()) == {simulation_file}


def test_archive_rejects_simulation_name_with_path_components(tmp_path: Path) -> None:
    study = tmp_path / "study"
    study.mkdir()
    simulation_file = study / "Only.simulation"
    simulation_file.write_bytes(b"Name=Only\n")
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = replace(
        definition.prepare(ReportSelection(study, simulation_file)),
        simulation_name=str(study),
    )

    with pytest.raises(ValueError, match="single directory name"):
        archive_report(tmp_path / "reports", definition, prepared)

    assert set(study.iterdir()) == {simulation_file}


def test_catalog_refresh_does_not_overwrite_hard_linked_study_file(tmp_path: Path) -> None:
    study = tmp_path / "study"
    study.mkdir()
    simulation_file = study / "Only.simulation"
    original = b"Name=Only\n"
    simulation_file.write_bytes(original)
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = definition.prepare(ReportSelection(study, simulation_file))
    archive_root = tmp_path / "reports"
    archived = archive_report(archive_root, definition, prepared)
    archived.catalog_json.unlink()
    archived.catalog_json.hardlink_to(simulation_file)

    assert archive_report(archive_root, definition, prepared).reused
    assert simulation_file.read_bytes() == original
    assert json.loads(archived.catalog_json.read_bytes())["snapshots"]


def test_archive_rejects_source_path_that_escapes_bundle(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "Only.simulation"
    study.mkdir()
    simulation_file.write_text("Name=Only\n", encoding="utf-8")
    definition = _SimulationOnlyReport(renderer_revision=1)
    prepared = definition.prepare(ReportSelection(study, simulation_file))
    unsafe_source = replace(prepared.sources[0], archived_path="../outside.simulation")

    with pytest.raises(ValueError, match="escapes report bundle"):
        archive_report(
            tmp_path / "reports",
            definition,
            replace(prepared, sources=(unsafe_source,)),
        )

    report_root = tmp_path / "reports" / "study" / "Only" / definition.id
    assert not list(report_root.glob(".building-*"))
