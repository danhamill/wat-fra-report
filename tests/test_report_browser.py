from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from wat_fra_report.cli import main

from synthetic_study import build_study


@pytest.mark.browser
def test_report_filters_work_from_a_local_file_without_network_requests(tmp_path: Path) -> None:
    study = build_study(tmp_path / "study")
    hsr = next(path for path in study.rglob("*.hsr") if "realization 1" in path.parts)
    hsr.write_bytes(
        hsr.read_bytes()
        .replace(b"1250.0", b"1250.0* 950.0", 1)
        .replace(b"HdWtr  SYN-SYN N Inflow-Test", b"HdWtr  ALT-SYN N Inflow-Test")
    )
    output = StringIO()
    with redirect_stdout(output):
        return_code = main(
            (
                "report",
                "hydrologic-sampler-statistics",
                "--study",
                str(study),
                "--simulation",
                "SyntheticRain",
                "--output-root",
                str(tmp_path / "reports"),
            )
        )
    assert return_code == 0
    report_path = Path(json.loads(output.getvalue())["report"])

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        requests: list[str] = []
        page.on("request", lambda request: requests.append(request.url))
        page.goto(report_path.as_uri())

        assert page.title() == "SyntheticRain Hydrologic Sampler Statistics Report"
        summary = page.locator("#quality-summary tbody tr")
        assert summary.filter(has_text="hsr-scaling-failed").locator("td").all_text_contents() == [
            "warning", "hsr-scaling-failed", "1",
        ]
        assert not page.locator("#quality-table").is_visible()
        page.locator("#quality-details summary").click()
        findings = page.locator("#quality-table tbody tr:not([hidden])")
        page.locator("#quality-severity").select_option("warning")
        assert sorted(findings.locator("td:nth-child(2)").all_text_contents()) == [
            "hsr-scaling-failed", "lifecycle-coverage-mismatch",
        ]
        page.locator("#quality-code").select_option("hsr-scaling-failed")
        assert findings.count() == 1
        page.locator("#quality-search").fill("ACTUAL MAGNITUDE: 950.0")
        assert findings.count() == 1
        page.locator("#quality-search").fill("no such finding")
        assert findings.count() == 0
        assert page.locator("#quality-count").inner_text() == "No matching findings"

        assert page.locator("#realization-number").input_value() == "1"
        assert page.locator("#realization-table .realization-row:not([hidden])").count() == 1
        page.locator("#realization-number").select_option("all")
        assert page.locator("#realization-table .realization-row:not([hidden])").count() == 2
        assert page.locator("#realization-count").inner_text() == "2 realizations shown"

        assert page.locator(".convergence-series:not([hidden])").count() == 1
        page.locator("#convergence-series").select_option("series-0-1")
        visible_series = page.locator(".convergence-series:not([hidden])")
        assert visible_series.count() == 1
        assert "Standard deviation" in visible_series.locator("h3").inner_text()
        convergence_headers = page.locator("#convergence-summary-table th:visible").all_text_contents()
        assert "Location" not in convergence_headers and "Parameter" in convergence_headers
        assert "Location: SYN-SYN N Inflow-Test" in page.locator("#convergence-summary-table-context").inner_text()

        assert page.locator("#lifecycle-count").inner_text() == "Pooled summary only"
        page.set_viewport_size({"width": 920, "height": 900})
        page.locator("#lifecycle-view").select_option("details")
        assert page.locator("#lifecycle-table .lifecycle-row:not([hidden])").count() == 2
        panel = page.locator("section").filter(
            has=page.get_by_role("heading", name="Lifecycle summary and pooled summary")
        )
        assert panel.evaluate("el => el.scrollWidth === el.clientWidth")
        page.locator("#lifecycle-realization").select_option("2")
        assert page.locator("#lifecycle-table .lifecycle-row:not([hidden])").count() == 1

        page.set_viewport_size({"width": 390, "height": 800})
        assert panel.evaluate("el => el.scrollWidth === el.clientWidth")
        scroller = panel.get_by_role("region", name="Lifecycle summary and pooled summary")
        assert scroller.evaluate("el => el.scrollWidth > el.clientWidth")
        scroller.evaluate("el => el.scrollLeft = el.scrollWidth")
        assert scroller.evaluate("el => el.scrollLeft > 0")
        page.set_viewport_size({"width": 1440, "height": 1000})

        page.get_by_text("Event-level data (6 records)").click()
        event_headers = page.locator("#event-table th:visible")
        event_context = page.locator("#event-table-context")
        event_filter = page.locator("#event-filter")
        assert "Type: HdWtr" in event_context.inner_text()
        assert "Location" in event_headers.all_text_contents()
        event_filter.fill("3101")
        assert page.locator("#event-table .filter-row:not([hidden])").count() == 3
        assert page.locator("#event-count").inner_text() == "3 of 6 events shown"
        assert "Location" not in event_headers.all_text_contents()
        assert "Location: SYN-SYN N Inflow-Test" in event_context.inner_text()
        event_filter.fill("HdWtr")
        assert "Location" in event_headers.all_text_contents()
        assert page.locator("#event-count").inner_text() == "6 of 6 events shown"

        assert requests
        assert all(not url.startswith(("http://", "https://")) for url in requests)
        browser.close()


@pytest.mark.browser
def test_sampling_season_report_renders_and_filters_hsx_events(tmp_path: Path) -> None:
    study = build_study(tmp_path / "study")
    hsx = next(path for path in study.rglob("*.hsx") if "realization 2" in path.parts)
    text = hsx.read_text(encoding="utf-8")
    start = text.index("<Event ")
    end = text.index("</Event>", start) + len("</Event>")
    example = text[start:end]
    extra = "".join(
        example.replace("SyntheticShapes", "OtherShapes").replace("01Jan3101", f"{day:02}Jan3101")
        for day in range(2, 9)
    )
    text = text[:end] + extra + text[end:]
    hsx.write_text(text.replace('EventDateEnd="08Mar3101', 'EventDateEnd="01Jan3102'), encoding="utf-8")
    first_hsx = next(path for path in study.rglob("*.hsx") if "realization 1" in path.parts)
    first_hsx.write_bytes(first_hsx.read_bytes().replace(b'EventDateStart="01Mar3001', b'EventDateStart="31Dec3000'))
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
                str(tmp_path / "reports"),
            )
        )
    assert return_code == 0
    report_path = Path(json.loads(output.getvalue())["report"])

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        requests: list[str] = []
        page.on("request", lambda request: requests.append(request.url))
        page.goto(report_path.as_uri())

        assert page.title() == "SyntheticRain Sampling Season Report"
        assert page.locator(".calendar-chart").count() == 1
        assert page.locator(".configured-band").count() == 1
        dates = page.locator("#seasonal-date-distributions")
        date_status = dates.get_by_role("status")
        date_shape = dates.get_by_label("Shape set:")
        visible_distribution = dates.locator(".date-distribution:visible")
        assert "13 events shown" in date_status.inner_text()
        date_shape.select_option("OtherShapes")
        assert "7 events shown" in date_status.inner_text()
        assert "0 days (constant across this selection)" in dates.locator("#date-controls .date-offset:visible").inner_text()
        assert "Hydrograph start to sampled event date" not in date_status.inner_text()
        assert visible_distribution.locator("title").all_text_contents() == [
            "Sampled event date, Dec 31–Jan 6: 5 events (inside sampling season)",
            "Sampled event date, Jan 7–Jan 13: 2 events (inside sampling season)",
            "Hydrograph start, Dec 31–Jan 6: 5 events (inside sampling season)",
            "Hydrograph start, Jan 7–Jan 13: 2 events (inside sampling season)",
            "Hydrograph end, Jan 7–Jan 13: 7 events (inside sampling season)",
        ]
        date_shape.select_option("All shape sets")
        assert "13 events shown" in date_status.inner_text()
        realization_consistency = page.locator("#realization-consistency")
        assert not realization_consistency.evaluate("element => element.open")
        assert not realization_consistency.locator("table").is_visible()
        realization_consistency.locator("summary").click()
        assert realization_consistency.locator("table").is_visible()
        page.get_by_text("Event details (13 records)", exact=True).click()
        event_rows = page.locator("#event-table .event-row:visible")
        assert event_rows.count() == 13
        event_realization = page.locator("#event-realization")
        event_lifecycle = page.locator("#event-lifecycle")
        event_realization.select_option("1")
        assert event_lifecycle.locator("option").all_text_contents() == ["All lifecycles", "1"]
        event_lifecycle.select_option("1")
        assert event_rows.count() == 3
        event_shape = page.locator("#event-shape")
        event_shape.select_option(label="OtherShapes")
        assert event_rows.count() == 0
        event_realization.select_option("2")
        assert event_lifecycle.input_value() == ""
        assert event_rows.count() == 7
        event_lifecycle.select_option("2")
        assert event_rows.count() == 7
        event_shape.select_option(label="All shape sets")
        assert event_rows.count() == 10
        endpoints = page.locator("#window-exception-filter")
        realization = page.locator("#window-realization")
        lifecycle = page.locator("#window-lifecycle")
        exceptions = page.locator("#window-exception-table tbody tr:visible")
        endpoints.select_option("start")
        assert exceptions.count() == 1
        realization.select_option("1")
        assert lifecycle.locator("option").all_text_contents() == ["All lifecycles", "1"]
        lifecycle.select_option("1")
        assert exceptions.count() == 1
        endpoints.select_option("end")
        assert realization.input_value() == lifecycle.input_value() == ""
        assert lifecycle.locator("option").all_text_contents() == ["All lifecycles", "2"]
        assert exceptions.count() == 1
        assert requests == [report_path.as_uri()]
        browser.close()
