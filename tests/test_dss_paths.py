from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from wat_fra_report.results.dss_paths import (
    DssPathMetadataError,
    WatRunIdentity,
    derive_frequency_thin_pathname,
    generate_output_variable_pathnames,
    generate_realization_pathnames,
    parse_aggregate_f_part,
    parse_dss_pathname,
    parse_wat_run_identity,
    resolve_aggregate_dss_file,
)


TEMPLATE = (
    "/Rain/Hydrologic Sampling-RainHS/Probability-Flow/Frequency/"
    "SCC-SCC N Inflow-Tule - PEAK/C:000332|WCM:RainAP/"
)
OUTPUT_VARIABLE_TEMPLATE = (
    "/Rain/Hydrologic Sampling-RainHS/Event-Flow/Output Variable/"
    "SCC-SCC N Inflow-Tule - PEAK/C:000332|WCM:RainAP/"
)


class DssPathTests(unittest.TestCase):

    def test_parses_six_part_pathname_without_changing_source_text(self) -> None:
        pathname = parse_dss_pathname(TEMPLATE)

        self.assertEqual(
            pathname.parts,
            (
                "Rain",
                "Hydrologic Sampling-RainHS",
                "Probability-Flow",
                "Frequency",
                "SCC-SCC N Inflow-Tule - PEAK",
                "C:000332|WCM:RainAP",
            ),
        )
        self.assertEqual(str(pathname), TEMPLATE)

    def test_parses_run_identity_and_zero_based_f_part(self) -> None:
        identity = parse_wat_run_identity("WCM:RainAP")
        f_part = parse_aggregate_f_part("C:000001|WCM:RainAP")

        self.assertEqual(identity, WatRunIdentity("WCM", "RainAP"))
        self.assertEqual(f_part.realization_index, 1)
        self.assertEqual(f_part.index_width, 6)
        self.assertEqual(f_part.run_identity, identity)
        self.assertEqual(f_part.for_realization(0), "C:000000|WCM:RainAP")

    def test_generates_every_configured_realization_from_template(self) -> None:
        records = generate_realization_pathnames(TEMPLATE, 333, "WCM:RainAP")

        self.assertEqual(len(records), 333)
        self.assertEqual(records[0].realization_index, 0)
        self.assertEqual(records[0].realization_number, 1)
        self.assertTrue(records[0].dss_path.endswith("/C:000000|WCM:RainAP/"))
        self.assertEqual(records[1].realization_number, 2)
        self.assertTrue(records[1].dss_path.endswith("/C:000001|WCM:RainAP/"))
        self.assertEqual(records[-1].realization_index, 332)
        self.assertEqual(records[-1].realization_number, 333)
        self.assertEqual(records[-1].dss_path, TEMPLATE)
        self.assertTrue(
            all(record.pathname.parts[:5] == records[0].pathname.parts[:5] for record in records)
        )

    def test_generates_output_variable_paths_with_required_d_part(self) -> None:
        records = generate_output_variable_pathnames(
            OUTPUT_VARIABLE_TEMPLATE,
            333,
            "WCM:RainAP",
        )

        self.assertEqual(len(records), 333)
        self.assertEqual(records[0].realization_index, 0)
        self.assertEqual(records[0].realization_number, 1)
        self.assertTrue(records[0].dss_path.endswith("/C:000000|WCM:RainAP/"))
        self.assertEqual(records[1].realization_index, 1)
        self.assertEqual(records[1].realization_number, 2)
        self.assertTrue(records[1].dss_path.endswith("/C:000001|WCM:RainAP/"))
        self.assertEqual(records[-1].realization_index, 332)
        self.assertEqual(records[-1].realization_number, 333)
        self.assertEqual(records[-1].dss_path, OUTPUT_VARIABLE_TEMPLATE)
        self.assertEqual(records[0].pathname.d, "Output Variable")
        self.assertTrue(
            all(record.pathname.parts[:5] == records[0].pathname.parts[:5] for record in records)
        )

    def test_derives_all_realization_frequency_thin_path(self) -> None:
        pathname = derive_frequency_thin_pathname(TEMPLATE, "WCM:RainAP")

        self.assertEqual(
            str(pathname),
            "/Rain/Hydrologic Sampling-RainHS/Probability-Flow/Frequency Thin/"
            "SCC-SCC N Inflow-Tule - PEAK/WCM:RainAP/",
        )
        self.assertEqual(pathname.parts[:3], parse_dss_pathname(TEMPLATE).parts[:3])
        self.assertEqual(pathname.e, parse_dss_pathname(TEMPLATE).e)

    def test_owner_qualified_paths_preserve_the_declared_f_part_context(self) -> None:
        stem = "/A1-HSBS1/ResSim-A1/Probability-Flow/Frequency/CCP1 IN 1DAY/"
        context = "A1:HSBS1:ResSim-A1"
        template = f"{stem}C:000004|{context}/"
        records = generate_realization_pathnames(template, 5, "A1:HSBS1")
        self.assertEqual([record.dss_path for record in records], [f"{stem}C:{index:06d}|{context}/" for index in range(5)])
        self.assertEqual(str(derive_frequency_thin_pathname(template, "A1:HSBS1")),
                         f"{stem.replace('/Frequency/', '/Frequency Thin/')}{context}/")
        output = template.replace("/Frequency/", "/Output Variable/")
        self.assertTrue(generate_output_variable_pathnames(output, 5, "A1:HSBS1")[0].dss_path.endswith(f"C:000000|{context}/"))
        with self.assertRaisesRegex(DssPathMetadataError, "does not match simulation FPart"):
            generate_realization_pathnames(template, 5, "A1:Other")

    def test_rejects_malformed_or_inconsistent_metadata(self) -> None:
        cases = (
            (
                lambda: parse_dss_pathname("Rain/A/B/C/D/F"),
                "dss-path-invalid",
            ),
            (
                lambda: parse_dss_pathname("/Rain/A/B/C/D/"),
                "dss-path-invalid",
            ),
            (
                lambda: parse_aggregate_f_part("000001|WCM:RainAP"),
                "dss-f-part-invalid",
            ),
            (
                lambda: parse_aggregate_f_part("C:one|WCM:RainAP"),
                "dss-f-part-invalid",
            ),
            (
                lambda: parse_wat_run_identity("WCM"),
                "dss-run-identity-invalid",
            ),
            (
                lambda: generate_realization_pathnames(TEMPLATE, 0, "WCM:RainAP"),
                "dss-realization-count-invalid",
            ),
            (
                lambda: generate_realization_pathnames(TEMPLATE, 333, "Other:RainAP"),
                "dss-run-identity-mismatch",
            ),
            (
                lambda: generate_realization_pathnames(TEMPLATE, 332, "WCM:RainAP"),
                "dss-realization-index-invalid",
            ),
            (
                lambda: derive_frequency_thin_pathname(
                    TEMPLATE.replace("/Frequency/", "/Frequency Full/"),
                    "WCM:RainAP",
                ),
                "dss-path-purpose-invalid",
            ),
            (
                lambda: derive_frequency_thin_pathname(
                    OUTPUT_VARIABLE_TEMPLATE,
                    "WCM:RainAP",
                ),
                "dss-path-purpose-invalid",
            ),
            (
                lambda: generate_output_variable_pathnames(
                    TEMPLATE,
                    333,
                    "WCM:RainAP",
                ),
                "dss-path-purpose-invalid",
            ),
        )
        for operation, expected_code in cases:
            with self.subTest(expected_code=expected_code):
                with self.assertRaises(DssPathMetadataError) as caught:
                    operation()
                self.assertEqual(caught.exception.code, expected_code)

    def test_resolves_aggregate_file_and_validates_folder_identity(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            study = Path(directory)
            result = resolve_aggregate_dss_file(
                study,
                r"runs\WCM\RainAP\Rain.dss",
                WatRunIdentity("WCM", "RainAP"),
            )

        self.assertEqual(result, study.resolve() / "runs" / "WCM" / "RainAP" / "Rain.dss")

    def test_rejects_unsafe_or_mismatched_aggregate_file_metadata(self) -> None:
        identity = WatRunIdentity("WCM", "RainAP")
        cases = (
            (r"C:\outside\Rain.dss", "dss-file-invalid"),
            ("runs/WCM/RainAP/../../outside.dss", "dss-file-invalid"),
            ("elsewhere/WCM/RainAP/Rain.dss", "dss-file-invalid"),
            ("runs/WCM/RainAP/Rain.txt", "dss-file-invalid"),
            ("runs/Other/RainAP/Rain.dss", "dss-run-identity-mismatch"),
        )
        with tempfile.TemporaryDirectory() as directory:
            study = Path(directory)
            for metadata_path, expected_code in cases:
                with self.subTest(metadata_path=metadata_path):
                    with self.assertRaises(DssPathMetadataError) as caught:
                        resolve_aggregate_dss_file(study, metadata_path, identity)
                    self.assertEqual(caught.exception.code, expected_code)


if __name__ == "__main__":
    unittest.main()
