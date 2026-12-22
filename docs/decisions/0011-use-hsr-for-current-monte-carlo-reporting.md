# ADR-0011: Use HSR for current Monte Carlo reporting

- Status: Accepted
- Date: 2026-12-15

## Context

HEC-WAT Hydrologic Sampling lifecycle results can include paired `.hsr` and `.hsx` files. A comparison of `Rain.hsr` and `Rain.hsx` from RainFRA realization 1, lifecycle 1 found 33 matching events. Their water-year dates, stratification weights, shape sets, and selected `Days7` magnitudes agreed; `.hsr` magnitudes were rounded to two decimal places while `.hsx` retained full precision.

The files contain complementary information. The `.hsr` contains the Monte Carlo sampling information needed by the current report, including realized distribution parameters, stratification settings and bin edges, sub-samples, event exceedance probabilities, and selected event magnitudes. The `.hsx` contains structured XML with full-precision and multi-duration magnitudes, event day metadata, and DSS file and pathname references, but does not contain the `.hsr` exceedance probabilities, bin definitions, or sub-samples.

## Decision

The Hydrologic Sampler Statistics Report requires and reads `.hsr` results only. An `.hsx` file is not required by report preflight, parsing, validation, fingerprinting, or rendering.

The package will not treat `.hsx` as a replacement for `.hsr`. Support for `.hsx` is deferred until a report or validation feature needs information available only there, such as multi-duration magnitudes, full numerical precision, event-day metadata, or DSS provenance.

When `.hsx` support is added, it should supplement the paired `.hsr` result within the same simulation, realization, and lifecycle. Pair validation should confirm shared event identities and values and must not substitute an `.hsx` from another lifecycle or simulation.

## Consequences

- Current Monte Carlo work can proceed without an `.hsx` parser.
- Report input requirements remain limited to the evidence currently consumed.
- Exceedance probabilities and sampling diagnostics continue to come from `.hsr`.
- Multi-duration event analysis and DSS traceability remain deferred.
- Future `.hsx` integration has a documented pairing and validation boundary.
