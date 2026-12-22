"""Command-line interface for wat-fra-report."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Sequence

from wat_fra_report.archive import archive_report, default_archive_root
from wat_fra_report.results.hsx import parse_hsx_document
from wat_fra_report.reports import (
    ReportPreflightError,
    ReportSelection,
    get_report_definition,
    report_definitions,
)
from wat_fra_report.results.hsr import discover_results, parse_hsr_document
from wat_fra_report.results.run_root import resolve_run_root
from wat_fra_report.sampler import parse_sampler, parse_sampler_document
from wat_fra_report.simulation import (
    parse_simulation,
    parse_simulation_document,
    resolve_study_path,
)
from wat_fra_report.source import ParsedDocument
from wat_fra_report.validation import validate_run


def _add_selection_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument(
        "--simulation",
        type=Path,
        required=True,
        help="Simulation name, relative path, or absolute .simulation path.",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wat-fra-report",
        description="Read-only HEC-WAT hydrologic sampling tooling.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    inventory = subparsers.add_parser(
        "inventory",
        help="Inspect one explicitly selected HEC-WAT simulation.",
    )
    _add_selection_arguments(inventory)

    validate = subparsers.add_parser(
        "validate",
        help="Check the quality and coverage of one simulation run.",
    )
    _add_selection_arguments(validate)

    roundtrip = subparsers.add_parser(
        "verify-roundtrip",
        help="Verify byte-exact parsing for one simulation and its referenced inputs.",
    )
    _add_selection_arguments(roundtrip)
    roundtrip.add_argument(
        "--verbose",
        action="store_true",
        help="Include every matching file instead of failures only.",
    )

    report = subparsers.add_parser(
        "report",
        help="Generate a named, self-contained HTML report.",
    )
    report_subparsers = report.add_subparsers(dest="report_type", required=True)
    for definition in report_definitions():
        report_type = report_subparsers.add_parser(
            definition.id,
            help=f"Generate the {definition.display_name}.",
        )
        _add_selection_arguments(report_type)
        report_type.add_argument(
            "--output-root",
            type=Path,
            help=(
                "Archive collection root; defaults to "
                "<study-parent>/wat-fra-report, or an existing wat-hydro-reports "
                "sibling if the new root is absent. Output inside the study is rejected."
            ),
        )
    return parser


def _simulation_path(study: Path, simulation_arg: Path) -> Path:
    if simulation_arg.is_absolute():
        return simulation_arg
    if simulation_arg.suffix == ".simulation" or len(simulation_arg.parts) > 1:
        return study / simulation_arg
    return study / "wat" / "sims" / f"{simulation_arg}.simulation"


def _roundtrip_result(document: ParsedDocument[Any], role: str) -> dict[str, Any]:
    serialized = document.serialize()
    output_hash = sha256(serialized).hexdigest()
    return {
        "role": role,
        "path": str(document.source.path),
        "encoding": document.source.encoding,
        "input_sha256": document.source.sha256,
        "output_sha256": output_hash,
        "byte_equal": serialized == document.source.content,
        "semantic_parse_succeeded": True,
    }


def _verify_roundtrip(
    study: Path,
    simulation_arg: Path,
    verbose: bool,
) -> tuple[int, dict[str, Any]]:
    simulation_path = _simulation_path(study, simulation_arg)
    try:
        simulation_document = parse_simulation_document(simulation_path)
        simulation = simulation_document.value
        sampler_path = resolve_study_path(study, simulation.hydrologic_sampler.file)
        sampler_document = parse_sampler_document(sampler_path)
        run_root = resolve_run_root(
            study,
            (candidate.path for candidate in simulation.run_path_candidates),
        )
    except (OSError, ValueError) as error:
        return 1, {
            "simulation_file": str(simulation_path.resolve()),
            "is_lossless": False,
            "error": {
                "code": "roundtrip-input-failed",
                "message": str(error),
            },
        }

    results = [
        _roundtrip_result(simulation_document, "simulation"),
        _roundtrip_result(sampler_document, "hydrologic_sampler"),
    ]
    hsr_paths = sorted(
        path
        for path in run_root.glob(
            "realization */lifecycle */Hydrologic Sampling/*.hsr"
        )
        if path.is_file()
    )
    for path in hsr_paths:
        try:
            results.append(_roundtrip_result(parse_hsr_document(path), "hsr"))
        except (OSError, ValueError) as error:
            results.append(
                {
                    "role": "hsr",
                    "path": str(path.resolve()),
                    "byte_equal": False,
                    "semantic_parse_succeeded": False,
                    "error": str(error),
                }
            )
    hsx_paths = sorted(
        path
        for path in run_root.glob(
            "realization */lifecycle */Hydrologic Sampling/*.hsx"
        )
        if path.is_file()
    )
    for path in hsx_paths:
        try:
            results.append(_roundtrip_result(parse_hsx_document(path), "hsx"))
        except (OSError, ValueError) as error:
            results.append(
                {
                    "role": "hsx",
                    "path": str(path.resolve()),
                    "byte_equal": False,
                    "semantic_parse_succeeded": False,
                    "error": str(error),
                }
            )

    matched = sum(
        bool(item.get("byte_equal") and item.get("semantic_parse_succeeded"))
        for item in results
    )
    failures = [
        item
        for item in results
        if not item.get("byte_equal") or not item.get("semantic_parse_succeeded")
    ]
    output = {
        "simulation": simulation.name,
        "simulation_file": str(simulation_document.source.path),
        "run_root": str(run_root),
        "hsr_files": len(hsr_paths),
        "hsx_files": len(hsx_paths),
        "is_lossless": not failures,
        "files": {
            "checked": len(results),
            "matched": matched,
            "failed": len(failures),
        },
        "results": results if verbose else failures,
    }
    return (0 if not failures else 1), output


def _run_report(args: argparse.Namespace) -> int:
    study = args.study.resolve()
    definition = get_report_definition(args.report_type)
    selection = ReportSelection(study, _simulation_path(study, args.simulation))
    try:
        prepared = definition.prepare(selection)
    except ReportPreflightError as error:
        print(json.dumps(error.to_dict(), indent=2, sort_keys=True))
        return 1

    archive_root = args.output_root or default_archive_root(study)
    archived = archive_report(archive_root, definition, prepared)
    output = {
        "report_type": archived.report_type,
        "simulation": prepared.simulation_name,
        "report": str(archived.report),
        "manifest": str(archived.manifest),
        "catalog": str(archived.catalog_html),
        "simulation_catalog": str(archived.simulation_catalog_html),
        "model_state_fingerprint": archived.model_state_fingerprint,
        "state_fingerprint": archived.state_fingerprint,
        "bundle_fingerprint": archived.bundle_fingerprint,
        "reused": archived.reused,
        "coverage": dict(prepared.coverage),
        "quality": dict(prepared.quality),
    }
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0 if prepared.is_valid else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "verify-roundtrip":
        return_code, output = _verify_roundtrip(
            args.study.resolve(), args.simulation, args.verbose
        )
        print(json.dumps(output, indent=2, sort_keys=True))
        return return_code

    if args.command == "report":
        return _run_report(args)

    if args.command in {"inventory", "validate"}:
        study = args.study.resolve()
        simulation_path = _simulation_path(study, args.simulation)
        simulation = parse_simulation(simulation_path)
        result = simulation.to_dict()
        sampler_path = resolve_study_path(study, simulation.hydrologic_sampler.file)
        result["hydrologic_sampler"]["resolved_file"] = str(sampler_path)
        sampler = parse_sampler(sampler_path)
        result["hydrologic_sampler_configuration"] = sampler.to_dict()
        run_root = resolve_run_root(
            study,
            (candidate.path for candidate in simulation.run_path_candidates),
        )
        present_results = discover_results(run_root)
        result["present_results"] = present_results.to_dict(include_events=False)
        result["coverage"] = {
            "configured_realizations": simulation.configured_realizations,
            "present_realizations": present_results.realization_count,
            "configured_lifecycles": simulation.configured_lifecycles,
            "present_lifecycles": present_results.lifecycle_count,
            "complete_lifecycles": present_results.complete_lifecycle_count,
        }
        if args.command == "validate":
            quality = validate_run(simulation, present_results)
            output = {
                "simulation": simulation.name,
                "run_root": str(present_results.run_root),
                "coverage": result["coverage"],
                "quality": quality.to_dict(),
            }
            print(json.dumps(output, indent=2, sort_keys=True))
            return 0 if quality.is_valid else 1

        print(json.dumps(result, indent=2, sort_keys=True))
        return 0

    parser.error(f"Unsupported command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
