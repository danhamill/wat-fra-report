from __future__ import annotations

from pathlib import Path
import shutil
from time import perf_counter

import pytest

from wat_fra_report.reports import render_hydrologic_sampler_statistics_report
from wat_fra_report.results.hsr import discover_results
from wat_fra_report.results.run_root import resolve_run_root
from wat_fra_report.sampler import parse_sampler
from wat_fra_report.simulation import parse_simulation, resolve_study_path
from wat_fra_report.validation import validate_run

from synthetic_study import SYNTHETIC_FIXTURES, build_study


@pytest.mark.performance
def test_medium_generated_inventory_and_report_complete_within_budget(tmp_path: Path) -> None:
    study = build_study(tmp_path / "study")
    run_root = study / "runs" / "Existing_Conditions" / "SyntheticRain"
    template = (SYNTHETIC_FIXTURES / "SyntheticRain-1.hsr").read_text(encoding="utf-8")
    shutil.rmtree(run_root)

    for realization in range(1, 16):
        for lifecycle in range(1, 21):
            path = (
                run_root
                / f"realization {realization}"
                / f"lifecycle {lifecycle}"
                / "Hydrologic Sampling"
                / "SyntheticRain.hsr"
            )
            path.parent.mkdir(parents=True)
            path.write_text(template, encoding="utf-8")

    simulation = parse_simulation(study / "wat" / "sims" / "SyntheticRain.simulation")
    sampler = parse_sampler(resolve_study_path(study, simulation.hydrologic_sampler.file))
    resolved_run_root = resolve_run_root(
        study, (candidate.path for candidate in simulation.run_path_candidates)
    )

    started = perf_counter()
    inventory = discover_results(resolved_run_root)
    quality = validate_run(simulation, inventory)
    html = render_hydrologic_sampler_statistics_report(simulation, sampler, inventory, quality)
    elapsed = perf_counter() - started

    assert inventory.hsr_count == 300
    assert inventory.event_count == 900
    assert len(html) > 100_000
    assert elapsed < 15.0, f"Medium fixture took {elapsed:.2f}s (15s budget)"
