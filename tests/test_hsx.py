from pathlib import Path
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

from wat_fra_report.results.hsx import (
    HsxParseError,
    discover_hsx_results,
    parse_hsx,
    parse_hsx_document,
)

from synthetic_study import SYNTHETIC_FIXTURES, build_run


HSX = SYNTHETIC_FIXTURES / "SyntheticRain-1.hsx"


class HsxParserTests(unittest.TestCase):
    def test_parses_sampling_and_hydrograph_dates(self) -> None:
        result = parse_hsx(HSX, realization=1, lifecycle=1)

        self.assertEqual(1, result.realization)
        self.assertEqual(1, result.lifecycle)
        self.assertEqual("SyntheticRain", result.sampler_name)
        self.assertTrue(result.is_complete)
        self.assertEqual(3, len(result.events))
        event = result.events[0]
        self.assertEqual(3001, event.water_year)
        self.assertEqual("1 January 3001, 00:00", event.sampling_window_start)
        self.assertEqual("31 December 3001, 00:00", event.sampling_window_end)
        self.assertEqual("01Jan3001", event.sampled_date)
        self.assertEqual(1, event.sampled_day_of_year)
        self.assertEqual("01Jan3001, 00:00", event.hydrograph_start)
        self.assertEqual("08Jan3001, 00:00", event.hydrograph_end)
        self.assertEqual("SyntheticShapes", event.shape_set)
        self.assertEqual(("SYN-SYN N Inflow-Test",), event.locations)
        self.assertEqual(("HdWtr",), event.event_types)
        self.assertEqual(0.5, event.stratification_weight)

    def test_preserves_hundred_foot_dam_rollover_and_leap_day(self) -> None:
        path = Path(__file__).parent / "fixtures" / "hundredFootDam" / "A1-HSBS1.hsx"
        result = parse_hsx(path, realization=3, lifecycle=5)

        self.assertTrue(result.is_complete)
        self.assertEqual(50, len(result.events))
        first = next(event for event in result.events if event.water_year == 1)
        self.assertEqual("15 November 1930, 00:00", first.sampling_window_start)
        self.assertEqual("06Jun1931", first.sampled_date)
        self.assertEqual(522, first.sampled_day_of_year)
        leap = next(event for event in result.events if event.water_year == 46)
        self.assertEqual("29Feb1976", leap.sampled_date)
        self.assertEqual(425, leap.sampled_day_of_year)
        self.assertEqual("18Feb1976, 00:00", leap.hydrograph_start)
        self.assertEqual("16Mar1976, 00:00", leap.hydrograph_end)

    def test_parses_shafer_events_and_preserves_seven_day_output(self) -> None:
        path = Path(__file__).parent / "fixtures" / "shafer" / "Rain.hsx"
        document = parse_hsx_document(path, realization=1, lifecycle=1)
        result = document.value

        self.assertTrue(result.is_complete)
        self.assertEqual("RainHS", result.sampler_name)
        self.assertEqual(33, len(result.events))
        first = result.events[0]
        self.assertEqual(1, first.water_year)
        self.assertEqual("01Dec3000", first.sampled_date)
        self.assertEqual("2016", first.shape_set)
        self.assertEqual(("SCC-SCC N Inflow-Tule",), first.locations)

        root = ET.fromstring(document.serialize())
        location = root.find("./WaterYears/WaterYear[@WaterYearNum='1']/Events/Event/Location")
        assert location is not None
        target = location.find("Magnitude")
        output = location.find("DurationOutputList/Entry[@Granul='Days'][@Value='7.0']")
        assert target is not None and output is not None
        self.assertEqual(181.12456296906464, float(target.attrib["Days7"]))
        self.assertAlmostEqual(
            float(target.attrib["Days7"]), float(output.attrib["Magnitude"]), delta=1e-12
        )

    def test_serializes_sampling_season_events(self) -> None:
        result = parse_hsx(HSX, realization=1, lifecycle=1)
        serialized = result.to_dict(include_events=True)

        self.assertEqual("01Jan3001", serialized["events"][0]["sampled_date"])
        self.assertEqual(str(HSX), serialized["events"][0]["source"]["path"])

    def test_preserves_exact_hsx_bytes(self) -> None:
        document = parse_hsx_document(HSX, realization=1, lifecycle=1)

        self.assertEqual("utf-8", document.source.encoding)
        self.assertEqual(HSX.read_bytes(), document.serialize())

    def test_discovers_hsx_independently_of_hsr(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = build_run(Path(directory) / "SyntheticRain")
            for hsr in root.rglob("*.hsr"):
                hsr.unlink()

            inventory = discover_hsx_results(root)

        self.assertEqual(2, inventory.realization_count)
        self.assertEqual(2, inventory.lifecycle_count)
        self.assertEqual(2, inventory.hsx_count)
        self.assertEqual(2, inventory.complete_lifecycle_count)
        self.assertEqual(6, inventory.event_count)
        serialized = inventory.to_dict(include_events=True)
        self.assertEqual(3, len(serialized["lifecycles"][0]["events"]))

    def test_discovery_records_missing_hsx(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = build_run(Path(directory) / "SyntheticRain")
            missing_hsx = next((root / "realization 2").rglob("*.hsx"))
            missing_hsx.unlink()

            inventory = discover_hsx_results(root)

        self.assertEqual(1, inventory.hsx_count)
        self.assertEqual(1, inventory.complete_lifecycle_count)
        missing = next(item for item in inventory.lifecycles if item.lifecycle == 2)
        self.assertIn("missing", missing.findings[0].message)

    def test_rejects_invalid_hsx_sources_and_uninferrable_identity(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = root / "missing.hsx"
            malformed = root / "malformed.hsx"
            malformed.write_text("<HSLifecycle>", encoding="utf-8")
            wrong_root = root / "wrong.hsx"
            wrong_root.write_text("<Other />", encoding="utf-8")
            valid = root / "valid.hsx"
            valid.write_text("<HSLifecycle />", encoding="utf-8")

            with self.assertRaisesRegex(FileNotFoundError, "HSX file not found"):
                parse_hsx(missing, 1, 1)
            with self.assertRaisesRegex(HsxParseError, "Invalid XML"):
                parse_hsx(malformed, 1, 1)
            with self.assertRaisesRegex(HsxParseError, "Expected HSLifecycle"):
                parse_hsx(wrong_root, 1, 1)
            with self.assertRaisesRegex(HsxParseError, "Cannot infer realization"):
                parse_hsx(valid)
            empty_result = parse_hsx(valid, realization=1, lifecycle=1)

        self.assertIn("No HSX events were parsed", empty_result.findings[0].message)
        serialized = empty_result.to_dict(include_events=False)
        self.assertNotIn("events", serialized)
        self.assertEqual("error", serialized["findings"][0]["severity"])

    def test_reports_invalid_water_year_event_and_optional_values(self) -> None:
        xml = """<HSLifecycle>
<WaterYears>
  <WaterYear WaterYearNum="bad" />
  <WaterYear WaterYearNum="3001" DateStart=" " StratificationWeight="nan">
    <Events><Event EventDayOfYear="first"><Location Name=" " /></Event></Events>
  </WaterYear>
  <WaterYear WaterYearNum="3002" DateStart="a" DateEnd="b"><Events /></WaterYear>
  <WaterYear WaterYearNum="3003" DateStart="a" DateEnd="b" StratificationWeight="bad" />
</WaterYears>
</HSLifecycle>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.hsx"
            path.write_text(xml, encoding="utf-8")
            result = parse_hsx(path, realization=2, lifecycle=3)

        messages = [finding.message for finding in result.findings]
        self.assertTrue(any("Invalid WaterYearNum" in message for message in messages))
        self.assertTrue(any("missing required DateStart" in message for message in messages))
        self.assertTrue(any("Invalid StratificationWeight" in message for message in messages))
        self.assertTrue(any("Invalid EventDayOfYear" in message for message in messages))
        self.assertTrue(any("no named locations" in message for message in messages))
        self.assertTrue(any("contains no events" in message for message in messages))
        self.assertEqual((None, None, None), (
            result.sampler_name,
            result.sampler_type,
            result.sampling_method,
        ))

    def test_discovery_reports_multiple_hsx_files_and_missing_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = build_run(Path(directory) / "SyntheticRain")
            hsx = next((root / "realization 1").rglob("*.hsx"))
            shutil.copy2(hsx, hsx.with_name("duplicate.hsx"))

            inventory = discover_hsx_results(root)
            with self.assertRaisesRegex(FileNotFoundError, "Run root not found"):
                discover_hsx_results(root / "absent")

        multiple = next(item for item in inventory.lifecycles if item.lifecycle == 1)
        self.assertIn("Multiple HSX files found: 2", multiple.findings[0].message)


if __name__ == "__main__":
    unittest.main()
