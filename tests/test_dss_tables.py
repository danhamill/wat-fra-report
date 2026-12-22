from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import unittest

from wat_fra_report.models import (
    DssOutputDeclaration,
    ModelAlternative,
    SimulationConfig,
    SourceReference,
)
from wat_fra_report.results.dss_paired import (
    DssFileState,
    PairedDataReadResult,
    PairedDataRecord,
    read_paired_data_records,
)
from wat_fra_report.results.dss_tables import (
    FREQUENCY_POINT_COLUMNS,
    OUTPUT_VARIABLE_CELL_COLUMNS,
    build_dss_result_tables,
)


DSS_FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "dss"
    / "rainfra-realization-split-wat-output.dss"
)
FREQUENCY_0 = (
    "/RainFRA/ResSim-HourlySCC/Probability-Flow/Frequency/"
    "Success Dam-Pool OUT 1HOUR/C:000000|Existing C:RainFRA/"
)
FREQUENCY_1 = FREQUENCY_0.replace("C:000000", "C:000001")
FREQUENCY_THIN = (
    "/RainFRA/ResSim-HourlySCC/Probability-Flow/Frequency Thin/"
    "Success Dam-Pool OUT 1HOUR/Existing C:RainFRA/"
)
OUTPUT_0 = (
    "/RainFRA/ResSim-HourlySCC/Event-Flow/Output Variable/"
    "Success Dam-Pool OUT 1HOUR/C:000000|Existing C:RainFRA/"
)
OUTPUT_1 = OUTPUT_0.replace("C:000000", "C:000001")
FIXTURE_METADATA_PATH = "tests/fixtures/dss/rainfra-realization-split-wat-output.dss"


def _declaration(*, frequency: bool) -> DssOutputDeclaration:
    return DssOutputDeclaration(
        owner_program="ResSim",
        owner_name="HourlySCC",
        element_tag="DSSOutput1",
        source=SourceReference(Path("RainFRA.simulation"), element="DSSOutput1"),
        name="Success Dam-Pool OUT 1HOUR",
        description="reservoir",
        dss_file=FIXTURE_METADATA_PATH,
        dss_path=FREQUENCY_1 if frequency else OUTPUT_1,
        x_parameter="Probability" if frequency else "Event",
        x_units="Exceedance" if frequency else None,
        y_parameter="Flow",
        y_type="Log" if frequency else "Flow",
        label="Realization 2" if frequency else None,
    )


def _simulation(
    *,
    frequency_outputs: tuple[DssOutputDeclaration, ...] | None = None,
    output_variables: tuple[DssOutputDeclaration, ...] | None = None,
    realizations: int = 2,
    lifecycles: int = 4,
    years: int = 100,
    f_part: str = "Existing C:RainFRA",
) -> SimulationConfig:
    sampler = ModelAlternative(
        program="Hydrologic Sampling",
        name="RainFRA",
        file="hs/RainFRA.hs",
        source=SourceReference(Path("RainFRA.simulation"), element="ModelAlternative"),
    )
    return SimulationConfig(
        name="RainFRA",
        f_part=f_part,
        configured_realizations=realizations,
        configured_lifecycles=lifecycles,
        years_in_realization=years,
        has_computed=True,
        compute_error=False,
        model_alternatives=(),
        hydrologic_sampler=sampler,
        frequency_outputs=(
            (_declaration(frequency=True),)
            if frequency_outputs is None
            else frequency_outputs
        ),
        output_variables=(
            (_declaration(frequency=False),)
            if output_variables is None
            else output_variables
        ),
    )


def _read_result(*pathnames: str) -> PairedDataReadResult:
    return read_paired_data_records(DSS_FIXTURE, pathnames)


def _record(
    pathname: str,
    *,
    ordinates: tuple[float, ...] = (0.25, 0.75),
    values: tuple[tuple[float | None, ...], ...] = ((10.0,), (5.0,)),
    labels: tuple[str, ...] = ("Curve",),
) -> PairedDataRecord:
    return PairedDataRecord(
        pathname=pathname,
        ordinates=ordinates,
        values=values,
        labels=labels,
        independent_units="Exceedance",
        dependent_units="",
        independent_type="PROB",
        dependent_type="Log",
    )


class DssResultTableTests(unittest.TestCase):
    read_result: PairedDataReadResult

    @classmethod
    def setUpClass(cls) -> None:
        cls.read_result = _read_result(
            FREQUENCY_0,
            FREQUENCY_1,
            FREQUENCY_THIN,
            OUTPUT_0,
            OUTPUT_1,
        )

    def test_only_a_single_missing_confidence_bound_endpoint_warns(self) -> None:
        for d_part, values, severity in (
            ("Frequency 05", ((10.0,), (5.0,), (None,)), "warning"),
            ("Frequency 95", ((None,), (5.0,), (2.0,)), "warning"),
            ("Frequency 05", ((10.0,), (None,), (2.0,)), "error"),
            ("Frequency 95", ((None,), (5.0,), (None,)), "error"),
            ("Frequency Thin", ((10.0,), (5.0,), (None,)), "error"),
        ):
            with self.subTest(d_part=d_part, values=values):
                path = FREQUENCY_THIN.replace("/Frequency Thin/", f"/{d_part}/")
                record = _record(path, ordinates=(0.25, 0.5, 0.75), values=values)
                original = tuple(item for item in self.read_result.records if item.pathname != path)
                result = build_dss_result_tables(_simulation(), replace(self.read_result, records=(*original, record)))
                self.assertEqual(
                    [severity],
                    [finding.severity for finding in result.findings
                     if finding.code == "frequency-value-missing" and finding.source_pathname == path],
                )

    def test_builds_separate_nullable_tables_from_wat_output(self) -> None:
        result = build_dss_result_tables(_simulation(), self.read_result)

        self.assertEqual(tuple(result.frequency_points.columns), FREQUENCY_POINT_COLUMNS)
        self.assertEqual(
            tuple(result.output_variable_cells.columns),
            OUTPUT_VARIABLE_CELL_COLUMNS,
        )
        self.assertEqual(len(result.frequency_points), 1_100)
        self.assertEqual(len(result.output_variable_cells), 550)
        self.assertEqual(
            result.output_variable_cells.groupby("realization_number", observed=True).size().to_dict(),
            {1: 100, 2: 450},
        )
        self.assertEqual(
            result.output_variable_cells.groupby("realization_number", observed=True)[
                "lifecycle_label"
            ].nunique().to_dict(),
            {1: 2, 2: 9},
        )
        rows_per_native_curve = result.output_variable_cells.groupby(
            ["realization_number", "lifecycle_label"], observed=True
        ).size()
        self.assertEqual(len(rows_per_native_curve), 11)
        self.assertEqual(set(rows_per_native_curve.tolist()), {50})
        self.assertEqual(
            result.frequency_points["record_scope"].value_counts().to_dict(),
            {"frequency": 550, "frequency_thin": 550},
        )
        self.assertEqual(
            len(result.frequency_points.loc[result.frequency_points["value"].isna()]),
            782,
        )
        self.assertEqual(
            len(
                result.output_variable_cells.loc[
                    result.output_variable_cells["value"].isna()
                ]
            ),
            391,
        )
        self.assertEqual(
            len(
                result.output_variable_cells.loc[
                    result.output_variable_cells["event_number"].isna()
                ]
            ),
            180,
        )
        self.assertEqual(str(result.frequency_points["value"].dtype), "Float64")
        self.assertEqual(str(result.frequency_points["realization_index"].dtype), "Int64")
        self.assertEqual(str(result.output_variable_cells["value"].dtype), "Float64")
        self.assertEqual(str(result.output_variable_cells["is_missing"].dtype), "boolean")
        self.assertTrue(
            result.output_variable_cells.loc[
                result.output_variable_cells["is_missing"], "value"
            ].isna().all()
        )
        self.assertEqual(result.source_state, self.read_result.source_state)

        self.assertEqual(result.frequency_coverage.declared_outputs, 1)
        self.assertEqual(result.frequency_coverage.expected_records, 3)
        self.assertEqual(result.frequency_coverage.present_records, 3)
        self.assertEqual(result.frequency_coverage.missing_records, 0)
        self.assertEqual(result.frequency_coverage.invalid_records, 2)
        self.assertEqual(result.frequency_coverage.incomplete_records, 2)
        self.assertEqual(result.frequency_coverage.row_count, 1_100)
        self.assertFalse(result.frequency_coverage.is_complete)

        self.assertEqual(result.output_variable_coverage.declared_outputs, 1)
        self.assertEqual(result.output_variable_coverage.expected_records, 2)
        self.assertEqual(result.output_variable_coverage.present_records, 2)
        self.assertEqual(result.output_variable_coverage.missing_records, 0)
        self.assertEqual(result.output_variable_coverage.invalid_records, 1)
        self.assertEqual(result.output_variable_coverage.incomplete_records, 1)
        self.assertEqual(result.output_variable_coverage.row_count, 550)
        self.assertFalse(result.output_variable_coverage.is_complete)

        finding_codes = {finding.code for finding in result.findings}
        self.assertIn("frequency-probability-order-invalid", finding_codes)
        self.assertIn("frequency-value-missing", finding_codes)
        self.assertIn("output-variable-value-missing", finding_codes)
        self.assertIn("output-variable-event-ordinate-invalid", finding_codes)
        self.assertIn("output-variable-lifecycle-count-mismatch", finding_codes)
        self.assertIn("output-variable-cell-duplicate", finding_codes)

    def test_expands_every_curve_in_a_valid_multi_curve_frequency_record(self) -> None:
        frequency_path = "/S/M/Probability-Flow/Frequency/O/C:000000|A:P/"
        thin_path = "/S/M/Probability-Flow/Frequency Thin/O/A:P/"
        declaration = DssOutputDeclaration(
            owner_program="ResSim",
            owner_name="M",
            element_tag="DSSOutput0",
            source=SourceReference(Path("S.simulation"), element="DSSOutput0"),
            name="O",
            dss_file="S.dss",
            dss_path=frequency_path,
            x_parameter="Probability",
            x_units="Exceedance",
            y_parameter="Flow",
            y_type="Log",
        )
        read_result = PairedDataReadResult(
            source=Path("S.dss").resolve(),
            source_state=DssFileState(1, 1, "a" * 64),
            records=(
                _record(
                    frequency_path,
                    ordinates=(0.1, 0.5, 0.9),
                    values=((10.0, 100.0), (8.0, 80.0), (2.0, 20.0)),
                    labels=("Lower", "Upper"),
                ),
                _record(
                    thin_path,
                    ordinates=(0.1, 0.5, 0.9),
                    values=((55.0,), (44.0,), (11.0,)),
                    labels=("All Realizations",),
                ),
            ),
        )

        result = build_dss_result_tables(
            _simulation(
                frequency_outputs=(declaration,),
                output_variables=(),
                realizations=1,
                lifecycles=1,
                years=1,
                f_part="A:P",
            ),
            read_result,
        )

        realization_rows = result.frequency_points.loc[
            result.frequency_points["record_scope"] == "frequency"
        ]
        self.assertEqual(
            list(
                realization_rows[
                    ["probability", "curve_index", "curve_label", "value"]
                ].itertuples(index=False, name=None)
            ),
            [
                (0.1, 0, "Lower", 10.0),
                (0.1, 1, "Upper", 100.0),
                (0.5, 0, "Lower", 8.0),
                (0.5, 1, "Upper", 80.0),
                (0.9, 0, "Lower", 2.0),
                (0.9, 1, "Upper", 20.0),
            ],
        )
        self.assertEqual(result.frequency_coverage.expected_records, 2)
        self.assertEqual(result.frequency_coverage.present_records, 2)
        self.assertEqual(result.frequency_coverage.invalid_records, 0)
        self.assertEqual(result.frequency_coverage.incomplete_records, 0)
        self.assertEqual(result.frequency_coverage.row_count, 9)

    def test_keeps_families_independent_when_records_are_missing(self) -> None:
        read_result = _read_result(FREQUENCY_0)

        result = build_dss_result_tables(_simulation(), read_result)

        self.assertEqual(len(result.frequency_points), 100)
        self.assertEqual(len(result.output_variable_cells), 0)
        self.assertEqual(result.frequency_coverage.present_records, 1)
        self.assertEqual(result.frequency_coverage.missing_records, 2)
        self.assertEqual(result.output_variable_coverage.present_records, 0)
        self.assertEqual(result.output_variable_coverage.missing_records, 2)
        self.assertEqual(
            sum(finding.code == "dss-record-missing" for finding in result.findings),
            4,
        )

    def test_reports_declared_file_and_record_metadata_mismatches(self) -> None:
        declaration = replace(
            _declaration(frequency=True),
            dss_file="runs/Elsewhere/Wrong.dss",
            x_units="Nonexceedance",
            y_type="Linear",
        )

        result = build_dss_result_tables(
            _simulation(
                frequency_outputs=(declaration,),
                output_variables=(),
            ),
            _read_result(FREQUENCY_0),
        )

        codes = [finding.code for finding in result.findings]
        self.assertIn("dss-source-file-mismatch", codes)
        self.assertEqual(codes.count("dss-record-metadata-mismatch"), 2)
        self.assertEqual(result.frequency_coverage.present_records, 1)
        self.assertEqual(result.frequency_coverage.missing_records, 2)

    def test_reports_invalid_probability_data_without_interpolation(self) -> None:
        template = "/S/M/Probability-Flow/Frequency/O/C:000000|A:P/"
        declaration = DssOutputDeclaration(
            owner_program="ResSim",
            owner_name="M",
            element_tag="DSSOutput0",
            source=SourceReference(Path("S.simulation"), element="DSSOutput0"),
            name="O",
            dss_file="S.dss",
            dss_path=template,
            x_parameter="Probability",
            x_units="Exceedance",
            y_parameter="Flow",
            y_type="Log",
        )
        record = _record(
            template,
            ordinates=(0.25, 0.25, 1.2),
            values=((10.0,), (7.0,), (5.0,)),
        )
        read_result = PairedDataReadResult(
            source=Path("S.dss").resolve(),
            source_state=DssFileState(1, 1, "a" * 64),
            records=(record,),
        )

        result = build_dss_result_tables(
            _simulation(
                frequency_outputs=(declaration,),
                output_variables=(),
                realizations=1,
                lifecycles=1,
                years=1,
                f_part="A:P",
            ),
            read_result,
        )

        self.assertEqual(result.frequency_points["probability"].tolist(), [0.25, 0.25, 1.2])
        self.assertEqual(result.frequency_coverage.invalid_records, 1)
        self.assertEqual(result.frequency_coverage.missing_records, 1)
        self.assertIn(
            "frequency-probability-invalid",
            {finding.code for finding in result.findings},
        )
        self.assertIn(
            "frequency-probability-order-invalid",
            {finding.code for finding in result.findings},
        )

    def test_rejects_duplicate_declaration_paths_from_valid_coverage(self) -> None:
        declaration = _declaration(frequency=True)
        read_result = _read_result(FREQUENCY_0, FREQUENCY_1, FREQUENCY_THIN)

        result = build_dss_result_tables(
            _simulation(
                frequency_outputs=(declaration, declaration),
                output_variables=(),
            ),
            read_result,
        )

        self.assertEqual(len(result.frequency_points), 1_100)
        self.assertEqual(result.frequency_coverage.declared_outputs, 2)
        self.assertEqual(result.frequency_coverage.invalid_declarations, 1)
        self.assertEqual(result.frequency_coverage.expected_records, 6)
        self.assertEqual(result.frequency_coverage.present_records, 3)
        self.assertEqual(
            sum(finding.code == "dss-path-duplicate" for finding in result.findings),
            3,
        )
        self.assertFalse(result.frequency_coverage.is_complete)

    def test_retains_incomplete_declarations_as_quality_findings(self) -> None:
        frequency = replace(
            _declaration(frequency=True),
            dss_file=None,
            dss_path=None,
        )
        output = replace(
            _declaration(frequency=False),
            dss_file=None,
            dss_path=None,
        )
        read_result = PairedDataReadResult(
            source=Path("empty.dss").resolve(),
            source_state=DssFileState(0, 0, "0" * 64),
            records=(),
        )

        result = build_dss_result_tables(
            _simulation(
                frequency_outputs=(frequency,),
                output_variables=(output,),
            ),
            read_result,
        )

        self.assertEqual(result.frequency_coverage.invalid_declarations, 1)
        self.assertEqual(result.output_variable_coverage.invalid_declarations, 1)
        self.assertTrue(result.frequency_points.empty)
        self.assertTrue(result.output_variable_cells.empty)
        self.assertEqual(
            {finding.code for finding in result.findings},
            {"dss-declaration-file-missing", "dss-declaration-path-missing"},
        )

    def test_empty_families_keep_stable_nullable_schemas(self) -> None:
        read_result = PairedDataReadResult(
            source=Path("empty.dss").resolve(),
            source_state=DssFileState(0, 0, "0" * 64),
            records=(),
        )

        result = build_dss_result_tables(
            _simulation(frequency_outputs=(), output_variables=()),
            read_result,
        )

        self.assertTrue(result.frequency_points.empty)
        self.assertTrue(result.output_variable_cells.empty)
        self.assertEqual(str(result.frequency_points["value"].dtype), "Float64")
        self.assertEqual(str(result.frequency_points["curve_label"].dtype), "string")
        self.assertEqual(str(result.output_variable_cells["event_number"].dtype), "Int64")
        self.assertEqual(str(result.output_variable_cells["is_missing"].dtype), "boolean")
        self.assertTrue(result.frequency_coverage.is_complete)
        self.assertTrue(result.output_variable_coverage.is_complete)

    def test_rejects_duplicate_paths_in_read_result(self) -> None:
        record = _record(FREQUENCY_0)
        read_result = PairedDataReadResult(
            source=Path("duplicate.dss").resolve(),
            source_state=DssFileState(0, 0, "0" * 64),
            records=(record, record),
        )

        with self.assertRaisesRegex(ValueError, "duplicate DSS pathnames"):
            build_dss_result_tables(
                _simulation(frequency_outputs=(), output_variables=()),
                read_result,
            )


if __name__ == "__main__":
    unittest.main()
