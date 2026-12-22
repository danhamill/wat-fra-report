from pathlib import Path
import shutil
import tempfile
import unittest

from wat_fra_report.results.hsr import (
    HsrParseError,
    discover_results,
    parse_hsr,
    parse_hsr_document,
)

from synthetic_study import SYNTHETIC_FIXTURES, build_run


FIXTURES = Path(__file__).parent / "fixtures"
HSR = SYNTHETIC_FIXTURES / "SyntheticRain-1.hsr"
HUNDRED_FOOT_DAM_HSR = FIXTURES / "hundredFootDam" / "A1-HSBS1.hsr"
SHAFER_HSR = FIXTURES / "shafer" / "Rain.hsr"
MALFORMED_HSR = FIXTURES / "malformed" / "bad.hsr"
WINDOWS_1252_HSR = FIXTURES / "encodings" / "windows-1252.hsr"


def test_hundred_foot_dam_starred_magnitude() -> None:
    result = parse_hsr(HUNDRED_FOOT_DAM_HSR, realization=3, lifecycle=5)
    event = next(event for event in result.events if event.water_year == 46)

    assert event.location == "CCP1"
    assert event.duration == "Days1"
    assert event.scaling_target == 24808.77
    assert event.magnitude == 6690.0


class ResultParserTests(unittest.TestCase):

    def test_parses_distribution_and_multiple_events(self) -> None:
        result = parse_hsr(HSR, realization=1, lifecycle=1)

        self.assertEqual(1, result.realization)
        self.assertEqual(1, result.lifecycle)
        self.assertTrue(result.is_complete)
        self.assertEqual(3, len(result.events))
        self.assertEqual(0.0001, result.events[0].exceedance_probability)
        self.assertEqual(0.005, result.events[1].exceedance_probability)
        self.assertEqual(800.0, result.events[1].magnitude)
        self.assertEqual("SYN-SYN N Inflow-Test", result.events[0].location)
        self.assertEqual("Days7", result.events[0].duration)
        self.assertEqual(0.5, result.events[0].stratification_weight)
        self.assertEqual(2.45, result.distributions[0].parameters["MeanLog"])
        self.assertEqual(0.39, result.distributions[0].parameters["StDvLog"])
        self.assertEqual(19, result.distributions[0].source.line)

    def test_parses_hundred_foot_dam_correlated_flow_events(self) -> None:
        result = parse_hsr(HUNDRED_FOOT_DAM_HSR, realization=3, lifecycle=5)

        self.assertTrue(result.is_complete)
        self.assertEqual(50, len(result.events))
        event = next(event for event in result.events if event.water_year == 46)
        self.assertEqual("18Feb1976, 00:00", event.start)
        self.assertEqual("16Mar1976, 00:00", event.end)
        self.assertEqual("2006", event.shape_set)
        self.assertEqual(0.0019, event.exceedance_probability)

    def test_parses_shafer_seven_day_flow_events(self) -> None:
        result = parse_hsr(SHAFER_HSR, realization=1, lifecycle=1)

        self.assertTrue(result.is_complete)
        self.assertEqual(33, len(result.events))
        first = result.events[0]
        self.assertEqual(1, first.water_year)
        self.assertEqual("SCC-SCC N Inflow", first.location)
        self.assertEqual("Days7", first.duration)
        self.assertEqual(0.9082, first.exceedance_probability)
        self.assertEqual(181.12, first.magnitude)
        self.assertIsNone(first.scaling_target)
        self.assertEqual(33, result.events[-1].water_year)
        self.assertEqual(16226.36, result.events[-1].magnitude)

    def test_serializes_events_and_parse_findings(self) -> None:
        parsed = parse_hsr(HSR, realization=1, lifecycle=1).to_dict(include_events=True)
        malformed = parse_hsr(MALFORMED_HSR, realization=1, lifecycle=1).to_dict()

        self.assertEqual("SYN-SYN N Inflow-Test", parsed["events"][0]["location"])
        self.assertEqual(str(HSR), parsed["events"][0]["source"]["path"])
        self.assertIn(malformed["findings"][0]["severity"], {"warning", "error"})
        self.assertIn("source", malformed["findings"][0])

    def test_preserves_windows_1252_hsr_bytes(self) -> None:
        document = parse_hsr_document(WINDOWS_1252_HSR, realization=1, lifecycle=1)

        self.assertEqual("cp1252", document.source.encoding)
        self.assertEqual(3, len(document.value.events))
        self.assertEqual(WINDOWS_1252_HSR.read_bytes(), document.serialize())

    def test_reports_malformed_event_and_count_mismatch(self) -> None:
        result = parse_hsr(MALFORMED_HSR, realization=1, lifecycle=1)

        messages = [finding.message for finding in result.findings]
        self.assertIn("Malformed hydrologic event row", messages)
        self.assertTrue(any("declares 2 events but 0" in message for message in messages))

    def test_discovery_records_missing_hsr(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = build_run(Path(directory) / "SyntheticRain")
            missing_hsr = next((root / "realization 2").rglob("*.hsr"))
            missing_hsr.unlink()
            inventory = discover_results(root)

        self.assertEqual(2, inventory.realization_count)
        self.assertEqual(2, inventory.lifecycle_count)
        self.assertEqual(1, inventory.hsr_count)
        self.assertEqual(1, inventory.complete_lifecycle_count)
        self.assertEqual(3, inventory.event_count)
        serialized = inventory.to_dict(include_events=True)
        self.assertEqual(3, len(serialized["lifecycles"][0]["events"]))
        missing = next(item for item in inventory.lifecycles if item.lifecycle == 2)
        self.assertEqual("error", missing.findings[0].severity)
        self.assertIn("missing", missing.findings[0].message)

    def test_rejects_missing_hsr_and_uninferrable_identity(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(FileNotFoundError, "HSR file not found"):
                parse_hsr(root / "missing.hsr", 1, 1)
            path = root / "test.hsr"
            path.write_text("", encoding="utf-8")
            with self.assertRaisesRegex(HsrParseError, "Cannot infer realization"):
                parse_hsr(path)

    def test_reports_invalid_headers_event_context_and_probability(self) -> None:
        text = """Realization-Specific Primary Flow Distributions:
Site: Family: Days7(Mean=bad, Sigma=inf)
Water Year: bad
Number of Events: many
Start Date&Time End Date&Time Exc.Prb.
01Jan3001, 00:00 02Jan3001, 00:00 0.5 Shape Type Site 10
Water Year: 3001
Number of Events: 1
Stratification Weight: nan
Duration: Days1
Start Date&Time End Date&Time Exc.Prb.
01Jan3001, 00:00 02Jan3001, 00:00 1.5 Shape Type Site 10
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.hsr"
            path.write_text(text, encoding="utf-8")
            result = parse_hsr(path, realization=1, lifecycle=2)

        messages = [finding.message for finding in result.findings]
        self.assertTrue(any("Invalid water year" in message for message in messages))
        self.assertTrue(any("Invalid Number of Events" in message for message in messages))
        self.assertTrue(any("no valid water year" in message for message in messages))
        self.assertTrue(any("outside [0, 1]" in message for message in messages))
        self.assertIsNone(result.distributions[0].parameters["Mean"])
        self.assertIsNone(result.distributions[0].parameters["Sigma"])
        self.assertIsNone(result.events[0].stratification_weight)

    def test_reports_no_events_and_multiple_discovery_results(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = build_run(Path(directory) / "SyntheticRain")
            hsr = next((root / "realization 1").rglob("*.hsr"))
            shutil.copy2(hsr, hsr.with_name("duplicate.hsr"))
            empty = Path(directory) / "empty.hsr"
            empty.write_text("Number of Events: 0", encoding="utf-8")

            result = parse_hsr(empty, realization=1, lifecycle=1)
            inventory = discover_results(root)
            with self.assertRaisesRegex(FileNotFoundError, "Run root not found"):
                discover_results(root / "absent")

        self.assertIn("No valid hydrologic event rows", result.findings[0].message)
        multiple = next(item for item in inventory.lifecycles if item.lifecycle == 1)
        self.assertIn("Multiple HSR files found: 2", multiple.findings[0].message)


if __name__ == "__main__":
    unittest.main()
