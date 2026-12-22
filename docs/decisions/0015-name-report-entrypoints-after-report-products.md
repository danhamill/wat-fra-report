# ADR-0015: Name report entrypoints after report products

- Status: Accepted
- Date: 2026-12-17
- Implemented: 2026-12-17

## Context

[ADR-0012](./0012-version-and-isolate-report-types.md) gives every report an independent ID, input preparation function, renderer, schema version, and renderer revision. Before this decision was implemented, two report modules followed that product boundary while the third did not:

- `hydrologic_sampler_statistics.py` produced the Hydrologic Sampler Statistics Report;
- `sampling_season.py` produced the Sampling Season Report; and
- `aggregate_dss_results.py` produced the Output Variable Report.

The third name described an input source and transport rather than the report product. That mismatch continued through `AggregateDssResultsInputs`, `AggregateDssResultsReport`, `AGGREGATE_DSS_RESULTS_REPORT`, and `render_aggregate_dss_results_report`. It made the report registry harder to scan and suggested that any report reading aggregate DSS belonged in the same module.

Aggregate DSS is not a report type. It is one result source that can support multiple reports. Conversely, the Output Variable Report currently combines realization frequency curves, `Frequency Thin`, convergence calculations, and Output Variable missing-data evidence. Naming the report entrypoint after one source family does not describe that product boundary.

The mismatch was limited and mechanically identifiable. References occurred in the report module, report registry, report package exports, one primary test module, and several developer-plan references. This was a suitable point to establish the naming rule before more report types were added.

## Decision

Report entrypoints are named for the report product they generate, not for the file format, adapter, or source family they consume.

The Python module name uses the report product noun phrase in `snake_case`. A terminal display suffix such as “Report” is omitted. Under this rule:

| Stable report ID | Display name | Canonical entrypoint |
| --- | --- | --- |
| `hydrologic-sampler-statistics` | Hydrologic Sampler Statistics Report | `wat_fra_report.reports.hydrologic_sampler_statistics` |
| `sampling-season` | Sampling Season Report | `wat_fra_report.reports.sampling_season` |
| `output-variable-report` | Output Variable Report | `wat_fra_report.reports.output_variable` |

The Output Variable Report uses product-oriented names consistently:

| Current name | Canonical name |
| --- | --- |
| `aggregate_dss_results.py` | `output_variable.py` |
| `AggregateDssResultsInputs` | `OutputVariableInputs` |
| `AggregateDssResultsReport` | `OutputVariableReport` |
| `AGGREGATE_DSS_RESULTS_REPORT` | `OUTPUT_VARIABLE_REPORT` |
| `render_aggregate_dss_results_report` | `render_output_variable_report` |
| `test_aggregate_dss_results_report.py` | `test_output_variable_report.py` |

Each canonical report entrypoint continues to own its report identity, preparation orchestration, preflight, report-specific payload, and renderer. Source-specific discovery, parsing, normalization, and adapter code remains outside the report entrypoint. In particular, aggregate DSS terminology remains appropriate in `wat_fra_report.results.dss_paths`, `dss_paired`, `dss_output_variables`, and `dss_tables` because those modules describe source and normalization responsibilities.

Additional helpers may be extracted when a report module has a cohesive internal boundary, but this naming decision does not require an immediate renderer decomposition. Any future report subpackage must retain the same product-oriented import boundary.

### Refactor invariants

The rename is organizational, not behavioral. It must preserve:

- the stable report ID `output-variable-report`;
- CLI syntax and report registry behavior;
- report schema version and renderer revision unless rendered output changes;
- archive paths, source roles, fingerprints, catalogs, and manifest semantics;
- preflight, coverage, quality, frequency, convergence, and missing-data behavior; and
- the public report title **Output Variable Report**.

Internal imports, tests, patch targets, and developer commands move to the canonical names together. Compatibility aliases should be added only if a supported external Python import is identified; stale source-oriented modules are not retained by default in this pre-1.0 package.

## Refactor analysis

The implementation applies a mechanical rename to the report module, symbols, test module, registry imports, package exports, and documentation commands. Focused report, registry, archive, browser, performance, lint, and type checks provide the behavioral baseline.

A later analysis may identify cohesive extractions from the report entrypoint. Likely boundaries include frequency-curve payload construction, convergence calculation, missing-data presentation, and HTML rendering. Those extractions should be evaluated independently so a file move is not mixed with algorithm or output changes.

This decision does not rename `aggregate-dss` source roles or the aggregate DSS integration plan. Those names describe data provenance rather than a report product.

## Consequences

- The `reports` package can be scanned as a list of report products.
- Future reports may consume aggregate DSS without being placed in an inaccurately shared report module.
- Product terminology becomes consistent across the CLI, registry, classes, renderers, tests, and documentation.
- Source and transport terminology remains in the `results` layer where it describes actual responsibilities.
- The initial refactor touches many imports but should not alter generated artifacts.
- Large report modules may still need later decomposition; this ADR establishes their public naming boundary without prematurely choosing that internal structure.
