from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from wat_fra_report.results.hsr import parse_hsr
from wat_fra_report.results.hsx import parse_hsx


FIXTURES = Path(__file__).parent / "fixtures"
SHAFER = FIXTURES / "shafer" / "Rain"
HUNDRED_FOOT_DAM = FIXTURES / "hundredFootDam" / "A1-HSBS1"


@pytest.mark.parametrize(
    "pair,realization,lifecycle,years,hsr_location,hsx_location",
    [
        (SHAFER, 1, 1, 33, "SCC-SCC N Inflow", "SCC-SCC N Inflow-Tule"),
        (HUNDRED_FOOT_DAM, 3, 5, 50, "CCP1", "CCP1"),
    ],
    ids=["shafer", "hundred-foot-dam"],
)
def test_paired_parsers_agree_on_shared_event_fields(
    pair: Path,
    realization: int,
    lifecycle: int,
    years: int,
    hsr_location: str,
    hsx_location: str,
) -> None:
    hsr = parse_hsr(pair.with_suffix(".hsr"), realization=realization, lifecycle=lifecycle)
    hsx = parse_hsx(pair.with_suffix(".hsx"), realization=realization, lifecycle=lifecycle)
    assert hsr.is_complete and hsx.is_complete

    # Both fixtures have exactly one event per water year; check before indexing.
    expected_years = list(range(1, years + 1))
    assert sorted(event.water_year for event in hsr.events) == expected_years
    assert sorted(event.water_year for event in hsx.events) == expected_years
    hsx_by_year = {event.water_year: event for event in hsx.events}
    for row in hsr.events:
        event = hsx_by_year[row.water_year]
        assert (
            row.start,
            row.end,
            row.shape_set,
            row.stratification_weight,
            (row.event_type,),
        ) == (
            event.hydrograph_start,
            event.hydrograph_end,
            event.shape_set,
            event.stratification_weight,
            event.event_types,
        ), f"water year {row.water_year}"
        assert (row.location, event.locations) == (hsr_location, (hsx_location,))


@pytest.mark.parametrize(
    "pair,realization,lifecycle,year,days,printed_magnitude,scaling_target,actual_output",
    [
        (SHAFER, 1, 1, 1, 7, 181.12, None, 181.12),
        (HUNDRED_FOOT_DAM, 3, 5, 46, 1, 6690.0, 24808.77, 6690.0),
        (HUNDRED_FOOT_DAM, 3, 5, 11, 1, 7550.07, None, 7580.0),
        (HUNDRED_FOOT_DAM, 3, 5, 36, 1, 19837.08, None, 19100.0),
    ],
    ids=["shafer-success", "dam-starred", "dam-unstarred-11", "dam-unstarred-36"],
)
def test_hsr_magnitude_fields_against_hsx_source(
    pair: Path,
    realization: int,
    lifecycle: int,
    year: int,
    days: int,
    printed_magnitude: float,
    scaling_target: float | None,
    actual_output: float,
) -> None:
    hsr = parse_hsr(pair.with_suffix(".hsr"), realization=realization, lifecycle=lifecycle)
    row = next(event for event in hsr.events if event.water_year == year)
    duration = f"Days{days}"
    assert row.duration == duration
    assert row.magnitude == printed_magnitude
    assert row.scaling_target == scaling_target

    # Magnitudes are not exposed by the HSX parser; use the raw XML as the reference.
    root = ET.parse(pair.with_suffix(".hsx")).getroot()
    location = root.find(f"./WaterYears/WaterYear[@WaterYearNum='{year}']/Events/Event/Location")
    assert location is not None
    target = location.find("Magnitude")
    output = location.find(f"DurationOutputList/Entry[@Granul='Days'][@Value='{days}.0']")
    assert target is not None and output is not None
    assert round(float(target.attrib[duration]), 2) == (
        row.magnitude if row.scaling_target is None else row.scaling_target
    )
    assert round(float(output.attrib["Magnitude"]), 2) == actual_output
