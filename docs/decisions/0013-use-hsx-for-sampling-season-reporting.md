# ADR-0013: Use HSX for sampling-season reporting

- Status: Accepted
- Date: 2026-12-15

## Context

A Sampling Season Report needs to distinguish the configured season, each water-year sampling window, the sampled event date, and the full hydrograph start and end timestamps.

A comparison of all paired RainFRA lifecycle results found 200 `.hsr` files and 200 `.hsx` files containing 6,600 events each. Every paired event had matching hydrograph start, hydrograph end, and shape-set values. No lifecycle pair or event was missing.

The `.hsr` represents events in fixed-width text tables and includes exceedance probability. The `.hsx` represents the same timing data as structured XML and additionally distinguishes:

- `WaterYear.DateStart` and `WaterYear.DateEnd` for the sampling window
- `Event.EventDate` for the sampled event date
- `Event.EventDayOfYear` for its supplied calendar position
- `Event.EventDateStart` and `Event.EventDateEnd` for the hydrograph window
- `Event.ShapeSetName` and full location metadata

The Rain comparison also found that the fixed-width `.hsr` event location was truncated to `SCC-SCC N Inflow`, while `.hsx` retained `SCC-SCC N Inflow-Tule` for all 6,600 events.

## Decision

The `sampling-season` report uses `.hsx` as the authoritative realized-event source. Its report-specific preflight requires at least one usable `.hsx` file beneath the selected simulation's metadata-derived run root. It does not require a paired `.hsr` file.

The selected `.simulation` remains authoritative for simulation scope and run-root resolution. Its referenced `.hs` remains authoritative for configured season definitions and probabilities.

A season with an explicit probability of zero cannot be selected by the sampler. Omit it from the configured-season table and do not use it for chart shading, bin boundaries, or outside-season counts. For example, a two-entry configuration with probabilities of 1 and 0 is reported as one active season. An unspecified probability is not treated as zero. Keep every season definition in the parsed configuration and preserve the source for provenance. This follows the reporting principle in [ADR-0006](0006-limit-realized-parameter-reporting.md) without changing its HSR-specific matching rules.

The report keeps the following concepts separate:

- Configured season window from `.hs`
- Realized sampling window from `.hsx` `WaterYear.DateStart` and `DateEnd`
- Sampled event date from `.hsx` `Event.EventDate`
- Hydrograph bounds from `.hsx` `Event.EventDateStart` and `Event.EventDateEnd`

The first report version does not consume event exceedance probability because that value is only present in `.hsr` and is not needed for seasonal timing analysis. If a later feature needs exceedance probability, `.hsr` may supplement the paired `.hsx`; it must not replace or silently override HSX timing values.

Date parsing preserves the original source text and also derives a year-independent seasonal position for plotting. Invalid or inconsistent dates produce structured findings rather than being discarded silently.

## Consequences

- The report has unambiguous structured timing fields and full location names.
- The report can run when `.hsx` exists but `.hsr` does not.
- A new lossless HSX parser and discovery path are required.
- HSX files participate in the report's state fingerprint and are not copied into the archive.
- The existing `hydrologic-sampler-statistics` report remains HSR-based and unchanged.
- Exceedance-probability analysis is outside the first Sampling Season Report.
