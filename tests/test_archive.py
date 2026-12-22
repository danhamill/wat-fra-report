from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from wat_fra_report.archive import archive_report, default_archive_root
from wat_fra_report.reports import ReportSelection
from wat_fra_report.reports.hydrologic_sampler_statistics import (
    HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
)
from wat_fra_report.reports.sampling_season import SAMPLING_SEASON_REPORT

from synthetic_study import build_study


class ArchiveTests(unittest.TestCase):
    def test_default_root_preserves_legacy_collection_until_new_root_exists(self) -> None:
        with TemporaryDirectory() as directory:
            parent = Path(directory).resolve()
            study = parent / "ExampleStudy"
            study.mkdir()
            new_root = parent / "wat-fra-report"
            legacy_root = parent / "wat-hydro-reports"

            self.assertEqual(default_archive_root(study), new_root)
            legacy_root.write_text("Not an archive directory", encoding="utf-8")
            self.assertEqual(default_archive_root(study), new_root)
            legacy_root.unlink()
            legacy_root.mkdir()
            self.assertEqual(default_archive_root(study), legacy_root)
            new_root.mkdir()
            self.assertEqual(default_archive_root(study), new_root)

    def _inputs(self, root: Path):
        study = build_study(root / "ExampleStudy")
        selection = ReportSelection(
            study,
            study / "wat" / "sims" / "SyntheticRain.simulation",
        )
        prepared = HYDROLOGIC_SAMPLER_STATISTICS_REPORT.prepare(selection)
        hsr_path = next(
            source.path
            for source in prepared.sources
            if source.role == "realized_sampling_result" and source.path.is_file()
        )
        return study, selection, prepared, hsr_path

    def test_creates_and_reuses_content_addressed_bundle(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            study, _, prepared, _ = self._inputs(root)
            archive_root = default_archive_root(study)

            first = archive_report(
                archive_root,
                HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
                prepared,
            )
            manifest_text = first.manifest.read_text(encoding="utf-8")
            second = archive_report(
                archive_root,
                HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
                prepared,
            )

            self.assertFalse(first.reused)
            self.assertTrue(second.reused)
            self.assertEqual(first.state_fingerprint, second.state_fingerprint)
            self.assertEqual(first.bundle_fingerprint, second.bundle_fingerprint)
            self.assertEqual(manifest_text, second.manifest.read_text(encoding="utf-8"))
            self.assertEqual(
                "hydrologic-sampler-statistics",
                first.report.parent.parent.name,
            )
            self.assertTrue(first.report.is_file())
            report_html = first.report.read_text(encoding="utf-8")
            self.assertTrue(report_html.startswith("<!doctype html>"))
            self.assertNotIn("<script src=", report_html)
            self.assertNotIn("<link rel=", report_html)
            self.assertIn(first.state_fingerprint, report_html)
            self.assertIn("Hydrologic Sampler Statistics Report", report_html)
            self.assertIn('href="manifest.json"', report_html)
            self.assertTrue(first.catalog_html.is_file())
            self.assertTrue(first.catalog_json.is_file())
            self.assertTrue(first.simulation_catalog_html.is_file())
            catalog_html = first.catalog_html.read_text(encoding="utf-8")
            self.assertIn("Open report", catalog_html)
            self.assertIn("All report types for this simulation", catalog_html)
            manifest = json.loads(manifest_text)
            self.assertEqual(manifest["tool"]["name"], "wat-fra-report")
            self.assertNotEqual(manifest["tool"]["version"], "unknown")
            self.assertEqual(
                manifest["model_state"]["fingerprint"],
                first.model_state_fingerprint,
            )
            self.assertEqual(manifest["state"]["fingerprint"], first.state_fingerprint)
            self.assertEqual(manifest["bundle"]["fingerprint"], first.bundle_fingerprint)
            self.assertEqual(
                manifest["report"]["id"],
                "hydrologic-sampler-statistics",
            )
            self.assertEqual(len(manifest["sources"]), 4)
            self.assertIn(
                "sources/simulation/SyntheticRain.simulation",
                manifest["artifacts"]["sources"],
            )
            self.assertIn(
                "sources/sampler/SyntheticRain.hs",
                manifest["artifacts"]["sources"],
            )
            self.assertFalse(first.report.is_relative_to(prepared.run_root))

    def test_result_manifest_uses_consumed_bytes_after_inputs_change(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            study, selection, sampler, hsr_path = self._inputs(root)
            season = SAMPLING_SEASON_REPORT.prepare(selection)
            hsx_path = next(study.rglob("*.hsx"))
            archive_root = default_archive_root(study)
            for definition, prepared, path in (
                (HYDROLOGIC_SAMPLER_STATISTICS_REPORT, sampler, hsr_path),
                (SAMPLING_SEASON_REPORT, season, hsx_path),
            ):
                with self.subTest(report=definition.id):
                    original = path.read_bytes()
                    path.write_bytes(original + b"\n")
                    archived = archive_report(archive_root, definition, prepared)
                    manifest = json.loads(archived.manifest.read_text(encoding="utf-8"))
                    record = next(
                        item for item in manifest["sources"]
                        if Path(item["original_path"]) == path
                    )
                    self.assertEqual(record["sha256"], sha256(original).hexdigest())
                    current = archive_report(archive_root, definition, definition.prepare(selection))
                    self.assertFalse(current.reused)
                    self.assertNotEqual(current.bundle_fingerprint, archived.bundle_fingerprint)

    def test_changed_hsr_content_creates_new_state_and_bundle(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            study, selection, prepared, hsr_path = self._inputs(root)
            archive_root = default_archive_root(study)
            first = archive_report(
                archive_root,
                HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
                prepared,
            )
            hsr_path.write_bytes(hsr_path.read_bytes() + b"\r\n")
            changed = HYDROLOGIC_SAMPLER_STATISTICS_REPORT.prepare(selection)
            second = archive_report(
                archive_root,
                HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
                changed,
            )

            self.assertNotEqual(first.state_fingerprint, second.state_fingerprint)
            self.assertNotEqual(first.bundle_fingerprint, second.bundle_fingerprint)
            catalog = json.loads(second.catalog_json.read_text(encoding="utf-8"))
            self.assertEqual(len(catalog["snapshots"]), 2)

    def test_archives_inventory_with_missing_hsr_result(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            study, selection, prepared, _ = self._inputs(root)
            hsr_sources = [
                source
                for source in prepared.sources
                if source.role == "realized_sampling_result" and source.path.is_file()
            ]
            hsr_sources[-1].path.unlink()
            prepared = HYDROLOGIC_SAMPLER_STATISTICS_REPORT.prepare(selection)

            archived = archive_report(
                default_archive_root(study),
                HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
                prepared,
            )

            manifest = json.loads(archived.manifest.read_text(encoding="utf-8"))
            missing_record = next(
                record
                for record in manifest["sources"]
                if record["role"] == "realized_sampling_result" and not record["exists"]
            )
            self.assertIsNone(missing_record["sha256"])
            self.assertTrue(archived.report.is_file())

    def test_simulation_catalog_groups_report_types_by_model_state(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            study, selection, sampler_prepared, _ = self._inputs(root)
            archive_root = default_archive_root(study)
            sampler_archive = archive_report(
                archive_root,
                HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
                sampler_prepared,
            )
            season_prepared = SAMPLING_SEASON_REPORT.prepare(selection)
            season_archive = archive_report(
                archive_root,
                SAMPLING_SEASON_REPORT,
                season_prepared,
            )

            self.assertEqual(
                sampler_archive.model_state_fingerprint,
                season_archive.model_state_fingerprint,
            )
            simulation_catalog = season_archive.simulation_catalog_html.read_text(
                encoding="utf-8"
            )
            self.assertIn("ExampleStudy - SyntheticRain reports", simulation_catalog)
            self.assertIn("Latest model state", simulation_catalog)
            self.assertIn("Hydrologic Sampler Statistics Report", simulation_catalog)
            self.assertIn("Sampling Season Report", simulation_catalog)
            self.assertIn(
                "hydrologic-sampler-statistics/run-", simulation_catalog
            )
            self.assertIn("sampling-season/run-", simulation_catalog)
            self.assertIn("All archived versions (2)", simulation_catalog)
            model_state = sampler_archive.model_state_fingerprint
            anchor = f"model-state-{model_state}"
            for archived in (sampler_archive, season_archive):
                report_html = archived.report.read_text(encoding="utf-8")
                self.assertIn(f'href="../../catalog.html#{anchor}"', report_html)
                self.assertIn(f'>Model state</span><code>{model_state}</code>', report_html)
                self.assertEqual(
                    (archived.report.parent / ".." / ".." / "catalog.html").resolve(),
                    archived.simulation_catalog_html,
                )

            simulation = selection.simulation_file
            simulation.write_bytes(simulation.read_bytes() + b"\n")
            newer = archive_report(archive_root, SAMPLING_SEASON_REPORT, SAMPLING_SEASON_REPORT.prepare(selection))
            self.assertNotEqual(model_state, newer.model_state_fingerprint)
            updated_catalog = newer.simulation_catalog_html.read_text(encoding="utf-8")
            earlier_section = updated_catalog.split(f"id='{anchor}'>", 1)[1].split("</section>", 1)[0]
            self.assertIn("Earlier model state", earlier_section)
            self.assertIn(season_archive.report.parent.name, earlier_section)
            self.assertNotIn(newer.report.parent.name, earlier_section)

    def test_rejects_archive_root_anywhere_inside_study(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            study, _, prepared, _ = self._inputs(root)

            with self.assertRaisesRegex(ValueError, "read-only HEC-WAT study"):
                archive_report(
                    study / "reports",
                    HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
                    prepared,
                )


if __name__ == "__main__":
    unittest.main()
