from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

import pytest

from wat_fra_report.archive import archive_report
from wat_fra_report.cli import main
from wat_fra_report.models import SamplingSeasonInventory
from wat_fra_report.results.hsx import parse_hsx
from wat_fra_report.reports import ReportPreflightError, ReportSelection
from wat_fra_report.reports.sampling_season import (
    SAMPLING_SEASON_REPORT,
    SamplingSeasonInputs,
    _build_records,
    _configured_bands,
    _configured_date,
    _distribution_bars,
    _outside_configured_windows,
    _parse_hec_datetime,
    _sources,
)

from synthetic_study import build_study


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def hundred_foot_dam_season_records():
    path = FIXTURES / "hundredFootDam" / "A1-HSBS1.hsx"
    lifecycle = parse_hsx(path, realization=3, lifecycle=5)
    return _build_records(
        SamplingSeasonInventory(
            run_root=path.parent,
            realization_count=1,
            lifecycle_count=1,
            hsx_count=1,
            complete_lifecycle_count=1,
            event_count=len(lifecycle.events),
            lifecycles=(lifecycle,),
        )
    )


def test_hundred_foot_dam_cross_year_events_have_no_date_diagnostics(hundred_foot_dam_season_records):
    records, findings = hundred_foot_dam_season_records
    assert len(records) == 50
    assert not findings


class SamplingSeasonReportTests(unittest.TestCase):
    def _selection(self, study: Path) -> ReportSelection:
        return ReportSelection(
            study,
            study / "wat" / "sims" / "SyntheticRain.simulation",
        )

    def _prepare_synthetic_study(self):
        with TemporaryDirectory() as directory:
            study = build_study(Path(directory) / "study")
            return SAMPLING_SEASON_REPORT.prepare(self._selection(study))

    def test_prepares_hsx_without_hsr(self) -> None:
        with TemporaryDirectory() as directory:
            study = build_study(Path(directory) / "study")
            for hsr in study.rglob("*.hsr"):
                hsr.unlink()

            prepared = SAMPLING_SEASON_REPORT.prepare(self._selection(study))

        self.assertEqual("sampling-season", prepared.report_id)
        self.assertEqual(2, prepared.coverage["hsx_files"])
        self.assertEqual(6, prepared.coverage["event_count"])
        self.assertTrue(prepared.is_valid)
        self.assertEqual(1, prepared.quality["warnings"])
        self.assertFalse(any(source.path.suffix == ".hsr" for source in prepared.sources))
        self.assertEqual(2, sum(source.path.suffix == ".hsx" for source in prepared.sources))

    def test_report_separates_sampled_sampling_and_hydrograph_dates(self) -> None:
        prepared = self._prepare_synthetic_study()

        html = SAMPLING_SEASON_REPORT.render(prepared)

        self.assertIn("SyntheticRain Sampling Season Report", html)
        self.assertIn("Configured sampling seasons", html)
        self.assertIn("Seasonal date distributions", html)
        self.assertIn("Sampled event date, Dec 31–Jan 6: 2 events", html)
        self.assertIn("Hydrograph start, Jan 28–Feb 3: 2 events", html)
        self.assertIn("Hydrograph end, Mar 3–Mar 9: 2 events", html)
        self.assertIn("The shading marks when event dates can be sampled", html)
        self.assertIn("Sampled event date", html)
        self.assertIn("Hydrograph start", html)
        self.assertIn("Hydrograph end", html)
        self.assertNotIn("Distinct hydrograph windows", html)
        duration_section = html.split("<h2>Hydrograph duration distribution</h2>", 1)[1].split("</section>", 1)[0]
        self.assertIn("id='duration-chart'", duration_section.split("<table>", 1)[0])
        self.assertNotIn("<th>Distribution</th>", duration_section)
        events_section = html.split("id='event-details'>", 1)[1]
        self.assertIn("Shared locations: ", events_section)
        self.assertNotIn("<th>Location</th>", events_section)
        shape_usage = html.split("id='shape-set-usage'>", 1)[1].split("</section>", 1)[0]
        self.assertIn("<td>SyntheticShapes</td><td>6</td><td>100.00%</td></tr>", shape_usage)
        self.assertNotIn("Weighted share", shape_usage)
        self.assertNotIn("<th>Sampled date</th>", shape_usage)
        self.assertNotIn("<th>Hydrograph start</th>", shape_usage)
        self.assertIn("<a href='#event-details'>Event details</a>", shape_usage)
        self.assertIn("<th>Event</th><th>Hydrograph start</th><th>Peak date</th><th>Hydrograph end</th>", events_section)
        event_table = events_section.split("<table id='event-table'>", 1)[1].split("</table>", 1)[0]
        expected_source = Path("runs", "Existing_Conditions", "SyntheticRain", "realization 1", "lifecycle 1",
                               "Hydrologic Sampling", "SyntheticRain.hsx")
        self.assertIn(f"<td>{expected_source}</td>", event_table)
        self.assertNotIn(str(prepared.study), event_table)
        self.assertIn(
            "<details id='realization-consistency'><summary class='section-summary'>"
            "Realization consistency (2 realizations)</summary>",
            html,
        )
        self.assertNotIn("<details id='realization-consistency' open", html)
        self.assertIn("01Jan", html)
        self.assertIn("Jan 1", html)
        self.assertIn("Jan 8", html)
        self.assertNotIn("Exceedance probability", html)

    def test_realized_window_filter_lists_event_identifiers_and_outside_endpoints(self) -> None:
        prepared = self._prepare_synthetic_study()
        inputs = prepared.payload
        assert isinstance(inputs, SamplingSeasonInputs)
        record = inputs.records[0]
        start = _parse_hec_datetime("31Dec3000, 00:00")
        end = _parse_hec_datetime("01Jan3002, 00:00")
        records = (
            replace(record, hydrograph_start=start, hydrograph_end=record.sampling_end),
            replace(record, lifecycle=2, hydrograph_start=record.sampling_start, hydrograph_end=end),
            replace(record, lifecycle=3, hydrograph_start=start, hydrograph_end=end),
            replace(record, lifecycle=4, hydrograph_start=record.sampling_start, hydrograph_end=record.sampling_end),
            replace(record, lifecycle=5, hydrograph_start=start, hydrograph_end=start),
            replace(record, lifecycle=6, hydrograph_start=end, hydrograph_end=end),
        )
        html = SAMPLING_SEASON_REPORT.render(replace(prepared, payload=replace(inputs, records=records)))
        self.assertIn("Starts before the sampling window (3)", html)
        self.assertIn("Ends after the sampling window (3)", html)
        table = html.split("id='window-exception-table'", 1)[1].split("</table>", 1)[0]
        parsed_table = ElementTree.fromstring("<table" + table.replace(" hidden>", " hidden=''>", 1) + "</table>")
        rows = parsed_table.findall("tbody/tr")
        self.assertEqual(
            ["Realization", "Lifecycle", "Event", "Hydrograph start", "Peak date", "Hydrograph end"],
            [column.text for column in parsed_table.findall("thead/tr/th")],
        )
        self.assertEqual(
            ["1", "1", "3001", start.text, record.sampled.text, record.sampling_end.text],
            [cell.text for cell in rows[0]],
        )
        self.assertEqual(
            [("1", "1", "0"), ("2", "0", "1"), ("3", "1", "1"), ("5", "1", "0"), ("6", "0", "1")],
            [(row.get("data-lifecycle"), row.get("data-starts-before"), row.get("data-ends-after")) for row in rows],
        )
        self.assertNotIn("<th>Sampling end</th>", html.split("id='event-table'", 1)[1])

    def test_configured_seasons_omit_only_explicit_zero_probability(self) -> None:
        prepared = self._prepare_synthetic_study()
        inputs = prepared.payload
        assert isinstance(inputs, SamplingSeasonInputs)
        season = inputs.sampler.seasons[0]
        sampler = replace(inputs.sampler, seasons=(
            replace(season, name="Active season", probability=1.0),
            replace(season, name="Zero probability season", probability=0.0),
            replace(season, name="Unspecified probability season", probability=None),
        ))

        html = SAMPLING_SEASON_REPORT.render(replace(prepared, payload=replace(inputs, sampler=sampler)))

        self.assertIn("<td>Active season</td>", html)
        self.assertNotIn("<td>Zero probability season</td>", html)
        self.assertIn("<td>Unspecified probability season</td>", html)

    def test_selected_shape_reports_constant_or_variable_sampled_date_offsets(self) -> None:
        prepared = self._prepare_synthetic_study()
        inputs = prepared.payload
        assert isinstance(inputs, SamplingSeasonInputs)
        first, second, third = inputs.records[:3]

        def timed(record, shape, start):
            return replace(
                record,
                event=replace(record.event, shape_set=shape),
                sampled=_parse_hec_datetime("01Jan3001"),
                hydrograph_start=_parse_hec_datetime(start),
            )

        records = (
            timed(first, "Constant", "31Dec3000, 12:00"),
            timed(second, "Constant", "31Dec3000, 12:00"),
            timed(third, "Variable", "30Dec3000, 00:00"),
            timed(first, "Variable", "31Dec3000, 12:00"),
        )
        html = SAMPLING_SEASON_REPORT.render(replace(prepared, payload=replace(inputs, records=records)))

        self.assertIn("0.5 days (constant across this selection)", html)
        self.assertEqual(2, html.count("0.5 to 2 days (2 distinct offsets)"))

    def test_weekly_bins_keep_leap_day_and_close_at_water_year_end(self) -> None:
        dates = [
            _parse_hec_datetime(value)
            for value in ("28Feb2023", "29Feb2024", "01Mar2023", "03Mar2024", "30Sep2024", "01Oct2024")
        ]
        bars = _distribution_bars((("Sampled event date", dates, "sampled"),))

        self.assertIn("Feb 25–Mar 2: 3 events", bars)
        self.assertIn("Mar 3–Mar 9: 1 event", bars)
        self.assertIn("Sep 29–Sep 30: 1 event", bars)
        self.assertIn("Oct 1–Oct 7: 1 event", bars)

    def test_weekly_bins_split_at_inclusive_season_boundaries(self) -> None:
        dates = [
            _parse_hec_datetime(value)
            for value in ("14Nov2023", "15Nov2023", "14Jun2024", "15Jun2024, 23:59", "16Jun2024")
        ]
        windows = [("Season", _configured_date("15Nov"), _configured_date("14Jun"))]
        bars = _distribution_bars((("Date", dates, "sampled"),), windows)

        self.assertIn("Nov 12–Nov 14: 1 event (outside sampling season)", bars)
        self.assertIn("Nov 15–Nov 18: 1 event (inside sampling season)", bars)
        self.assertIn("Jun 9–Jun 14: 1 event (inside sampling season)", bars)
        self.assertIn("Jun 15–Jun 15: 1 event (outside sampling season)", bars)
        self.assertIn("Jun 16–Jun 22: 1 event", bars)

        band = ElementTree.fromstring(_configured_bands(windows, 368))
        season_start = float(band.attrib["x"])
        season_end = season_start + float(band.attrib["width"])
        rectangles = ElementTree.fromstring(f"<g>{bars}</g>").findall("rect")
        before, first, last, after, _ = rectangles
        self.assertLess(float(before.attrib["x"]) + float(before.attrib["width"]), season_start - 1.5)
        self.assertGreater(float(first.attrib["x"]), season_start + 1.5)
        self.assertLess(float(last.attrib["x"]) + float(last.attrib["width"]), season_end - 1.5)
        self.assertGreater(float(after.attrib["x"]), season_end + 0.5)

    def test_archive_namespaces_report_and_fingerprints_hsx(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            study = build_study(root / "study")
            prepared = SAMPLING_SEASON_REPORT.prepare(self._selection(study))

            first = archive_report(root / "reports", SAMPLING_SEASON_REPORT, prepared)
            hsx = next(source.path for source in prepared.sources if source.path.suffix == ".hsx")
            hsx.write_bytes(hsx.read_bytes().replace(b"01Jan3001", b"02Jan3001", 1))
            changed = SAMPLING_SEASON_REPORT.prepare(self._selection(study))
            second = archive_report(root / "reports", SAMPLING_SEASON_REPORT, changed)

        self.assertEqual("sampling-season", first.report.parent.parent.name)
        self.assertNotEqual(first.state_fingerprint, second.state_fingerprint)
        self.assertNotEqual(first.bundle_fingerprint, second.bundle_fingerprint)

    def test_preflight_requires_hsx_not_hsr(self) -> None:
        with TemporaryDirectory() as directory:
            study = build_study(Path(directory) / "study")
            for hsx in study.rglob("*.hsx"):
                hsx.unlink()

            with self.assertRaises(ReportPreflightError) as captured:
                SAMPLING_SEASON_REPORT.prepare(self._selection(study))

        self.assertEqual("no-hsx-results", captured.exception.code)

    def test_cli_preflight_creates_no_archive_without_hsx(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            study = build_study(root / "study")
            archive = root / "reports"
            for hsx in study.rglob("*.hsx"):
                hsx.unlink()
            output = StringIO()

            with redirect_stdout(output):
                return_code = main(
                    (
                        "report",
                        "sampling-season",
                        "--study",
                        str(study),
                        "--simulation",
                        "SyntheticRain",
                        "--output-root",
                        str(archive),
                    )
                )

            result = json.loads(output.getvalue())
            self.assertEqual(1, return_code)
            self.assertEqual("no-hsx-results", result["error"]["code"])
            self.assertFalse(result["report_generated"])
            self.assertFalse(archive.exists())

    def test_date_parser_supports_cross_year_leap_day_and_large_year(self) -> None:
        december = _parse_hec_datetime("31Dec12000, 23:00")
        january = _parse_hec_datetime("01Jan12001, 01:00")
        leap_day = _parse_hec_datetime("29Feb12000, 00:00")

        self.assertEqual(2.0 / 24.0, (january.absolute_minutes - december.absolute_minutes) / 1440)
        self.assertEqual("Feb 29", leap_day.date_label)

    def test_date_parser_rejects_invalid_syntax_calendar_and_clock_values(self) -> None:
        invalid_values = (
            "not-a-date",
            "01Xyz2000, 00:00",
            "29Feb2001, 00:00",
            "01Jan0000, 00:00",
            "01Jan2000, 24:00",
            "01Jan2000, 12:60",
        )

        for value in invalid_values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                _parse_hec_datetime(value)

    def test_record_building_diagnoses_invalid_dates_and_reversed_hydrographs(self) -> None:
        prepared = self._prepare_synthetic_study()
        self.assertIsInstance(prepared.payload, SamplingSeasonInputs)
        inputs = prepared.payload
        assert isinstance(inputs, SamplingSeasonInputs)
        lifecycle = inputs.inventory.lifecycles[0]
        event = lifecycle.events[0]
        invalid_date = replace(event, sampled_date="invalid")
        reversed_window = replace(
            event,
            hydrograph_start="08Jan3001, 00:00",
            hydrograph_end="01Jan3001, 00:00",
        )
        changed_lifecycle = replace(
            lifecycle,
            events=(invalid_date, reversed_window, event),
        )
        inventory = replace(
            inputs.inventory,
            lifecycles=(changed_lifecycle,),
        )

        records, findings = _build_records(inventory)

        self.assertEqual(1, len(records))
        self.assertEqual(2, len(findings))
        self.assertTrue(any("Unrecognized HEC date" in item for item in findings))
        self.assertTrue(any("end precedes start" in item for item in findings))

    def test_configured_dates_sources_and_windows_cover_edge_cases(self) -> None:
        with self.assertRaisesRegex(ValueError, "Invalid configured season date"):
            _configured_date("January 1")
        with self.assertRaisesRegex(ValueError, "Invalid configured season month"):
            _configured_date("01Xyz")

        windows = [("Winter", _configured_date("15Nov"), _configured_date("29Feb"))]
        self.assertFalse(_outside_configured_windows(_parse_hec_datetime("15Nov2023"), windows))
        self.assertFalse(_outside_configured_windows(_parse_hec_datetime("29Feb2024, 23:59"), windows))
        self.assertTrue(_outside_configured_windows(_parse_hec_datetime("01Mar2024"), windows))
        self.assertTrue(_outside_configured_windows(_parse_hec_datetime("14Nov2023"), windows))

        prepared = self._prepare_synthetic_study()
        assert isinstance(prepared.payload, SamplingSeasonInputs)
        inputs = prepared.payload
        with self.assertRaisesRegex(ValueError, "no source reference"):
            simulation_snapshot, sampler_snapshot = (source.snapshot for source in prepared.sources[:2])
            assert simulation_snapshot is not None and sampler_snapshot is not None
            _sources(
                replace(inputs, simulation=replace(inputs.simulation, source=None)),
                simulation_snapshot,
                sampler_snapshot,
            )

        event = inputs.inventory.lifecycles[0].events[0]
        cross_year = replace(
            event,
            hydrograph_start="31Dec3001, 00:00",
            hydrograph_end="01Jan3002, 00:00",
        )
        lifecycle = replace(inputs.inventory.lifecycles[0], events=(cross_year,))
        records, findings = _build_records(replace(inputs.inventory, lifecycles=(lifecycle,)))
        self.assertEqual((), findings)
        self.assertEqual(1.0, records[0].duration_days)

    def test_render_rejects_wrong_report_identity_and_payload(self) -> None:
        prepared = self._prepare_synthetic_study()

        with self.assertRaisesRegex(ValueError, "does not belong"):
            SAMPLING_SEASON_REPORT.render(replace(prepared, report_id="other"))
        with self.assertRaisesRegex(TypeError, "not Sampling Season data"):
            SAMPLING_SEASON_REPORT.render(replace(prepared, payload=None))


if __name__ == "__main__":
    unittest.main()
