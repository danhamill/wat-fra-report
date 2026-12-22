from __future__ import annotations

from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import shutil
from statistics import NormalDist
from time import perf_counter
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pandas as pd
import pytest
from playwright.sync_api import sync_playwright

from wat_fra_report.archive import archive_report
from wat_fra_report.source import ParsedDocument, read_source_document
from wat_fra_report.cli import main
from wat_fra_report.models import (
    DssOutputDeclaration,
    ModelAlternative,
    SimulationConfig,
    SourceReference,
)
from wat_fra_report.reports import PreparedReport, ReportPreflightError, ReportSelection
from wat_fra_report.reports.output_variable import (
    OUTPUT_VARIABLE_REPORT,
    OutputVariableInputs,
    _curve_category,
    _interpolate_at_aep,
    render_output_variable_report,
)
from wat_fra_report.results.dss_paired import read_paired_data_records
from wat_fra_report.results.dss_paths import (
    derive_frequency_thin_pathname,
    generate_output_variable_pathnames,
    generate_realization_pathnames,
)
from wat_fra_report.results.dss_tables import DssTableFinding, build_dss_result_tables


DSS_FIXTURE = (
    Path(__file__).parent
    / "fixtures"
    / "dss"
    / "rainfra-realization-split-wat-output.dss"
)
FIXTURE_METADATA_PATH = "tests/fixtures/dss/rainfra-realization-split-wat-output.dss"
SOURCE = SourceReference(Path("RainFRA.simulation"))


_OUTPUTS = (
    (
        "Hydrologic Sampling",
        "RainFRA",
        "SCC-SCC N Inflow-Tule - AVG 1 DAY MAX",
        "Flow",
        "cfs",
        "Log",
    ),
    (
        "Hydrologic Sampling",
        "RainFRA",
        "SCC-SCC N Inflow-Tule - AVG 7 DAY MAX",
        "Flow",
        "cfs",
        "Log",
    ),
    (
        "ResSim",
        "HourlySCC",
        "Success Dam-Pool Elev 1HOUR",
        "Elev",
        "ft",
        "Elev",
    ),
    (
        "ResSim",
        "HourlySCC",
        "Success Dam-Pool OUT 1HOUR",
        "Flow",
        "cfs",
        "Log",
    ),
)


def _declaration(
    owner_program: str,
    owner_name: str,
    output_name: str,
    parameter: str,
    units: str,
    y_type: str,
    *,
    dss_file: str = FIXTURE_METADATA_PATH,
) -> DssOutputDeclaration:
    return DssOutputDeclaration(
        owner_program=owner_program,
        owner_name=owner_name,
        element_tag="DSSOutput",
        source=SOURCE,
        name=output_name,
        units=units,
        dss_file=dss_file,
        dss_path=(
            f"/RainFRA/{owner_program}-{owner_name}/Probability-{parameter}/"
            f"Frequency/{output_name}/C:000001|Existing C:RainFRA/"
        ),
        x_parameter="Probability",
        x_units="Exceedance",
        y_parameter=parameter,
        y_units=units,
        y_type=y_type,
    )


def _output_declaration(*, dss_file: str = FIXTURE_METADATA_PATH) -> DssOutputDeclaration:
    output_name = "Success Dam-Pool OUT 1HOUR"
    return DssOutputDeclaration(
        owner_program="ResSim",
        owner_name="HourlySCC",
        element_tag="DSSOutput",
        source=SOURCE,
        name=output_name,
        units="cfs",
        dss_file=dss_file,
        dss_path=(
            "/RainFRA/ResSim-HourlySCC/Event-Flow/Output Variable/"
            f"{output_name}/C:000001|Existing C:RainFRA/"
        ),
        x_parameter="Event",
        y_parameter="Flow",
        y_units="cfs",
        y_type="Flow",
    )


def _simulation(*, dss_file: str = FIXTURE_METADATA_PATH) -> SimulationConfig:
    sampler = ModelAlternative(
        "Hydrologic Sampling",
        "RainFRA",
        "hs/RainFRA.hs",
        SOURCE,
    )
    return SimulationConfig(
        name="RainFRA",
        f_part="Existing C:RainFRA",
        configured_realizations=2,
        configured_lifecycles=4,
        years_in_realization=100,
        has_computed=True,
        compute_error=False,
        model_alternatives=(),
        hydrologic_sampler=sampler,
        source=SOURCE,
        frequency_outputs=tuple(
            _declaration(*values, dss_file=dss_file) for values in _OUTPUTS
        ),
        output_variables=(_output_declaration(dss_file=dss_file),),
    )


def _simulation_xml(dss_file: str) -> str:
    root = ET.Element(
        "WatSimulation",
        {
            "SimulationName": "RainFRA",
            "FPart": "Existing C:RainFRA",
            "NumRealizations": "2",
            "NumLifeCycles": "4",
            "YearsInRealization": "100",
            "HasComputed": "true",
            "ComputeError": "false",
        },
    )
    alternatives = ET.SubElement(root, "ModelAlternatives")
    ressim = ET.SubElement(
        alternatives,
        "ModelAlternative",
        {"Program": "ResSim", "Name": "HourlySCC", "File": "rss/HourlySCC.rss"},
    )
    frequency = ET.SubElement(ressim, "FrequencyOutputVariables")
    output_variables = ET.SubElement(ressim, "OutputVariables")
    event_alt = ET.SubElement(root, "HydrologicEventAlt")
    sampler = ET.SubElement(
        event_alt,
        "ModelAlternative",
        {
            "Program": "Hydrologic Sampling",
            "Name": "RainFRA",
            "File": "hs/RainFRA.hs",
        },
    )
    sampler_frequency = ET.SubElement(sampler, "FrequencyOutputVariables")
    for index, values in enumerate(_OUTPUTS):
        declaration = _declaration(*values, dss_file=dss_file)
        container = sampler_frequency if values[0] == "Hydrologic Sampling" else frequency
        ET.SubElement(
            container,
            f"DSSOutput{index}",
            {
                "Name": declaration.name or "",
                "Units": declaration.units or "",
                "pdcFileName": declaration.dss_file or "",
                "pdcDSSPath": declaration.dss_path or "",
                "pdcXParam": declaration.x_parameter or "",
                "pdcXUnits": declaration.x_units or "",
                "pdcYParam": declaration.y_parameter or "",
                "pdcYUnits": declaration.y_units or "",
                "pdcYType": declaration.y_type or "",
            },
        )
    output = _output_declaration(dss_file=dss_file)
    ET.SubElement(
        output_variables,
        "DSSOutput0",
        {
            "Name": output.name or "",
            "Units": output.units or "",
            "pdcFileName": output.dss_file or "",
            "pdcDSSPath": output.dss_path or "",
            "pdcXParam": output.x_parameter or "",
            "pdcYParam": output.y_parameter or "",
            "pdcYUnits": output.y_units or "",
            "pdcYType": output.y_type or "",
        },
    )
    return ET.tostring(root, encoding="unicode")


def _complete_output_only_simulation_xml(dss_file: str) -> str:
    root = ET.fromstring(_simulation_xml(dss_file))
    root.set("NumRealizations", "1")
    root.set("NumLifeCycles", "2")
    root.set("YearsInRealization", "100")
    for container in root.iter("FrequencyOutputVariables"):
        container.clear()
    output = next(root.iter("OutputVariables")).find("DSSOutput0")
    assert output is not None
    output.set(
        "pdcDSSPath",
        (output.get("pdcDSSPath") or "").replace("C:000001", "C:000000"),
    )
    return ET.tostring(root, encoding="unicode")


def _tables(
    simulation: SimulationConfig | None = None,
    *,
    include_second_output_record: bool = True,
    include_confidence_bounds: bool = False,
):
    selected = simulation or _simulation()
    paths: list[str] = []
    excluded_output_path: str | None = None
    for declaration in selected.frequency_outputs:
        assert declaration.dss_path is not None
        paths.extend(
            item.dss_path
            for item in generate_realization_pathnames(
                declaration.dss_path,
                selected.configured_realizations,
                selected.f_part,
            )
        )
        paths.append(str(derive_frequency_thin_pathname(declaration.dss_path, selected.f_part)))
    for declaration in selected.output_variables:
        assert declaration.dss_path is not None
        output_paths = generate_output_variable_pathnames(
            declaration.dss_path,
            selected.configured_realizations,
            selected.f_part,
        )
        paths.extend(item.dss_path for item in output_paths)
        if not include_second_output_record:
            excluded_output_path = output_paths[1].dss_path
    read_result = read_paired_data_records(DSS_FIXTURE, paths)
    if include_confidence_bounds:
        thin = next(record for record in read_result.records if "/Frequency Thin/" in record.pathname)
        bounds = tuple(
            replace(
                thin,
                pathname=thin.pathname.replace("/Frequency Thin/", f"/Frequency {suffix}/"),
                values=tuple(tuple(value * factor if value is not None else None for value in row) for row in thin.values),
            )
            for suffix, factor in (("05", 0.8), ("95", 1.2))
        )
        read_result = replace(read_result, records=(*read_result.records, *bounds))
    if excluded_output_path is not None:
        read_result = replace(
            read_result,
            records=tuple(
                record
                for record in read_result.records
                if record.pathname.casefold() != excluded_output_path.casefold()
            ),
        )
    return build_dss_result_tables(selected, read_result)


def _embedded_payload(html: str, variable: str, next_variable: str) -> dict[str, object]:
    text = html.split(f"const {variable}=", 1)[1].split(
        f";\nconst {next_variable}",
        1,
    )[0]
    value = json.loads(text)
    assert isinstance(value, dict)
    return value


def test_scripting_flow_out_name_is_classified_as_outflow() -> None:
    assert _curve_category("Scripting", "Pool-Flow-Out", "Flow", "Log") == "outflow"


def test_interpolates_frequency_results_in_standard_normal_space() -> None:
    points = [[0.02, 100.0], [0.005, 220.0]]
    normal = NormalDist()
    lower_z = normal.inv_cdf(1.0 - 0.02)
    upper_z = normal.inv_cdf(1.0 - 0.005)
    target_z = normal.inv_cdf(1.0 - 0.01)
    expected = 100.0 + (target_z - lower_z) / (upper_z - lower_z) * 120.0

    assert _interpolate_at_aep(points, 0.01) == pytest.approx(expected)
    assert _interpolate_at_aep(points, 0.02) == pytest.approx(100.0)
    assert _interpolate_at_aep(points, 0.001) is None
    with pytest.raises(ValueError, match="strictly between"):
        _interpolate_at_aep(points, 0.0)


def test_frequency_section_selects_outputs_and_retains_native_curves() -> None:
    simulation = _simulation()

    html = render_output_variable_report(simulation, _tables(simulation))
    payload = _embedded_payload(html, "frequencyData", "convergenceData")
    outputs = payload["outputs"]
    assert isinstance(outputs, list)

    assert len(outputs) == 4
    assert {item["category"] for item in outputs} == {
        "elevation",
        "outflow",
        "inflow",
    }
    assert all(item["bestEstimate"] for item in outputs)
    assert {
        item["name"]: item["yAxisLabel"] for item in outputs
    }["Success Dam-Pool OUT 1HOUR"] == "Flow (cfs)"
    assert {
        item["name"]: item["yAxisLabel"] for item in outputs
    }["Success Dam-Pool Elev 1HOUR"] == "Elevation (ft)"
    assert all(
        {curve["realization"] for curve in item["realizations"]} == {1, 2}
        for item in outputs
    )
    assert all(
        0.0 < point[0] < 1.0
        for item in outputs
        for curve in [*item["bestEstimate"], *item["realizations"]]
        for point in curve["points"]
    )

    assert "<title>FRA Simulation: RainFRA - Output Variable Report</title>" in html
    assert "<h1>FRA Simulation: RainFRA - Output Variable Report</h1>" in html
    assert 'id="frequency-category"' not in html
    assert 'id="frequency-output"' in html
    assert "Output variable:" in html
    assert 'id="frequency-realization"' in html
    assert "Best estimate only" not in html
    assert "All realizations" in html
    assert "Best estimate (Frequency Thin)" in html
    assert "native probability grid" in html
    assert "normal probability scale" in html
    assert "inverseNormal(1-point[0])" in html
    assert "choice==='all'" in html
    assert "choice.startsWith('realization:')" in html
    assert "Frequency Thin best estimate missing" in html
    assert "<script src=" not in html
    assert "<link rel=" not in html


def test_outflow_convergence_uses_three_interpolated_quantiles() -> None:
    simulation = _simulation()

    html = render_output_variable_report(simulation, _tables(simulation))
    payload = _embedded_payload(html, "convergenceData", "missingData")
    outputs = payload["outputs"]
    assert isinstance(outputs, list)

    assert len(outputs) == 1
    assert outputs[0]["name"] == "Success Dam-Pool OUT 1HOUR"
    assert outputs[0]["units"] == "cfs"
    assert outputs[0]["yAxisLabel"] == "Flow (cfs)"
    quantiles = outputs[0]["quantiles"]
    assert [item["returnPeriod"] for item in quantiles] == [50, 100, 200]
    assert [item["aep"] for item in quantiles] == [0.02, 0.01, 0.005]
    assert [len(item["values"]) for item in quantiles] == [2, 2, 1]
    assert all(item["reference"] is not None for item in quantiles)
    assert [item["omittedRealizations"] for item in quantiles] == [0, 0, 1]
    for quantile in quantiles[:2]:
        values = quantile["values"]
        assert values[1]["runningMean"] == pytest.approx(
            (values[0]["value"] + values[1]["value"]) / 2.0
        )

    assert 'id="outflow-convergence"' in html
    assert 'id="convergence-output"' in html
    assert "standard-normal z-space" in html
    assert "not extrapolated" in html


def test_output_variable_missing_data_is_summarized_and_available_to_table() -> None:
    simulation = _simulation()

    html = render_output_variable_report(simulation, _tables(simulation))
    payload = _embedded_payload(html, "missingData", "outputSelect")
    issues = payload["issues"]
    assert isinstance(issues, list)

    assert payload["missingCells"] == 391
    assert payload["missingRecords"] == 0
    assert payload["incompleteRecords"] == 1
    assert payload["affectedOutputs"] == ["Success Dam-Pool OUT 1HOUR"]
    assert payload["affectedRealizations"] == [2]
    assert len(issues) == 391
    assert {issue["kind"] for issue in issues} == {"missing-cell"}
    assert all(issue["realization"] == 2 for issue in issues)
    assert all("Rerun realization 2" in issue["message"] for issue in issues)

    assert "Output Variable data completeness: MISSING DATA" in html
    assert "391</div><div class=\"label\">Missing event/lifecycle cells" in html
    assert 'id="missing-data-table"' in html
    assert 'id="missing-output-filter"' in html
    assert 'id="missing-realization-filter"' in html
    assert 'id="missing-search"' in html
    assert "const pageSize=100" in html


def test_missing_output_variable_record_is_included_in_issue_table() -> None:
    simulation = _simulation()

    html = render_output_variable_report(
        simulation,
        _tables(simulation, include_second_output_record=False),
    )
    payload = _embedded_payload(html, "missingData", "outputSelect")
    issues = payload["issues"]
    assert isinstance(issues, list)

    assert payload["missingCells"] == 0
    assert payload["missingRecords"] == 1
    assert payload["affectedRealizations"] == [2]
    assert len(issues) == 1
    assert issues[0]["kind"] == "missing-record"
    assert issues[0]["realization"] == 2
    assert "Expected Output Variable record was not supplied" in issues[0]["message"]


def test_confidence_bounds_are_normalized_and_embedded_when_present() -> None:
    simulation = _simulation()
    tables = _tables(simulation, include_confidence_bounds=True)
    points = tables.frequency_points
    for scope in ("frequency_05", "frequency_95"):
        bounds = points.loc[points["record_scope"] == scope]
        assert not bounds.empty
        assert bounds["realization_number"].isna().all()
        assert bounds["source_pathname"].nunique() == 1
    payload = _embedded_payload(render_output_variable_report(simulation, tables), "frequencyData", "convergenceData")
    outputs = payload["outputs"]
    bounded = [item for item in outputs if item["frequency05"] and item["frequency95"]]
    assert len(bounded) == 1
    series = bounded[0]
    probability, baseline = series["bestEstimate"][0]["points"][0]
    assert series["frequency05"][0]["points"][0] == pytest.approx([probability, baseline * 0.8])
    assert series["frequency95"][0]["points"][0] == pytest.approx([probability, baseline * 1.2])
    assert all(item is series or not item["frequency05"] and not item["frequency95"] for item in outputs)


@pytest.mark.parametrize(
    ("parameter", "declared_units", "dss_units", "label", "assumed"),
    [
        ("Flow", "", "", "Flow (cfs)", True),
        ("Stor", "", "", "Storage (ac-ft)", True),
        ("Elev", "", "", "Elevation (ft)", True),
        ("Flow", "m3/s", "", "Flow (m3/s)", False),
        ("Elev", "ft", "m", "Elevation (m)", False),
        ("Temperature", "", "", "Temperature", False),
    ],
)
def test_frequency_axis_uses_assumed_units_only_when_declared_units_are_missing(
    parameter, declared_units, dss_units, label, assumed,
) -> None:
    simulation = _simulation()
    tables = _tables(simulation)
    points = tables.frequency_points.copy()
    points["declared_y_parameter"] = parameter
    points["declared_y_units"] = declared_units
    points["declared_units"] = ""
    points["dss_dependent_units"] = ""
    points.loc[points["record_scope"] == "frequency_thin", "dss_dependent_units"] = dss_units
    html = render_output_variable_report(simulation, replace(tables, frequency_points=points))
    payload = _embedded_payload(html, "frequencyData", "convergenceData")
    assert {(item["yAxisLabel"], item["unitsAssumed"]) for item in payload["outputs"]} == {(label, assumed)}


def test_output_tables_show_shared_values_and_keep_finding_pathnames() -> None:
    simulation = _simulation()
    tables = _tables(simulation)
    paths = [f"/Run/ResSim-A1/Probability-Flow/Frequency {percentile}/Inflow/A1:AP/" for percentile in ("05", "95")]
    findings = tuple(
        DssTableFinding("frequency", "frequency-value-missing", "error", f"No data: {path}",
                        output_name="Inflow", source_pathname=path)
        for path in paths
    )
    html = render_output_variable_report(simulation, replace(tables, findings=findings))
    inventory = html.split("<h2>Frequency output inventory</h2>", 1)[1].split("</section>", 1)[0]
    assert "<strong>Best estimate:</strong> Present" in inventory
    assert "<th>Best estimate</th>" not in inventory
    quality = html.split("<h2>Frequency quality findings</h2>", 1)[1].split("</section>", 1)[0]
    assert "<th>Severity</th>" not in quality and "<th>Code</th>" not in quality
    assert quality.count("No data") == 1
    for path in paths:
        assert f"<summary>DSS pathname</summary><code>{path}</code>" in quality
    assert "<th>Guidance</th>" not in html


@pytest.mark.browser
def test_output_and_missing_data_controls_work_in_browser(tmp_path: Path) -> None:
    simulation = _simulation()
    report = tmp_path / "report.html"
    report.write_text(
        render_output_variable_report(simulation, _tables(simulation)),
        encoding="utf-8",
    )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        requests: list[str] = []
        page.on("request", lambda request: requests.append(request.url))
        page.goto(report.as_uri())
        page.evaluate(
            """() => {
                const originalStroke = CanvasRenderingContext2D.prototype.stroke;
                window.curveStrokeStyles = [];
                CanvasRenderingContext2D.prototype.stroke = function(...args) {
                    if (this.strokeStyle === '#146c94' || this.strokeStyle === '#c2413b') {
                        window.curveStrokeStyles.push(this.strokeStyle);
                    }
                    return originalStroke.apply(this, args);
                };
            }"""
        )

        assert page.locator("#frequency-category").count() == 0
        assert page.locator("#frequency-output option").count() == 4
        assert page.locator("#frequency-realization").input_value() == "all"
        assert "Frequency Thin best-estimate curve" in page.locator(
            "#frequency-count"
        ).inner_text()

        page.locator("#frequency-output").select_option(
            label="SCC-SCC N Inflow-Tule - AVG 1 DAY MAX · RainFRA"
        )
        assert page.locator("#frequency-realization option").count() == 3
        page.locator("#frequency-realization").select_option("realization:2")
        assert "1 realization curve" in page.locator("#frequency-count").inner_text()
        page.evaluate("window.curveStrokeStyles = []")
        page.locator("#frequency-realization").select_option("all")
        assert "2 realization curves" in page.locator("#frequency-count").inner_text()
        assert page.evaluate("window.curveStrokeStyles") == [
            "#146c94",
            "#146c94",
            "#c2413b",
        ]

        assert page.locator("#convergence-output option").count() == 1
        assert page.locator("#convergence-quantile").input_value() == "all"
        assert page.locator(".convergence-chart").count() == 3
        assert page.locator(".convergence-plot:visible").count() == 3
        page.locator("#convergence-quantile").select_option("100")
        assert page.locator(".convergence-plot:visible").count() == 1
        assert page.locator(".convergence-plot:visible").get_attribute(
            "data-return-period"
        ) == "100"
        page.locator("#convergence-quantile").select_option("all")
        assert page.locator(".convergence-plot:visible").count() == 3
        assert page.locator("#convergence-summary-50").inner_text().startswith(
            "2 realization quantiles"
        )
        assert page.locator(".convergence-chart").evaluate_all(
            "canvases => canvases.every(canvas => canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data.some(value => value !== 0))"
        )

        assert page.locator("#missing-issue-count").inner_text() == (
            "391 of 391 missing-data issues"
        )
        assert page.locator("#missing-data-table tbody tr").count() == 100
        assert page.locator("#missing-realization-filter option").count() == 2
        page.locator("#missing-search").fill("lifecycle 29")
        assert "of 391 missing-data issues" in page.locator(
            "#missing-issue-count"
        ).inner_text()
        assert page.locator("#missing-data-table tbody tr").count() < 100
        page.locator("#missing-search").fill("")
        page.locator("#missing-next").click()
        assert page.locator("#missing-page").inner_text() == "Page 2 of 4"
        table = page.locator("#missing-data-table")
        output_filter = page.locator("#missing-output-filter")
        realization_filter = page.locator("#missing-realization-filter")
        assert table.locator("th:visible").count() == 7
        output_filter.select_option(index=1)
        realization_filter.select_option(index=1)
        assert table.locator("th:visible").count() == 5
        assert table.locator("tbody tr").first.locator("td").count() == 5
        assert page.locator("#missing-page").inner_text().startswith("Page 1 of ")
        output_filter.select_option("all")
        realization_filter.select_option("all")
        assert table.locator("th:visible").count() == 7

        assert page.locator("#frequency-chart").evaluate(
            "canvas => canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data.some(value => value !== 0)"
        )
        assert requests == [report.as_uri()]
        browser.close()


@pytest.mark.performance
def test_large_non_missing_output_table_does_not_expand_initial_dom() -> None:
    simulation = _simulation()
    base = _tables(simulation)
    non_missing = base.output_variable_cells.loc[
        ~base.output_variable_cells["is_missing"].fillna(False)
    ]
    repeat_count = 100_000 // len(non_missing) + 1
    large_cells = pd.concat([non_missing] * repeat_count, ignore_index=True).iloc[
        :100_000
    ].copy()
    large_cells["value"] = 987_654_321.123456
    large_cells["is_missing"] = False
    output_coverage = replace(
        base.output_variable_coverage,
        invalid_records=0,
        incomplete_records=0,
        row_count=len(large_cells),
    )
    findings = tuple(
        finding for finding in base.findings if finding.family != "output_variable"
    )
    small = replace(
        base,
        output_variable_cells=large_cells.iloc[:1].copy(),
        output_variable_coverage=replace(output_coverage, row_count=1),
        findings=findings,
    )
    large = replace(
        base,
        output_variable_cells=large_cells,
        output_variable_coverage=output_coverage,
        findings=findings,
    )

    small_html = render_output_variable_report(simulation, small)
    started = perf_counter()
    large_html = render_output_variable_report(simulation, large)
    elapsed = perf_counter() - started

    assert len(large_cells) == 100_000
    assert elapsed < 15.0, f"Large Output Variable render took {elapsed:.2f}s"
    assert len(large_html) - len(small_html) < 1_000
    assert "987654321.123456" not in large_html
    assert '<table id="missing-data-table"' in large_html
    assert "<tbody></tbody>" in large_html


def test_report_definition_prepares_archives_and_does_not_copy_dss(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "wat" / "sims" / "RainFRA.simulation"
    dss_path = study / "runs" / "Existing C" / "RainFRA" / "RainFRA.dss"
    simulation_file.parent.mkdir(parents=True)
    dss_path.parent.mkdir(parents=True)
    simulation_file.write_text(
        _simulation_xml("runs/Existing C/RainFRA/RainFRA.dss"),
        encoding="utf-8",
    )
    shutil.copy2(DSS_FIXTURE, dss_path)

    prepared = OUTPUT_VARIABLE_REPORT.prepare(
        ReportSelection(study, simulation_file)
    )

    assert prepared.report_id == "output-variable-report"
    assert isinstance(prepared.payload, OutputVariableInputs)
    assert prepared.run_root == dss_path.parent.resolve()
    assert prepared.coverage["frequency_expected_records"] == 20
    assert prepared.coverage["frequency_present_records"] == 20
    assert prepared.coverage["output_variable_expected_records"] == 2
    assert prepared.coverage["output_variable_present_records"] == 2
    assert prepared.coverage["output_variable_missing_cells"] == 391
    assert prepared.coverage["present_realizations"] == 2
    assert [source.role for source in prepared.sources] == [
        "simulation_configuration",
        "aggregate_dss_results",
    ]
    assert prepared.sources[1].archived_path is None

    archived = archive_report(tmp_path / "reports", OUTPUT_VARIABLE_REPORT, prepared)
    manifest = json.loads(archived.manifest.read_text(encoding="utf-8"))
    assert archived.report.is_file()
    assert manifest["report"]["id"] == "output-variable-report"
    assert manifest["sources"][1]["sha256"] == prepared.payload.tables.source_state.sha256
    assert not list(archived.report.parent.rglob("*.dss"))

    reused = archive_report(
        tmp_path / "reports",
        OUTPUT_VARIABLE_REPORT,
        prepared,
    )
    assert reused.reused
    assert reused.state_fingerprint == archived.state_fingerprint
    assert reused.bundle_fingerprint == archived.bundle_fingerprint

    dss_path.write_bytes(dss_path.read_bytes() + b"\0" * 8)
    changed_prepared = OUTPUT_VARIABLE_REPORT.prepare(
        ReportSelection(study, simulation_file)
    )
    changed = archive_report(
        tmp_path / "reports",
        OUTPUT_VARIABLE_REPORT,
        changed_prepared,
    )
    assert not changed.reused
    assert changed.model_state_fingerprint == archived.model_state_fingerprint
    assert changed.state_fingerprint != archived.state_fingerprint
    assert changed.bundle_fingerprint != archived.bundle_fingerprint
    catalog = json.loads(changed.catalog_json.read_text(encoding="utf-8"))
    assert len(catalog["snapshots"]) == 2


def test_archive_records_dss_snapshot_used_during_preparation(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "wat" / "sims" / "RainFRA.simulation"
    relative_dss = "runs/Existing C/RainFRA/RainFRA.dss"
    dss_path = study / relative_dss
    simulation_file.parent.mkdir(parents=True)
    dss_path.parent.mkdir(parents=True)
    simulation_file.write_text(_complete_output_only_simulation_xml(relative_dss), encoding="utf-8")
    shutil.copyfile(DSS_FIXTURE, dss_path)
    dss_path.chmod(0o444)
    try:
        prepared = OUTPUT_VARIABLE_REPORT.prepare(ReportSelection(study, simulation_file))
    finally:
        dss_path.chmod(0o644)
    assert isinstance(prepared.payload, OutputVariableInputs)
    consumed = prepared.payload.tables.source_state
    with dss_path.open("ab") as stream:
        stream.write(b"\0" * 8)

    archived = archive_report(tmp_path / "reports", OUTPUT_VARIABLE_REPORT, prepared)
    manifest = json.loads(archived.manifest.read_text(encoding="utf-8"))
    record = next(source for source in manifest["sources"] if source["role"] == "aggregate_dss_results")
    assert record["sha256"] == consumed.sha256
    assert record["size"] == consumed.size


def test_cli_generates_and_reuses_output_variable_report(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "wat" / "sims" / "RainFRA.simulation"
    relative_dss = "runs/Existing C/RainFRA/RainFRA.dss"
    dss_path = study / relative_dss
    output_root = tmp_path / "reports"
    simulation_file.parent.mkdir(parents=True)
    dss_path.parent.mkdir(parents=True)
    simulation_file.write_text(
        _complete_output_only_simulation_xml(relative_dss),
        encoding="utf-8",
    )
    shutil.copy2(DSS_FIXTURE, dss_path)

    arguments = (
        "report",
        "output-variable-report",
        "--study",
        str(study),
        "--simulation",
        "RainFRA",
        "--output-root",
        str(output_root),
    )
    first_output = StringIO()
    with redirect_stdout(first_output):
        first_code = main(arguments)
    first = json.loads(first_output.getvalue())

    second_output = StringIO()
    with redirect_stdout(second_output):
        second_code = main(arguments)
    second = json.loads(second_output.getvalue())

    assert first_code == 0
    assert second_code == 0
    assert first["report_type"] == "output-variable-report"
    assert first["simulation"] == "RainFRA"
    assert not first["reused"]
    assert second["reused"]
    assert first["state_fingerprint"] == second["state_fingerprint"]
    assert first["bundle_fingerprint"] == second["bundle_fingerprint"]
    assert Path(first["report"]).is_file()
    assert Path(first["manifest"]).is_file()
    assert Path(first["catalog"]).is_file()
    assert Path(first["simulation_catalog"]).is_file()


def test_report_definition_rejects_wrong_identity_and_payload() -> None:
    simulation = _simulation()
    tables = _tables(simulation)
    prepared = PreparedReport(
        report_id="output-variable-report",
        study=Path("study"),
        simulation_name=simulation.name,
        run_root=Path("runs"),
        sources=(),
        coverage={},
        quality={"is_valid": True},
        is_valid=True,
        payload=OutputVariableInputs(simulation, tables),
    )

    with pytest.raises(ValueError, match="does not belong"):
        OUTPUT_VARIABLE_REPORT.render(replace(prepared, report_id="other"))
    with pytest.raises(TypeError, match="not Output Variable data"):
        OUTPUT_VARIABLE_REPORT.render(replace(prepared, payload=None))


def test_preflight_accepts_frequency_data_without_output_variable_data(
    tmp_path: Path,
) -> None:
    study = tmp_path / "study"
    simulation_file = study / "wat" / "sims" / "RainFRA.simulation"
    relative_dss = "runs/Existing C/RainFRA/RainFRA.dss"
    dss_path = study / relative_dss
    simulation_file.parent.mkdir(parents=True)
    dss_path.parent.mkdir(parents=True)
    simulation_file.write_text("parsed by patched fixture", encoding="utf-8")
    shutil.copy2(DSS_FIXTURE, dss_path)
    simulation = replace(
        _simulation(dss_file=relative_dss),
        output_variables=(),
        source=SourceReference(simulation_file),
    )

    with patch(
        "wat_fra_report.reports.output_variable.parse_simulation_document",
        return_value=ParsedDocument(read_source_document(simulation_file), simulation),
    ):
        prepared = OUTPUT_VARIABLE_REPORT.prepare(
            ReportSelection(study, simulation_file)
        )

    assert prepared.coverage["frequency_expected_records"] == 20
    assert prepared.coverage["frequency_present_records"] == 20
    assert prepared.coverage["output_variable_expected_records"] == 0
    assert prepared.coverage["output_variable_present_records"] == 0


def test_preflight_accepts_output_variable_data_without_frequency_data(
    tmp_path: Path,
) -> None:
    study = tmp_path / "study"
    simulation_file = study / "wat" / "sims" / "RainFRA.simulation"
    relative_dss = "runs/Existing C/RainFRA/RainFRA.dss"
    dss_path = study / relative_dss
    simulation_file.parent.mkdir(parents=True)
    dss_path.parent.mkdir(parents=True)
    simulation_file.write_text("parsed by patched fixture", encoding="utf-8")
    shutil.copy2(DSS_FIXTURE, dss_path)
    simulation = replace(
        _simulation(dss_file=relative_dss),
        frequency_outputs=(),
        source=SourceReference(simulation_file),
    )

    with patch(
        "wat_fra_report.reports.output_variable.parse_simulation_document",
        return_value=ParsedDocument(read_source_document(simulation_file), simulation),
    ):
        prepared = OUTPUT_VARIABLE_REPORT.prepare(
            ReportSelection(study, simulation_file)
        )

    assert prepared.coverage["frequency_expected_records"] == 0
    assert prepared.coverage["frequency_present_records"] == 0
    assert prepared.coverage["output_variable_expected_records"] == 2
    assert prepared.coverage["output_variable_present_records"] == 2


def test_preflight_rejects_declared_families_without_usable_records(
    tmp_path: Path,
) -> None:
    study = tmp_path / "study"
    simulation_file = study / "wat" / "sims" / "RainFRA.simulation"
    relative_dss = "runs/Existing C/RainFRA/RainFRA.dss"
    dss_path = study / relative_dss
    simulation_file.parent.mkdir(parents=True)
    dss_path.parent.mkdir(parents=True)
    simulation_file.write_text("parsed by patched fixture", encoding="utf-8")
    shutil.copy2(DSS_FIXTURE, dss_path)
    declaration = replace(
        _declaration(*_OUTPUTS[-1], dss_file=relative_dss),
        name="Missing Output",
        dss_path=(
            "/RainFRA/ResSim-HourlySCC/Probability-Flow/Frequency/"
            "Missing Output/C:000001|Existing C:RainFRA/"
        ),
    )
    simulation = replace(
        _simulation(dss_file=relative_dss),
        frequency_outputs=(declaration,),
        output_variables=(),
        source=SourceReference(simulation_file),
    )

    with (
        patch(
            "wat_fra_report.reports.output_variable.parse_simulation_document",
            return_value=ParsedDocument(read_source_document(simulation_file), simulation),
        ),
        pytest.raises(ReportPreflightError) as caught,
    ):
        OUTPUT_VARIABLE_REPORT.prepare(
            ReportSelection(study, simulation_file)
        )

    assert caught.value.code == "no-usable-aggregate-dss-results"
    assert caught.value.coverage["frequency_expected_records"] == 3
    assert caught.value.coverage["frequency_missing_records"] == 3
    assert caught.value.coverage["frequency_present_records"] == 0


def test_preflight_rejects_simulation_without_aggregate_declarations(tmp_path: Path) -> None:
    study = tmp_path / "study"
    simulation_file = study / "RainFRA.simulation"
    study.mkdir()
    simulation_file.write_text("empty", encoding="utf-8")
    simulation = replace(
        _simulation(),
        frequency_outputs=(),
        output_variables=(),
        source=SourceReference(simulation_file),
    )

    with (
        patch(
            "wat_fra_report.reports.output_variable.parse_simulation_document",
            return_value=ParsedDocument(read_source_document(simulation_file), simulation),
        ),
        pytest.raises(Exception, match="no FrequencyOutputVariables or") as caught,
    ):
        OUTPUT_VARIABLE_REPORT.prepare(ReportSelection(study, simulation_file))

    assert getattr(caught.value, "code") == "no-aggregate-dss-declarations"
