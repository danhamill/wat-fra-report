from __future__ import annotations

from pathlib import Path
import unittest

from wat_fra_report.models import DssOutputDeclaration, SourceReference
from wat_fra_report.results.dss_output_variables import (
    MissingValuePolicy,
    normalize_output_variable_record,
)
from wat_fra_report.results.dss_paired import PairedDataRecord
from wat_fra_report.results.dss_paths import DssPathMetadataError


OUTPUT_PATH = "/TEST/MODEL/Event-Flow/Output Variable/FLOW/C:000001|ALT:PERIOD/"
OUTPUT_PATH_INDEX_0 = OUTPUT_PATH.replace("C:000001", "C:000000")


def _declaration() -> DssOutputDeclaration:
    return DssOutputDeclaration(
        owner_program="Hydrologic Sampling",
        owner_name="Synthetic",
        element_tag="DSSOutput0",
        source=SourceReference(Path("Synthetic.simulation"), element="DSSOutput0"),
        name="Synthetic Flow",
        units="cfs",
        dss_file="runs/ALT/PERIOD/Synthetic.dss",
        dss_path=OUTPUT_PATH,
        x_parameter="Event",
        y_parameter="Flow",
        y_units="cfs",
        y_type="Flow",
    )


def _record(
    *,
    ordinates: tuple[float, ...] = (1.0, 2.0),
    values: tuple[tuple[float | None, ...], ...] = ((10.0, 20.0), (30.0, 40.0)),
    labels: tuple[str, ...] = ("lifecycle 1", "lifecycle 2"),
    pathname: str = OUTPUT_PATH_INDEX_0,
) -> PairedDataRecord:
    return PairedDataRecord(
        pathname=pathname,
        ordinates=ordinates,
        values=values,
        labels=labels,
        independent_units="",
        dependent_units="cfs",
        independent_type="Event",
        dependent_type="Flow",
    )


class DssOutputVariableTests(unittest.TestCase):

    def test_normalizes_33_by_20_table_with_missing_coordinates(self) -> None:
        labels = tuple(f"lifecycle {number}" for number in range(21, 41))
        values: list[list[float | None]] = [
            [float(event * 100 + lifecycle) for lifecycle in range(1, 21)]
            for event in range(1, 34)
        ]
        values[0][0] = None
        values[16][10] = None
        values[32][19] = None
        values[1][1] = 0.0
        values[2][2] = -7.5
        record = _record(
            ordinates=tuple(float(event) for event in range(1, 34)),
            values=tuple(tuple(row) for row in values),
            labels=labels,
            pathname=OUTPUT_PATH,
        )

        table = normalize_output_variable_record(
            _declaration(),
            record,
            source_dss=Path("Synthetic.dss"),
            realization_index=1,
            configured_realizations=2,
            configured_lifecycles=40,
            years_in_realization=660,
        )

        self.assertEqual(len(table.cells), 660)
        self.assertEqual(table.expected_lifecycles_per_realization, 20)
        self.assertEqual(table.expected_events_per_lifecycle, 33)
        self.assertEqual(table.missing_value_count, 3)
        self.assertFalse(table.is_complete)
        self.assertEqual(table.cells[21].value, 0.0)
        self.assertEqual(table.cells[42].value, -7.5)

        missing = [
            finding
            for finding in table.findings
            if finding.code == "output-variable-value-missing"
        ]
        self.assertEqual(len(missing), 3)
        self.assertTrue(all(finding.severity == "error" for finding in missing))
        self.assertTrue(all(finding.output_name == "Synthetic Flow" for finding in missing))
        self.assertEqual(
            [
                (
                    finding.realization_number,
                    finding.lifecycle_number,
                    finding.event_number,
                )
                for finding in missing
            ],
            [(2, 21, 1), (2, 31, 17), (2, 40, 33)],
        )
        self.assertTrue(all("Rerun realization 2" in finding.message for finding in missing))

    def test_documented_policy_can_downgrade_but_not_hide_incompleteness(self) -> None:
        with self.assertRaisesRegex(ValueError, "documented explanation"):
            MissingValuePolicy(severity="warning")

        table = normalize_output_variable_record(
            _declaration(),
            _record(values=((None, 20.0), (30.0, 40.0))),
            source_dss=Path("Synthetic.dss"),
            realization_index=0,
            configured_realizations=1,
            configured_lifecycles=2,
            years_in_realization=4,
            missing_value_policy=MissingValuePolicy(
                severity="warning",
                explanation="This output is optional for the selected alternative",
            ),
        )

        missing = next(
            finding
            for finding in table.findings
            if finding.code == "output-variable-value-missing"
        )
        self.assertEqual(missing.severity, "warning")
        self.assertIn("Documented condition", missing.message)
        self.assertEqual(table.missing_value_count, 1)
        self.assertFalse(table.is_complete)
        self.assertTrue(table.cells[0].is_missing)

    def test_preserves_malformed_native_table_and_reports_quality_findings(self) -> None:
        record = _record(
            ordinates=(1.0, 1.0, 2.5),
            values=((1.0, 2.0), (3.0, 4.0), (5.0, 6.0)),
            labels=("lifecycle 1", "lifecycle 1"),
        )

        table = normalize_output_variable_record(
            _declaration(),
            record,
            source_dss=Path("Synthetic.dss"),
            realization_index=0,
            configured_realizations=1,
            configured_lifecycles=4,
            years_in_realization=8,
        )

        self.assertEqual(len(table.cells), 6)
        self.assertFalse(table.is_complete)
        codes = {finding.code for finding in table.findings}
        self.assertTrue(
            {
                "output-variable-lifecycle-count-mismatch",
                "output-variable-event-count-mismatch",
                "output-variable-event-ordinate-invalid",
                "output-variable-event-ordinate-duplicate",
                "output-variable-lifecycle-label-duplicate",
                "output-variable-lifecycle-label-mismatch",
            }.issubset(codes)
        )

    def test_preserves_native_table_when_configured_ratios_are_invalid(self) -> None:
        table = normalize_output_variable_record(
            _declaration(),
            _record(
                ordinates=(1.0,),
                values=((1.0,),),
                labels=("unparseable",),
            ),
            source_dss=Path("Synthetic.dss"),
            realization_index=0,
            configured_realizations=2,
            configured_lifecycles=3,
            years_in_realization=5,
        )

        self.assertEqual(len(table.cells), 1)
        self.assertIsNone(table.expected_lifecycles_per_realization)
        self.assertIsNone(table.expected_events_per_lifecycle)
        self.assertEqual(table.cells[0].lifecycle_label, "unparseable")
        self.assertIsNone(table.cells[0].lifecycle_number)
        self.assertIn(
            "output-variable-lifecycle-ratio-invalid",
            {finding.code for finding in table.findings},
        )
        self.assertIn(
            "output-variable-lifecycle-label-invalid",
            {finding.code for finding in table.findings},
        )

    def test_rejects_wrong_d_part_and_realization_index(self) -> None:
        with self.assertRaises(DssPathMetadataError) as caught:
            normalize_output_variable_record(
                _declaration(),
                _record(pathname=OUTPUT_PATH.replace("/Output Variable/", "/Frequency/")),
                source_dss=Path("Synthetic.dss"),
                realization_index=0,
                configured_realizations=1,
                configured_lifecycles=2,
                years_in_realization=4,
            )
        self.assertEqual(caught.exception.code, "dss-path-purpose-invalid")

        with self.assertRaises(DssPathMetadataError) as caught:
            normalize_output_variable_record(
                _declaration(),
                _record(pathname=OUTPUT_PATH),
                source_dss=Path("Synthetic.dss"),
                realization_index=0,
                configured_realizations=2,
                configured_lifecycles=4,
                years_in_realization=4,
            )
        self.assertEqual(caught.exception.code, "dss-realization-index-mismatch")

        with self.assertRaisesRegex(ValueError, "outside configured range"):
            normalize_output_variable_record(
                _declaration(),
                _record(),
                source_dss=Path("Synthetic.dss"),
                realization_index=1,
                configured_realizations=1,
                configured_lifecycles=2,
                years_in_realization=4,
            )


if __name__ == "__main__":
    unittest.main()
