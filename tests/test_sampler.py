from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from wat_fra_report.sampler import SamplerParseError, parse_sampler, parse_sampler_document

from synthetic_study import SAMPLER


class SamplerParserTests(unittest.TestCase):
    def test_preserves_seasons_locations_distributions_and_shapes(self) -> None:
        sampler = parse_sampler(SAMPLER)

        self.assertEqual(sampler.name, "SyntheticRain")
        self.assertEqual(sampler.version, "2.0")
        self.assertEqual(sampler.modality, "Annual")
        self.assertEqual(len(sampler.seasons), 1)

        first = sampler.seasons[0]
        self.assertEqual(first.name, "Annual")
        self.assertEqual((first.start, first.end, first.probability), ("01Jan", "31Dec", 1.0))
        location = first.locations[0]
        self.assertEqual((location.name, location.parameter), ("SYN-SYN N Inflow-Test", "Flow"))
        distribution = location.distributions[0]
        self.assertEqual(distribution.family, "LogPearsonTypeIII")
        self.assertEqual(distribution.duration.name, "Days7")
        self.assertEqual(distribution.parameters["LP3Mean"], 2.5)
        self.assertIsNone(distribution.parameters["GEVLoctn"])
        self.assertEqual(distribution.particular_probabilities, (0.001, 0.01))
        self.assertEqual(distribution.equivalent_years_record, 50.0)
        self.assertTrue(distribution.randomize_skew)
        self.assertEqual(first.shape_sets[0].name, "SyntheticShapes")
        self.assertEqual(first.shape_sets[0].dss_files, ("shared/synthetic-events.dss",))
        settings = sampler.stratification
        self.assertIsNotNone(settings)
        assert settings is not None
        self.assertTrue(settings.apply)
        self.assertEqual(settings.distribution, "EXPONENTIAL")
        self.assertEqual(settings.location, "SYN-SYN N Inflow-Test")
        self.assertEqual(settings.first_bound, 0.001)

    def test_preserves_exact_sampler_xml_bytes(self) -> None:
        document = parse_sampler_document(SAMPLER)

        self.assertEqual("SyntheticRain", document.value.name)
        self.assertEqual(SAMPLER.read_bytes(), document.serialize())

    def test_rejects_invalid_sampler_documents(self) -> None:
        cases = (
            ("missing", None, "Hydrologic Sampling file not found"),
            ("malformed", "<HydrologicSampling>", "Invalid XML"),
            ("root", "<Other />", "Expected HydrologicSampling"),
            (
                "events",
                "<HydrologicSampling><SeasonHydroEvents>"
                "<SeasonHydroEvent /></SeasonHydroEvents></HydrologicSampling>",
                "lacks HydroEvents",
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, content, message in cases:
                with self.subTest(name=name):
                    path = root / f"{name}.hs"
                    if content is not None:
                        path.write_text(content, encoding="utf-8")
                    with self.assertRaisesRegex((FileNotFoundError, SamplerParseError), message):
                        parse_sampler(path)

    def test_parses_frequency_curve_defaults_without_optional_sections(self) -> None:
        xml = """<HydrologicSampling>
<SeasonHydroEvents><SeasonHydroEvent><SeasonName> </SeasonName><HydroEvents>
<ArtFrequencyCurves><FrequencyCurve KeyLocation="Basin"><distributions>
<Days1 DurationValue="1" /></distributions></FrequencyCurve>
<FrequencyCurve Watershed="Basin 2" /></ArtFrequencyCurves>
</HydroEvents></SeasonHydroEvent></SeasonHydroEvents>
</HydrologicSampling>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "Default.hs"
            path.write_text(xml, encoding="utf-8")
            sampler = parse_sampler(path)

        season = sampler.seasons[0]
        self.assertEqual("Default", sampler.name)
        self.assertEqual("Season 1", season.name)
        self.assertEqual((None, None, None), (season.start, season.end, season.probability))
        self.assertEqual("Unknown", season.method)
        self.assertEqual("Basin", season.locations[0].name)
        self.assertEqual("Precipitation", season.locations[0].parameter)
        self.assertEqual((), season.locations[0].distributions)
        self.assertEqual("Basin 2", season.locations[1].name)
        self.assertEqual((), season.locations[1].distributions)
        self.assertIsNone(sampler.stratification)

    def test_rejects_missing_locations_and_required_distribution_numbers(self) -> None:
        cases = (
            (
                "point",
                "<ArtLocationsPFF><LocationPFF /></ArtLocationsPFF>",
                "lacks CompPtName",
            ),
            (
                "frequency",
                "<ArtFrequencyCurves><FrequencyCurve /></ArtFrequencyCurves>",
                "lacks a location",
            ),
            (
                "duration",
                '<ArtLocationsPFF><LocationPFF CompPtName="A"><distributions>'
                '<Days1><distributionParameters Mean="1" /></Days1>'
                "</distributions></LocationPFF></ArtLocationsPFF>",
                "Missing required numeric Days1.DurationValue",
            ),
            (
                "numeric",
                '<ArtLocationsPFF><LocationPFF CompPtName="A"><distributions>'
                '<Days1 DurationValue="1"><distributionParameters Mean="bad" /></Days1>'
                "</distributions></LocationPFF></ArtLocationsPFF>",
                "Invalid numeric value",
            ),
        )
        template = (
            "<HydrologicSampling><SeasonHydroEvents><SeasonHydroEvent>"
            "<HydroEvents>{body}</HydroEvents></SeasonHydroEvent>"
            "</SeasonHydroEvents></HydrologicSampling>"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.hs"
            for name, body, message in cases:
                with self.subTest(name=name):
                    path.write_text(template.format(body=body), encoding="utf-8")
                    with self.assertRaisesRegex(SamplerParseError, message):
                        parse_sampler(path)


if __name__ == "__main__":
    unittest.main()
