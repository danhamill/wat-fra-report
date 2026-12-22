from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from wat_fra_report.models import (
    ConfiguredDistribution,
    HydrologicEvent,
    HydrologicSamplerConfig,
    LifecycleResult,
    ModelAlternative,
    RealizedDistribution,
    ResultInventory,
    RunQualitySummary,
    SamplingDuration,
    SamplingLocation,
    SamplingSeason,
    SimulationConfig,
    SourceReference,
    StratificationSettings,
)
from wat_fra_report.reports import ReportSelection
from wat_fra_report.reports.hydrologic_sampler_statistics import (
    HYDROLOGIC_SAMPLER_STATISTICS_REPORT,
    _ParameterSeries,
    _convergence_svg,
    _error_svg,
    _flow_tick_label,
    _frequency_probabilities,
    _histogram,
    _nice_ticks,
    _percentile,
    _probability_label,
    _probability_with_return_period,
    _summary,
    render_hydrologic_sampler_statistics_report,
    _lp3_curve,
)

from synthetic_study import build_study


SOURCE = SourceReference(Path("source"))


class HtmlReportTests(unittest.TestCase):
    def _inputs(self) -> tuple[SimulationConfig, HydrologicSamplerConfig, ResultInventory, RunQualitySummary]:
        alternative = ModelAlternative("Hydrologic Sampling", "RainFRA", "hs/RainFRA.hs", SOURCE)
        simulation = SimulationConfig(
            name="RainFRA",
            f_part="Existing C:RainFRA",
            configured_realizations=1,
            configured_lifecycles=1,
            years_in_realization=100,
            has_computed=True,
            compute_error=False,
            model_alternatives=(alternative,),
            hydrologic_sampler=alternative,
            source=SOURCE,
        )
        configured = ConfiguredDistribution(
            family="LogPearsonTypeIII",
            duration=SamplingDuration("Days7", "Days", 7),
            parameters={
                "LP3Mean": 2.8,
                "LP3Stdv": 0.5,
                "LP3Skew": 0.1,
                "Unused": None,
            },
            particular_probabilities=(0.001, 0.002, 0.005, 0.01),
            equivalent_years_record=66.0,
            randomize_skew=True,
            source=SOURCE,
        )
        sampler = HydrologicSamplerConfig(
            name="RainFRA",
            version="2.0",
            sampling_type="Flow Frequency",
            modality=None,
            sampled_season=None,
            seasons=(
                SamplingSeason(
                    index=0,
                    name="Annual",
                    start=None,
                    end=None,
                    shape=None,
                    probability=1.0,
                    method="Monte Carlo",
                    locations=(
                        SamplingLocation(
                            name="A&B <Inflow>",
                            parameter="Flow",
                            kind="LocationPFF",
                            distributions=(configured,),
                            source=SOURCE,
                        ),
                    ),
                    shape_sets=(),
                ),
            ),
            source=SOURCE,
            stratification=StratificationSettings(
                distribution="EXPONENTIAL",
                location="A&B <Inflow>",
                first_bound=0.001,
                apply=True,
                source=SOURCE,
            ),
        )
        realized = RealizedDistribution(
            location="A&B <Inflow>",
            family="LogPearson3",
            duration="Days7",
            parameters={"MeanLog": 2.79, "StDvLog": 0.57, "Skew": -0.07},
            source=SOURCE,
        )
        unconfigured_realized = RealizedDistribution(
            location="BASIN AVERAGE:Watershed 1",
            family="Pearson3",
            duration="Days1",
            parameters={},
            source=SOURCE,
        )
        events = tuple(
            HydrologicEvent(
                water_year=index,
                start=f"01Jan{index:04d}, 00:00",
                end=f"02Jan{index:04d}, 00:00",
                exceedance_probability=probability,
                shape_set="shape",
                event_type="HdWtr",
                location="A&B <Inflow>",
                magnitude=100.0 * index,
                duration="Days7",
                stratification_weight=1.0,
                source=SOURCE,
            )
            for index, probability in enumerate((0.0005, 0.0015, 0.004, 0.009, 0.2), start=1)
        )
        lifecycle = LifecycleResult(
            realization=1,
            lifecycle=1,
            sampler_name="RainFRA",
            sampler_type="Flow Frequency",
            sampling_method="Monte Carlo",
            distributions=(realized, unconfigured_realized),
            events=events,
            findings=(),
            source=SOURCE,
        )
        inventory = ResultInventory(
            run_root=Path("runs/RainFRA"),
            realization_count=1,
            lifecycle_count=1,
            hsr_count=1,
            complete_lifecycle_count=1,
            event_count=len(events),
            lifecycles=(lifecycle,),
        )
        quality = RunQualitySummary(0, 0, 0, ())
        return simulation, sampler, inventory, quality

    def test_report_contains_configured_lower_tail_bins_and_filters(self) -> None:
        html = render_hydrologic_sampler_statistics_report(*self._inputs())

        self.assertIn("RainFRA Hydrologic Sampler Statistics Report", html)
        self.assertIn('class="hero-meta"', html)
        self.assertIn('class="hero-meta-label">Run root</span><code>', html)
        self.assertIn('class="hero-meta-label">Stratification</span><code>', html)
        self.assertIn("Enabled · Distribution: EXPONENTIAL", html)
        self.assertIn("Location: A&amp;B &lt;Inflow&gt;", html)
        self.assertIn(
            "Smallest exceedance probability of interest: 0.001 (1/1,000-year)",
            html,
        )
        self.assertIn("P &lt;= 0.001 (1/1000 or rarer)", html)
        self.assertIn("0.001 &lt; P &lt;= 0.002", html)
        self.assertNotIn('id="realization-view"', html)
        self.assertIn('id="realization-number"', html)
        self.assertIn("<option value='all'>All realizations</option>", html)
        self.assertIn("<option value='1' selected>1</option>", html)
        self.assertIn("realization.value==='all'", html)
        self.assertIn('id="event-filter"', html)
        self.assertNotIn('id="input-table"', html)
        self.assertNotIn("Configured distribution parameters", html)
        self.assertIn("A&amp;B &lt;Inflow&gt;", html)
        self.assertIn('id="parameter-convergence"', html)
        self.assertIn('id="convergence-series"', html)
        self.assertIn("A&amp;B &lt;Inflow&gt; · Days7 · Mean", html)
        self.assertIn("Configured reference: <strong>2.8</strong>", html)
        self.assertIn("class='convergence-chart'", html)
        self.assertIn("class='error-chart'", html)
        self.assertIn("class='grid-line'", html)
        self.assertIn("class='tick-label'", html)
        self.assertIn(">Realization</text>", html)
        self.assertIn(">Mean</text>", html)
        self.assertIn(">Mean difference</text>", html)
        self.assertIn(">Configured: 2.8</text>", html)
        self.assertIn("3</strong> configured parameter series", html)
        self.assertIn("0</strong> null configured parameters omitted", html)
        self.assertIn('id="frequency-curves"', html)
        self.assertNotIn("id='frequency-series'", html)
        self.assertIn("id='frequency-realization'", html)
        self.assertIn("<option value='all' selected>All realizations</option>", html)
        self.assertIn("data-realization='1'", html)
        self.assertIn("select.value==='all'", html)
        self.assertIn("class='frequency-chart'", html)
        self.assertIn("Configured analytical curve", html)
        self.assertIn("Realization analytical curves", html)
        self.assertIn(">Annual exceedance probability (%)</text>", html)
        self.assertIn(">Flow</text>", html)
        self.assertIn("normal probability scale", html)
        self.assertIn("-0.01", html)
        self.assertNotIn("(+1 more)", html)
        self.assertNotIn("BASIN AVERAGE:Watershed 1", html)
        lifecycle_section = html.split('id="lifecycle-summary">', 1)[1].split(
            '<section class="panel"><h2>Realization results', 1
        )[0]
        self.assertIn('id="lifecycle-view"', lifecycle_section)
        self.assertIn('id="lifecycle-realization" disabled', lifecycle_section)
        self.assertIn('id="lifecycle-number" disabled', lifecycle_section)
        self.assertIn("<tr class='lifecycle-row' hidden", lifecycle_section)
        self.assertIn("Pooled summary only", lifecycle_section)
        self.assertNotIn('id="lifecycle-filter"', lifecycle_section)
        self.assertNotIn("<th>Median</th>", lifecycle_section)
        self.assertNotIn("<th>P05</th>", lifecycle_section)
        self.assertIn("0.0005 (1/2,000-year)", lifecycle_section)
        self.assertIn("0.2 (1/5-year)", lifecycle_section)
        realization_section = html.split('<section class="panel"><h2>Realization results', 1)[1].split(
            '<section class="panel" id="parameter-convergence"', 1
        )[0]
        self.assertIn("Distribution: <strong>LogPearson3</strong>", realization_section)
        self.assertIn("Duration: <strong>Days7</strong>", realization_section)
        self.assertNotIn("<th>Distribution</th>", realization_section)
        self.assertNotIn("<th>Duration</th>", realization_section)
        self.assertNotIn("event AEP", realization_section)
        self.assertNotIn("Pooled events", realization_section)
        self.assertIn("<tr class='realization-row' hidden", realization_section)
        self.assertIn("<option value='1' selected>1</option>", realization_section)

    def test_convergence_deduplicates_parameters_repeated_across_lifecycles(self) -> None:
        simulation, sampler, inventory, quality = self._inputs()
        repeated = replace(inventory.lifecycles[0], lifecycle=2)
        inventory = replace(
            inventory,
            lifecycle_count=2,
            hsr_count=2,
            complete_lifecycle_count=2,
            lifecycles=(inventory.lifecycles[0], repeated),
        )

        html = render_hydrologic_sampler_statistics_report(simulation, sampler, inventory, quality)

        self.assertEqual(1, html.count("<title>Realization 1: 2.79</title>"))
        self.assertIn("0</strong> conflicting realization values omitted", html)

    def test_statistical_and_chart_helpers_handle_empty_and_boundary_inputs(self) -> None:
        with self.assertRaisesRegex(ValueError, "empty sequence"):
            _percentile((), 0.5)

        empty_series = _ParameterSeries(
            identifier="empty",
            season="Annual",
            location="Location",
            family="LogPearsonTypeIII",
            duration="Days7",
            parameter="Mean",
            configured_parameter="LP3Mean",
            reference=2.0,
            probabilities=(),
            values=(),
        )
        self.assertEqual({"count": 0}, _summary(()))
        self.assertEqual([], _histogram(()))
        self.assertEqual((2.0,), _nice_ticks(2.0, 2.0))
        self.assertIn("No matched realization values", _convergence_svg(empty_series))
        self.assertIn("No cumulative error available", _error_svg(empty_series))
        self.assertIn("no finite return period", _probability_with_return_period(0.0))
        self.assertEqual("0.5", _probability_label(0.005))
        self.assertEqual("0.1", _flow_tick_label(-1.0))
        self.assertGreater(len(_frequency_probabilities((0.5,))), 2)

    def test_lp3_curve_uses_exceedance_probability(self) -> None:
        curve = _lp3_curve((0.5, 0.15865525393145707), 2.0, 0.5, 0.0)

        self.assertAlmostEqual(curve[0][0], 0.0)
        self.assertAlmostEqual(curve[0][1], 100.0)
        self.assertAlmostEqual(curve[1][0], 1.0)
        self.assertAlmostEqual(curve[1][1], 10.0**2.5)

    def test_preflight_surfaces_hsr_scaling_failure_without_blocking_report(self) -> None:
        with TemporaryDirectory() as directory:
            study = build_study(Path(directory) / "study")
            hsr = next(path for path in study.rglob("*.hsr") if "lifecycle 1" in path.parts)
            hsr.write_bytes(hsr.read_bytes().replace(b"1250.0", b"1250.0* 950.0", 1))
            prepared = HYDROLOGIC_SAMPLER_STATISTICS_REPORT.prepare(
                ReportSelection(study, study / "wat" / "sims" / "SyntheticRain.simulation")
            )
            html = HYDROLOGIC_SAMPLER_STATISTICS_REPORT.render(prepared)

        self.assertTrue(prepared.is_valid)
        findings = [item for item in prepared.quality["findings"] if item["code"] == "hsr-scaling-failed"]
        self.assertEqual(1, len(findings))
        self.assertEqual("warning", findings[0]["severity"])
        self.assertEqual(1, findings[0]["realization"])
        self.assertEqual(1, findings[0]["lifecycle"])
        self.assertIn("Attempted magnitude: 1250.0; actual magnitude: 950.0.", html)
        self.assertIn("<td>SYN-SYN N Inflow-Test</td><td>950</td><td>Scaling failed: 1250 (Days7)</td>", html)

    def test_report_definition_rejects_wrong_identity_and_payload(self) -> None:
        with TemporaryDirectory() as directory:
            study = build_study(Path(directory) / "study")
            prepared = HYDROLOGIC_SAMPLER_STATISTICS_REPORT.prepare(
                ReportSelection(study, study / "wat" / "sims" / "SyntheticRain.simulation")
            )

        with self.assertRaisesRegex(ValueError, "does not belong"):
            HYDROLOGIC_SAMPLER_STATISTICS_REPORT.render(
                replace(prepared, report_id="other")
            )
        with self.assertRaisesRegex(TypeError, "not Hydrologic Sampler Statistics data"):
            HYDROLOGIC_SAMPLER_STATISTICS_REPORT.render(
                replace(prepared, payload=None)
            )

if __name__ == "__main__": 
    unittest.main()
