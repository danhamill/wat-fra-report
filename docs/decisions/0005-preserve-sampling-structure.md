# ADR-0005: Preserve complete hydrologic sampling structure

- Status: Accepted
- Date: 2026-12-10

## Context

Hydrologic Sampling alternatives can contain multiple seasons, locations, parameters,
distribution families, durations, probability thresholds, and shape sets. Some values
use `NaN`, infinity, or HEC numeric sentinels for missing data.

## Decision

The parser retains all seasons, locations, and durations. A configured distribution is
identified by season, location, parameter, distribution family, and duration.
Configured particular probabilities drive report thresholds when available.

`NaN`, infinity, and recognized HEC sentinel values normalize to missing values, never
zero. Raw source text and provenance remain available for diagnostics.

## Consequences

The normalized model supports more complex studies without redesigning around the
first observed single-duration example.
