from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from wat_fra_report.simulation import (
    SimulationParseError,
    parse_simulation,
    parse_simulation_document,
    resolve_study_path,
)

from synthetic_study import SIMULATION


FIXTURES = Path(__file__).parent / "fixtures"
MALFORMED_SIMULATION = FIXTURES / "malformed" / "bad.simulation"
BOM_SIMULATION = FIXTURES / "encodings" / "utf8-bom-crlf.simulation"


class SimulationParserTests(unittest.TestCase):

    def test_parses_simulation_and_sampler_authority(self) -> None:
        result = parse_simulation(SIMULATION)

        self.assertEqual(result.name, "SyntheticRain")
        self.assertEqual(result.f_part, "Existing_Conditions:SyntheticRain")
        self.assertEqual(result.configured_realizations, 2)
        self.assertEqual(result.configured_lifecycles, 4)
        self.assertEqual(result.years_in_realization, 100)
        self.assertTrue(result.has_computed)
        self.assertFalse(result.compute_error)
        self.assertEqual(result.hydrologic_sampler.program, "Hydrologic Sampling")
        self.assertEqual(result.hydrologic_sampler.file, "hs/SyntheticRain.hs")
        self.assertEqual(len(result.model_alternatives), 1)
        self.assertEqual(result.model_alternatives[0].program, "Scripting")

        self.assertEqual(len(result.frequency_outputs), 1)
        frequency = result.frequency_outputs[0]
        self.assertEqual(frequency.owner_program, "Hydrologic Sampling")
        self.assertEqual(frequency.owner_name, "SyntheticRain")
        self.assertEqual(frequency.element_tag, "DSSOutput0")
        self.assertEqual(
            frequency.dss_file,
            "runs/Existing_Conditions/SyntheticRain/SyntheticRain.dss",
        )
        self.assertEqual(
            frequency.dss_path,
            "/SyntheticRain/Hydrologic Sampling-SyntheticRain/Probability-Flow/"
            "Frequency/SYN-SYN N Inflow-Test - AVG 7 DAY MAX/"
            "C:000001|Existing_Conditions:SyntheticRain/",
        )
        self.assertEqual(frequency.x_parameter, "Probability")
        self.assertEqual(frequency.x_units, "Exceedance")
        self.assertEqual(frequency.y_parameter, "Flow")
        self.assertEqual(frequency.y_units, "cfs")
        self.assertEqual(frequency.y_type, "Log")
        self.assertEqual(frequency.label, "Realization 2")
        self.assertIsNone(frequency.statistic)
        self.assertIsNone(frequency.data_location_name)
        self.assertIsNone(frequency.source_file)

        self.assertEqual(len(result.output_variables), 3)
        scripting, sampling, bin_weight = result.output_variables
        self.assertEqual(scripting.owner_program, "Scripting")
        self.assertEqual(scripting.name, "Synthetic-Peak")
        self.assertEqual(scripting.statistic, "MAX")
        self.assertEqual(scripting.data_location_name, "Synthetic-Peak")
        self.assertEqual(sampling.owner_program, "Hydrologic Sampling")
        self.assertEqual(sampling.name, frequency.name)
        self.assertEqual(
            sampling.source_file,
            "runs/Existing_Conditions/SyntheticRain/realization 1/lifecycle 1/"
            "SyntheticRain.dss",
        )
        self.assertEqual(bin_weight.name, "Bin Weight")
        self.assertIn("/Output Variable/", bin_weight.dss_path or "")

    def test_deduplicates_metadata_run_roots(self) -> None:
        result = parse_simulation(SIMULATION)

        self.assertEqual(len(result.run_path_candidates), 1)
        self.assertEqual(
            result.run_path_candidates[0].path,
            "runs/Existing_Conditions/SyntheticRain",
        )

    def test_preserves_bom_crlf_and_exact_xml_formatting(self) -> None:
        document = parse_simulation_document(BOM_SIMULATION)

        self.assertEqual("SyntheticRain", document.value.name)
        self.assertEqual("utf-8-sig", document.source.encoding)
        self.assertEqual(BOM_SIMULATION.read_bytes(), document.serialize())

    def test_rejects_missing_hydrologic_event_alternative(self) -> None:
        with self.assertRaisesRegex(SimulationParseError, "HydrologicEventAlt"):
            parse_simulation(MALFORMED_SIMULATION)

    def test_rejects_unreadable_or_non_simulation_xml(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = root / "missing.simulation"
            malformed = root / "malformed.simulation"
            malformed.write_text("<WatSimulation>", encoding="utf-8")
            wrong_root = root / "wrong.simulation"
            wrong_root.write_text("<NotSimulation />", encoding="utf-8")

            with self.assertRaisesRegex(FileNotFoundError, "Simulation file not found"):
                parse_simulation(missing)
            with self.assertRaisesRegex(SimulationParseError, "Invalid XML"):
                parse_simulation(malformed)
            with self.assertRaisesRegex(SimulationParseError, "Expected WatSimulation"):
                parse_simulation(wrong_root)

    def test_retains_incomplete_dss_output_metadata_for_report_preflight(self) -> None:
        xml = (
            '<WatSimulation SimulationName="S" FPart="Alternative:Period" '
            'NumRealizations="1" NumLifeCycles="1" YearsInRealization="1" '
            'HasComputed="true" ComputeError="false"><ModelAlternatives />'
            '<HydrologicEventAlt><ModelAlternative Program="Hydrologic Sampling" '
            'Name="H" File="hs/H.hs"><FrequencyOutputVariables>'
            '<DSSOutput0 Name="Incomplete frequency" />'
            '</FrequencyOutputVariables><OutputVariables>'
            '<DSSOutput0 Name="Incomplete output" />'
            '</OutputVariables></ModelAlternative></HydrologicEventAlt>'
            '</WatSimulation>'
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.simulation"
            path.write_text(xml, encoding="utf-8")
            result = parse_simulation(path)

        self.assertEqual(len(result.frequency_outputs), 1)
        self.assertEqual(result.frequency_outputs[0].name, "Incomplete frequency")
        self.assertIsNone(result.frequency_outputs[0].dss_file)
        self.assertIsNone(result.frequency_outputs[0].dss_path)
        self.assertEqual(len(result.output_variables), 1)
        self.assertEqual(result.output_variables[0].name, "Incomplete output")
        self.assertIsNone(result.output_variables[0].dss_file)
        self.assertIsNone(result.output_variables[0].dss_path)

    def test_rejects_invalid_required_metadata(self) -> None:
        base = (
            '<WatSimulation SimulationName="S" FPart="F" NumRealizations="1" '
            'NumLifeCycles="2" YearsInRealization="3" HasComputed="true" '
            'ComputeError="false"><ModelAlternatives />'
            '<HydrologicEventAlt><ModelAlternative Program="Hydrologic Sampling" '
            'Name="H" File="hs/H.hs" /></HydrologicEventAlt></WatSimulation>'
        )
        cases = (
            ('SimulationName="S"', 'SimulationName=" "', "Missing required"),
            ('NumRealizations="1"', 'NumRealizations="many"', "Invalid integer"),
            ('HasComputed="true"', 'HasComputed="yes"', "Invalid boolean"),
            ('Program="Hydrologic Sampling"', 'Program="Other"', "does not reference"),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.simulation"
            for old, new, message in cases:
                with self.subTest(message=message):
                    path.write_text(base.replace(old, new), encoding="utf-8")
                    with self.assertRaisesRegex(SimulationParseError, message):
                        parse_simulation(path)

    def test_collects_distinct_run_path_sources(self) -> None:
        xml = (
            '<WatSimulation SimulationName="S" FPart="F" NumRealizations="1" '
            'NumLifeCycles="1" YearsInRealization="1" HasComputed="false" '
            'ComputeError="false"><ModelAlternatives />'
            '<HydrologicEventAlt><ModelAlternative Program="Hydrologic Sampling" '
            'Name="H" File="hs/H.hs" /></HydrologicEventAlt>'
            '<SimulationEvent LifecyclePath="runs/only" '
            'Path="runs/Fpart/Run/event.dss" />'
            '<SimulationEvent LifecyclePath="not/a/run" />'
            '<Files pdcFileName="runs/Fpart/Pdc/data.pdc" />'
            '<SrcFile>runs/Fpart/Source/input.dss</SrcFile></WatSimulation>'
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.simulation"
            path.write_text(xml, encoding="utf-8")
            result = parse_simulation(path)

        self.assertEqual(
            {"runs/Fpart/Run", "runs/Fpart/Pdc", "runs/Fpart/Source"},
            {candidate.path for candidate in result.run_path_candidates},
        )
        self.assertEqual(
            Path("C:/study/models/model.file"),
            resolve_study_path(Path("C:/study"), "models\\model.file"),
        )


if __name__ == "__main__":
    unittest.main()
