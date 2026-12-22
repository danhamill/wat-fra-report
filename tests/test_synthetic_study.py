from __future__ import annotations

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest

from wat_fra_report.archive import archive_report
from wat_fra_report.cli import _simulation_path, main
from wat_fra_report.reports import ReportSelection
from wat_fra_report.reports.hydrologic_sampler_statistics import (
    HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
)
from wat_fra_report.results.hsr import parse_hsr
from wat_fra_report.sampler import SamplerParseError, parse_sampler
from wat_fra_report.simulation import SimulationParseError, parse_simulation

from synthetic_study import SYNTHETIC_FIXTURES, build_study


FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED: dict[str, Any] = json.loads(
    (SYNTHETIC_FIXTURES / "expected.json").read_text(encoding="utf-8")
)


def _invoke(*arguments: str) -> tuple[int, dict[str, Any]]:
    output = StringIO()
    with redirect_stdout(output):
        return_code = main(arguments)
    return return_code, json.loads(output.getvalue())


def _snapshot_tree(root: Path) -> dict[str, tuple[str, int, int]]:
    snapshot: dict[str, tuple[str, int, int]] = {}
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix()
        stat = path.stat()
        snapshot[relative] = (sha256(path.read_bytes()).hexdigest(), stat.st_size, stat.st_mtime_ns)
    return snapshot


def _prepare_report(study: Path):
    return HYDROLOGIC_SAMPLER_STATISTICS_REPORT.prepare(
        ReportSelection(
            study,
            study / "wat" / "sims" / "SyntheticRain.simulation",
        )
    )


def test_inventory_matches_independently_curated_truth(tmp_path: Path) -> None:
    study = build_study(tmp_path / "study")
    return_code, result = _invoke(
        "inventory", "--study", str(study), "--simulation", "SyntheticRain"
    )

    assert return_code == 0
    assert result["name"] == EXPECTED["simulation"]
    assert result["coverage"] == {
        key: EXPECTED["coverage"][key]
        for key in (
            "configured_realizations",
            "present_realizations",
            "configured_lifecycles",
            "present_lifecycles",
            "complete_lifecycles",
        )
    }
    present = result["present_results"]
    assert present["hsr_count"] == EXPECTED["coverage"]["hsr_files"]
    assert present["event_count"] == EXPECTED["coverage"]["event_count"]
    identities = [[item["realization"], item["lifecycle"]] for item in present["lifecycles"]]
    assert identities == EXPECTED["realized"]["identities"]

    sampler = result["hydrologic_sampler_configuration"]
    distribution = sampler["seasons"][0]["locations"][0]["distributions"][0]
    assert distribution["family"] == EXPECTED["sampler"]["family"]
    assert distribution["duration"]["name"] == EXPECTED["sampler"]["duration"]
    assert distribution["particular_probabilities"] == EXPECTED["sampler"][
        "particular_probabilities"
    ]
    assert sampler["stratification"] == {
        **EXPECTED["sampler"]["stratification"],
        "source": sampler["stratification"]["source"],
    }


def test_verify_roundtrip_cli_discovers_inputs_without_modifying_study(tmp_path: Path) -> None:
    study = build_study(tmp_path / "study")
    before = _snapshot_tree(study)

    return_code, summary = _invoke(
        "verify-roundtrip",
        "--study",
        str(study),
        "--simulation",
        "SyntheticRain",
    )
    verbose_code, verbose = _invoke(
        "verify-roundtrip",
        "--study",
        str(study),
        "--simulation",
        "SyntheticRain",
        "--verbose",
    )

    assert return_code == verbose_code == 0
    assert summary["hsr_files"] == 2
    assert summary["hsx_files"] == 2
    assert summary["files"]["checked"] == 6
    assert summary["results"] == []
    expected_sources = {
        Path("wat", "sims", "SyntheticRain.simulation"): "simulation",
        Path("hs", "SyntheticRain.hs"): "hydrologic_sampler",
    }
    for number in (1, 2):
        sampling = Path(
            "runs", "Existing_Conditions", "SyntheticRain",
            f"realization {number}", f"lifecycle {number}", "Hydrologic Sampling",
        )
        expected_sources[sampling / "SyntheticRain.hsr"] = "hsr"
        expected_sources[sampling / "SyntheticRain.hsx"] = "hsx"

    assert len(verbose["results"]) == len(expected_sources)
    assert {
        Path(item["path"]).relative_to(study.resolve()): item["role"]
        for item in verbose["results"]
    } == expected_sources
    assert _snapshot_tree(study) == before


def test_simulation_path_accepts_absolute_and_explicit_relative_files(tmp_path: Path) -> None:
    absolute = tmp_path / "outside" / "Only.simulation"

    assert _simulation_path(tmp_path, absolute) == absolute
    assert _simulation_path(tmp_path, Path("configs/Only.simulation")) == (
        tmp_path / "configs" / "Only.simulation"
    )
    assert _simulation_path(tmp_path, Path("Only.simulation")) == (
        tmp_path / "Only.simulation"
    )


def test_verify_roundtrip_cli_reports_missing_simulation_and_malformed_hsx(tmp_path: Path) -> None:
    study = build_study(tmp_path / "study")
    missing_code, missing = _invoke(
        "verify-roundtrip",
        "--study",
        str(study),
        "--simulation",
        "Missing",
    )

    assert missing_code == 1
    assert missing["error"]["code"] == "roundtrip-input-failed"
    assert missing["is_lossless"] is False

    with TemporaryDirectory() as directory:
        study = build_study(Path(directory) / "study")
        hsx = next(study.rglob("*.hsx"))
        hsx.write_text("<invalid>", encoding="utf-8")

        result_code, result = _invoke(
            "verify-roundtrip",
            "--study",
            str(study),
            "--simulation",
            "SyntheticRain",
            "--verbose",
        )

    assert result_code == 1
    assert result["is_lossless"] is False
    failures = [item for item in result["results"] if not item["semantic_parse_succeeded"]]
    assert len(failures) == 1
    assert failures[0]["role"] == "hsx"
    assert Path(failures[0]["path"]) == hsx.resolve()
    assert "Invalid XML" in failures[0]["error"]


def test_report_fails_fast_when_selected_simulation_has_no_hsr_files() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        study = build_study(root / "study")
        archive_root = root / "reports"
        for hsr_path in study.rglob("*.hsr"):
            hsr_path.unlink()

        return_code, result = _invoke(
            "report",
            "hydrologic-sampler-statistics",
            "--study",
            str(study),
            "--simulation",
            "SyntheticRain",
            "--output-root",
            str(archive_root),
        )

        assert return_code == 1
        assert result == {
            "report_type": "hydrologic-sampler-statistics",
            "simulation": "SyntheticRain",
            "run_root": str(
                study.resolve()
                / "runs"
                / "Existing_Conditions"
                / "SyntheticRain"
            ),
            "report_generated": False,
            "coverage": {
                "configured_realizations": 2,
                "present_realizations": 2,
                "configured_lifecycles": 4,
                "present_lifecycles": 2,
                "complete_lifecycles": 0,
                "hsr_files": 0,
                "event_count": 0,
            },
            "error": {
                "code": "no-hsr-results",
                "message": (
                    "Cannot generate a Hydrologic Sampler Statistics Report because no "
                    ".hsr files were found for the explicitly selected simulation"
                ),
            },
        }
        assert not archive_root.exists()


def test_cli_workflow_archives_externally_without_changing_study(tmp_path: Path) -> None:
    study = build_study(tmp_path / "study")
    before = _snapshot_tree(study)
    with TemporaryDirectory() as directory:
        archive_root = Path(directory) / "reports"
        validate_code, validation = _invoke(
            "validate", "--study", str(study), "--simulation", "SyntheticRain"
        )
        report_code, report = _invoke(
            "report",
            "hydrologic-sampler-statistics",
            "--study",
            str(study),
            "--simulation",
            "SyntheticRain",
            "--output-root",
            str(archive_root),
        )

        assert validate_code == report_code == 0
        assert validation["quality"]["errors"] == EXPECTED["quality"]["errors"]
        assert validation["quality"]["warnings"] == EXPECTED["quality"]["warnings"]
        assert [item["code"] for item in validation["quality"]["findings"]] == EXPECTED[
            "quality"
        ]["codes"]
        assert report["report_type"] == "hydrologic-sampler-statistics"
        assert report["state_fingerprint"] == EXPECTED["fingerprint"]
        assert report["bundle_fingerprint"] != report["state_fingerprint"]
        report_path = Path(report["report"])
        manifest_path = Path(report["manifest"])
        assert report_path.is_file()
        assert manifest_path.is_file()
        assert not report_path.is_relative_to(study.resolve())

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["coverage"] == EXPECTED["coverage"]
        assert len(manifest["sources"]) == 4
        assert (manifest_path.parent / "sources" / "simulation" / "SyntheticRain.simulation").is_file()
        assert (manifest_path.parent / "sources" / "sampler" / "SyntheticRain.hs").is_file()
        assert not list((manifest_path.parent / "sources").rglob("*.hsr"))

    assert _snapshot_tree(study) == before


def test_fingerprint_is_stable_across_timestamps_and_relocation_but_not_content() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        first_study = build_study(root / "first" / "study")
        second_study = build_study(root / "second" / "study")

        first_prepared = _prepare_report(first_study)
        first = archive_report(
            root / "archive-1",
            HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
            first_prepared,
        )

        for source in first_prepared.sources:
            if source.path.is_file():
                os.utime(
                    source.path,
                    ns=(source.path.stat().st_atime_ns, source.path.stat().st_mtime_ns + 1_000_000),
                )
        timestamp_only = archive_report(
            root / "archive-2",
            HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
            _prepare_report(first_study),
        )
        relocated_prepared = _prepare_report(second_study)
        relocated = archive_report(
            root / "archive-3",
            HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
            relocated_prepared,
        )

        changed_hsr = next(
            source.path
            for source in relocated_prepared.sources
            if source.role == "realized_sampling_result" and source.path.is_file()
        )
        changed_hsr.write_text(
            changed_hsr.read_text(encoding="utf-8") + "\n",
            encoding="utf-8",
        )
        changed = archive_report(
            root / "archive-4",
            HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
            _prepare_report(second_study),
        )

    assert first.state_fingerprint == EXPECTED["fingerprint"]
    assert timestamp_only.state_fingerprint == first.state_fingerprint
    assert relocated.state_fingerprint == first.state_fingerprint
    assert timestamp_only.bundle_fingerprint == first.bundle_fingerprint
    assert relocated.bundle_fingerprint == first.bundle_fingerprint
    assert changed.state_fingerprint != first.state_fingerprint
    assert changed.bundle_fingerprint != first.bundle_fingerprint


def test_archive_guard_rejects_normalized_and_symlinked_paths_inside_study() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        study = build_study(root / "study")
        prepared = _prepare_report(study)

        with pytest.raises(ValueError, match="read-only HEC-WAT study"):
            archive_report(
                study / "temporary" / ".." / "reports",
                HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
                prepared,
            )

        target = study / "linked-reports"
        target.mkdir()
        link = root / "external-looking-link"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as error:
            pytest.skip(f"Directory symlinks are unavailable: {error}")
        with pytest.raises(ValueError, match="read-only HEC-WAT study"):
            archive_report(
                link,
                HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
                prepared,
            )


def test_committed_malformed_inputs_have_stable_failures() -> None:
    malformed = FIXTURES / "malformed"
    with pytest.raises(SimulationParseError, match="HydrologicEventAlt"):
        parse_simulation(malformed / "bad.simulation")
    with pytest.raises(SamplerParseError, match="Invalid XML"):
        parse_sampler(malformed / "bad.hs")

    result = parse_hsr(malformed / "bad.hsr", realization=1, lifecycle=1)
    messages = [finding.message for finding in result.findings]
    assert "Malformed hydrologic event row" in messages
    assert any("declares 2 events but 0" in message for message in messages)
