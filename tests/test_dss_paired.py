from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from hecdss.record_type import RecordType

from wat_fra_report.results.dss_paired import DssReadError, read_paired_data_records


DSS_FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "dss"
    / "rainfra-realization-split-wat-output.dss"
)
EXPECTED_FIXTURE_SIZE = 829_520
EXPECTED_FIXTURE_SHA256 = "d4c8bc5cc6b57cb30bd47bea72beb66bedb4bfd6322d75640e190aaf54da7db8"
FREQUENCY_PATH = (
    "/RainFRA/ResSim-HourlySCC/Probability-Flow/Frequency/"
    "Success Dam-Pool OUT 1HOUR/C:000000|Existing C:RainFRA/"
)
THIN_PATH = (
    "/RainFRA/ResSim-HourlySCC/Probability-Flow/Frequency Thin/"
    "Success Dam-Pool OUT 1HOUR/Existing C:RainFRA/"
)
OUTPUT_VARIABLE_PATH = (
    "/RainFRA/ResSim-HourlySCC/Event-Flow/Output Variable/"
    "Success Dam-Pool OUT 1HOUR/C:000001|Existing C:RainFRA/"
)
LOCATION_INFO_PATH = "/RainFRA/ResSim-HourlySCC/Location Info////"


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _fixture_state() -> tuple[int, int, str]:
    stat = DSS_FIXTURE.stat()
    return stat.st_size, stat.st_mtime_ns, _digest(DSS_FIXTURE)


class DssPairedDataTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture_state = _fixture_state()
        if cls.fixture_state[0] != EXPECTED_FIXTURE_SIZE:
            raise AssertionError("WAT DSS fixture size does not match its provenance")
        if cls.fixture_state[2] != EXPECTED_FIXTURE_SHA256:
            raise AssertionError("WAT DSS fixture hash does not match its provenance")

    @classmethod
    def tearDownClass(cls) -> None:
        if _fixture_state() != cls.fixture_state:
            raise AssertionError("Read-only adapter tests changed the WAT DSS fixture")

    def test_reads_wat_frequency_records_without_changing_source(self) -> None:
        before = _fixture_state()

        result = read_paired_data_records(DSS_FIXTURE, (THIN_PATH, FREQUENCY_PATH))

        self.assertEqual(_fixture_state(), before)
        self.assertEqual(result.source, DSS_FIXTURE.resolve())
        self.assertEqual(result.source_state.size, before[0])
        self.assertEqual(result.source_state.modified_ns, before[1])
        self.assertEqual(result.source_state.sha256, before[2])
        self.assertEqual(
            [record.pathname for record in result.records],
            [THIN_PATH, FREQUENCY_PATH],
        )

        thin, frequency = result.records
        self.assertEqual(thin.ordinate_count, 550)
        self.assertEqual(thin.curve_count, 1)
        self.assertEqual(thin.missing_value_count, 391)
        self.assertAlmostEqual(thin.ordinates[0], 0.0033222591362126247)
        self.assertEqual(thin.ordinates[-1], 1.0)
        self.assertAlmostEqual(thin.values[0][0] or 0.0, 74701.90960833737)
        self.assertIsNone(thin.values[-1][0])
        self.assertEqual(thin.labels, ("All Realizations",))
        self.assertEqual(thin.independent_units, "Exceedance")
        self.assertEqual(thin.dependent_units, "")
        self.assertEqual(thin.independent_type, "PROB")
        self.assertEqual(thin.dependent_type, "Log")

        self.assertEqual(frequency.ordinate_count, 100)
        self.assertEqual(frequency.curve_count, 1)
        self.assertEqual(frequency.missing_value_count, 0)
        self.assertEqual(frequency.labels, ("Realization 1",))
        self.assertAlmostEqual(frequency.values[0][0] or 0.0, 57881.0757256255)
        self.assertEqual(frequency.values[-1][0], 1010.0)

    def test_converts_wat_no_data_without_losing_event_lifecycle_cells(self) -> None:
        result = read_paired_data_records(DSS_FIXTURE, (OUTPUT_VARIABLE_PATH,))

        record = result.records[0]
        self.assertEqual(record.ordinate_count, 50)
        self.assertEqual(record.curve_count, 9)
        self.assertEqual(record.missing_value_count, 391)
        self.assertEqual(
            record.labels,
            tuple(f"lifecycle {number}" for number in range(21, 30)),
        )
        self.assertEqual(
            record.values[0],
            (None, None, None, None, None, None, None, 932.6912854777379, 1010.0),
        )
        self.assertEqual(record.values[-1], (None,) * 9)

    def test_matches_wat_catalog_paths_case_insensitively(self) -> None:
        result = read_paired_data_records(DSS_FIXTURE, (FREQUENCY_PATH.lower(),))

        self.assertEqual(result.records[0].pathname, FREQUENCY_PATH)

    def test_rejects_missing_file_without_creating_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.dss"

            with self.assertRaises(DssReadError) as caught:
                read_paired_data_records(path, (FREQUENCY_PATH,))

            self.assertFalse(path.exists())
        self.assertEqual(caught.exception.code, "dss-file-missing")
        self.assertEqual(caught.exception.to_dict()["source"], str(path.resolve()))

    def test_rejects_invalid_requested_path_collections(self) -> None:
        cases = ((), ("",), (FREQUENCY_PATH, FREQUENCY_PATH.lower()))

        for pathnames in cases:
            with self.subTest(pathnames=pathnames):
                with self.assertRaises(ValueError):
                    read_paired_data_records(DSS_FIXTURE, pathnames)
        with self.assertRaises(TypeError):
            read_paired_data_records(DSS_FIXTURE, FREQUENCY_PATH)

    def test_can_skip_missing_paths_for_partial_report_coverage(self) -> None:
        missing = "/NOT/PRESENT/IN/THIS/FILE/ALT:PERIOD/"

        result = read_paired_data_records(
            DSS_FIXTURE,
            (missing, FREQUENCY_PATH),
            allow_missing=True,
        )

        self.assertEqual(
            tuple(record.pathname for record in result.records),
            (FREQUENCY_PATH,),
        )

    def test_reports_missing_path_and_non_paired_wat_record(self) -> None:
        cases = (
            ("/NOT/PRESENT/IN/THIS/FILE/ALT:PERIOD/", "dss-path-missing"),
            (LOCATION_INFO_PATH, "dss-record-not-paired-data"),
        )

        for pathname, expected_code in cases:
            with self.subTest(pathname=pathname):
                with self.assertRaises(DssReadError) as caught:
                    read_paired_data_records(DSS_FIXTURE, (pathname,))
                self.assertEqual(caught.exception.code, expected_code)
                self.assertEqual(caught.exception.pathname, pathname)

    def test_reports_invalid_native_shape(self) -> None:
        class FakeCatalog:
            uncondensed_paths = [FREQUENCY_PATH]

            @staticmethod
            def get_record_type(pathname: str) -> RecordType:
                return RecordType.PairedData

        class FakeDss:
            def __enter__(self) -> FakeDss:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            @staticmethod
            def get_catalog() -> FakeCatalog:
                return FakeCatalog()

            @staticmethod
            def get(pathname: str) -> object:
                return SimpleNamespace(
                    ordinates=SimpleNamespace(shape=(3,), tolist=lambda: [0.1, 0.5, 0.9]),
                    values=SimpleNamespace(shape=(2, 1), tolist=lambda: [[1.0], [2.0]]),
                    labels=["Curve"],
                )

        with patch("wat_fra_report.results.dss_paired.HecDss", return_value=FakeDss()):
            with self.assertRaises(DssReadError) as caught:
                read_paired_data_records(DSS_FIXTURE, (FREQUENCY_PATH,))

        self.assertEqual(caught.exception.code, "dss-shape-invalid")

    def test_reports_native_none_as_read_failure(self) -> None:
        catalog = SimpleNamespace(
            uncondensed_paths=[FREQUENCY_PATH],
            get_record_type=lambda pathname: RecordType.PairedData,
        )
        dss = MagicMock()
        dss.__enter__.return_value = dss
        dss.get_catalog.return_value = catalog
        dss.get.return_value = None

        with patch("wat_fra_report.results.dss_paired.HecDss", return_value=dss):
            with self.assertRaises(DssReadError) as caught:
                read_paired_data_records(DSS_FIXTURE, (FREQUENCY_PATH,))

        self.assertEqual(caught.exception.code, "dss-read-failed")
        self.assertEqual(caught.exception.pathname, FREQUENCY_PATH)

    def test_prioritizes_changed_source_over_read_failure(self) -> None:
        successful = read_paired_data_records(DSS_FIXTURE, (FREQUENCY_PATH,))
        changed = replace(successful.source_state, sha256="0" * 64)

        with (
            patch(
                "wat_fra_report.results.dss_paired._capture_file_state",
                side_effect=(successful.source_state, changed),
            ),
            patch(
                "wat_fra_report.results.dss_paired._read_records",
                side_effect=RuntimeError("native read failed"),
            ),
        ):
            with self.assertRaises(DssReadError) as caught:
                read_paired_data_records(DSS_FIXTURE, (FREQUENCY_PATH,))

        self.assertEqual(caught.exception.code, "dss-file-changed")
        self.assertIsInstance(caught.exception.__cause__, DssReadError)

    def test_classifies_permission_and_other_native_failures(self) -> None:
        cases = (
            (PermissionError("locked"), "dss-file-busy"),
            (RuntimeError("native failure"), "dss-read-failed"),
        )

        for failure, expected_code in cases:
            with self.subTest(expected_code=expected_code):
                with patch(
                    "wat_fra_report.results.dss_paired._read_records",
                    side_effect=failure,
                ):
                    with self.assertRaises(DssReadError) as caught:
                        read_paired_data_records(DSS_FIXTURE, (FREQUENCY_PATH,))
                self.assertEqual(caught.exception.code, expected_code)


if __name__ == "__main__":
    unittest.main()
