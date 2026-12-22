from pathlib import Path
import unittest

from wat_fra_report.models import (
    HydrologicEvent,
    LifecycleResult,
    ModelAlternative,
    ParseFinding,
    ResultInventory,
    SimulationConfig,
    SourceReference,
)
from wat_fra_report.validation import validate_run


SOURCE = SourceReference(Path("study.simulation"))
SAMPLER = ModelAlternative("Hydrologic Sampling", "RainFRA", "hs/RainFRA.hs", SOURCE)


def simulation(**changes: object) -> SimulationConfig:
    values: dict[str, object] = {
        "name": "RainFRA",
        "f_part": "Existing C:RainFRA",
        "configured_realizations": 2,
        "configured_lifecycles": 4,
        "years_in_realization": 100,
        "has_computed": True,
        "compute_error": False,
        "model_alternatives": (SAMPLER,),
        "hydrologic_sampler": SAMPLER,
        "source": SOURCE,
    }
    values.update(changes)
    return SimulationConfig(**values)  # type: ignore[arg-type]


def lifecycle(
    realization: int,
    number: int,
    sampler_name: str = "RainFRA",
    findings: tuple[ParseFinding, ...] = (),
) -> LifecycleResult:
    return LifecycleResult(
        realization=realization,
        lifecycle=number,
        sampler_name=sampler_name,
        sampler_type="Flow Frequency",
        sampling_method="Monte Carlo",
        distributions=(),
        events=(
            HydrologicEvent(
                water_year=1,
                start="01Jan0001, 00:00",
                end="02Jan0001, 00:00",
                exceedance_probability=0.5,
                shape_set="shape",
                event_type="HdWtr",
                location="location",
                magnitude=1.0,
                duration="Days1",
                stratification_weight=1.0,
                source=SOURCE,
            ),
        ),
        findings=findings,
        source=SourceReference(Path(f"lifecycle {number}/RainFRA.hsr")),
    )


def inventory(*lifecycles: LifecycleResult) -> ResultInventory:
    return ResultInventory(
        run_root=Path("runs/RainFRA"),
        realization_count=len({item.realization for item in lifecycles}),
        lifecycle_count=len(lifecycles),
        hsr_count=len(lifecycles),
        complete_lifecycle_count=sum(item.is_complete for item in lifecycles),
        event_count=sum(len(item.events) for item in lifecycles),
        lifecycles=lifecycles,
    )


class RunValidationTests(unittest.TestCase):
    def test_partial_but_complete_present_scope_is_valid_with_warnings(self) -> None:
        quality = validate_run(simulation(), inventory(lifecycle(1, 1), lifecycle(1, 2)))

        self.assertTrue(quality.is_valid)
        self.assertEqual(0, quality.errors)
        self.assertEqual(2, quality.warnings)
        self.assertEqual(1, quality.information)
        self.assertEqual(
            {"realization-coverage-mismatch", "lifecycle-coverage-mismatch"},
            {finding.code for finding in quality.findings if finding.severity == "warning"},
        )

    def test_compute_parse_and_sampler_failures_are_errors(self) -> None:
        parse_error = ParseFinding("error", "bad row", SourceReference(Path("bad.hsr"), line=9))
        results = inventory(lifecycle(1, 1, "Other", (parse_error,)))

        quality = validate_run(simulation(compute_error=True), results)

        self.assertFalse(quality.is_valid)
        codes = {finding.code for finding in quality.findings if finding.severity == "error"}
        self.assertEqual(
            {"simulation-compute-error", "hsr-parse-finding", "sampler-name-mismatch"},
            codes,
        )
        parse_finding = next(
            finding for finding in quality.findings if finding.code == "hsr-parse-finding"
        )
        self.assertEqual(1, parse_finding.realization)
        self.assertEqual(1, parse_finding.lifecycle)
        self.assertEqual(9, parse_finding.source.line)

    def test_empty_uncomputed_run_reports_missing_scope(self) -> None:
        quality = validate_run(
            simulation(has_computed=False),
            inventory(),
        )

        codes = {finding.code for finding in quality.findings}
        self.assertIn("simulation-not-computed", codes)
        self.assertIn("no-present-realizations", codes)
        self.assertIn("no-present-lifecycles", codes)
        self.assertFalse(quality.is_valid)

    def test_duplicate_lifecycle_identity_reports_source_and_identity(self) -> None:
        duplicate = lifecycle(1, 1)
        quality = validate_run(simulation(), inventory(duplicate, duplicate))

        finding = next(
            item
            for item in quality.findings
            if item.code == "duplicate-lifecycle-identity"
        )
        self.assertEqual("error", finding.severity)
        self.assertEqual(1, finding.realization)
        self.assertEqual(1, finding.lifecycle)
        self.assertEqual(duplicate.source, finding.source)


if __name__ == "__main__":
    unittest.main()
