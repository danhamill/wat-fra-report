# ADR-0014: Read aggregate DSS paired data through a narrow read-only adapter

- Status: Accepted
- Date: 2026-12-16

## Context

HEC-WAT records aggregate simulation results in the DSS file declared by each selected `.simulation`. The declaration supplies the file and pathname templates, while the existing DSS supplies the realized values. The supported results currently use paired-data D-parts `Frequency`, `Frequency Thin`, and `Output Variable`.

The released `hecdss` API does not provide an explicit read-only open mode. Opening a missing path can also create a DSS file. Report code therefore cannot safely receive a general-purpose DSS handle, and aggregate result access must preserve the study-wide read-only boundary established by [ADR-0008](./0008-treat-hec-wat-studies-as-read-only.md).

Frequency curves and Output Variable tables have different row meanings. A frequency row represents one probability/value point on one curve. An Output Variable row represents one event/lifecycle cell. Combining them into one generic table would obscure their dimensions and missing-data rules.

This decision extends the source-authority model in [ADR-0002](./0002-source-authority.md) and the report-specific preflight requirement in [ADR-0009](./0009-preflight-report-inputs.md).

## Decision

### Source authority

- The explicitly selected `.simulation` is authoritative for the simulation F-part, configured dimensions, output declarations, aggregate DSS file, pathname templates, parameters, units, and owner metadata.
- The existing aggregate simulation DSS is authoritative for catalog presence, paired-data dimensions, native ordinates, curve labels, values, native units and types, and HEC-DSS no-data cells.
- The filesystem is authoritative for whether the declared DSS file is presently available.
- Missing or inconsistent sources become structured findings. Another simulation, run directory, or result file is never substituted.

### Supported record families

The aggregate reader supports only:

- realization-specific D-part `Frequency`;
- all-realization D-part `Frequency Thin`; and
- realization-specific D-part `Output Variable`.

`Frequency Full`, `Frequency 05`, `Frequency 95`, any inferred `Output Variable Thin`, lifecycle DSS time series, and HSX event joins are outside this contract.

### Adapter boundary

Aggregate DSS access must pass through the narrow paired-data adapter in `wat_fra_report.results.dss_paired`.

The adapter must:

1. Require an existing regular file before constructing `HecDss`.
2. Open the file through a context manager and expose no DSS write, delete, or update operation.
3. Catalog requested paths once and accept only paired-data records.
4. Return immutable normalized records rather than the native DSS handle.
5. Convert the native HEC-DSS undefined sentinel to `None` without dropping its row or curve position.
6. Fingerprint file size, nanosecond modification time, and SHA-256 before and after access.
7. Reject a changed source and translate native failures into stable domain errors.

The absence of an observed write does not make concurrent access a product guarantee. Active-writer and network-share behavior remain unverified, and `wat-fra-report` does not coordinate DSS readers or writers.

### Normalized models and quality

Frequency points and Output Variable cells remain separate nullable pandas tables with independent coverage counters and findings.

- Frequency records retain every native probability grid. No cross-realization alignment is implied. Displayed realization and `Frequency Thin` curves use their native ordinates.
- Output Variable records retain every native event/lifecycle cell. Native no-data remains a row with a missing value and explicit missing flag. Legitimate zero and negative values remain values.
- Missing records, malformed records, missing cells, and missing realizations remain distinct conditions.
- Unexpected Output Variable no-data makes the record incomplete and is error-level by default. A documented exception may lower severity but cannot hide missingness or mark the record complete.

The report's outflow convergence plots are a separate, explicit derived calculation. They interpolate requested AEPs linearly in standard-normal z-space and never extrapolate outside a curve's native range. This does not authorize general frequency-grid alignment.

### Partial-family preflight

The Output Variable Report may be generated when either supported family contains at least one usable result. It must preserve independent family coverage and visibly report a declared but unavailable family. Preflight fails with `no-usable-aggregate-dss-results` when neither family contains usable data.

The aggregate DSS participates in report state identity but is not copied into the archive. A changed DSS hash produces a new report-state and bundle fingerprint; the model-state fingerprint remains based on the selected simulation configuration.

## Consequences

- Report rendering cannot mutate a selected HEC-WAT study through a DSS write API.
- Valid adapter behavior is tested against a compact, unchanged WAT-produced fixture; mocks are limited to malformed native shapes and failure states that valid output cannot represent.
- Frequency and Output Variable schemas, coverage, and quality policies can evolve independently.
- Partial reports remain useful without silently presenting missing families as complete.
- Raw aggregate DSS files are fingerprinted but not duplicated in report archives.
- Supporting another DSS record family, write behavior, lifecycle time series, or event joining requires a separate explicit design decision rather than an incidental reader change.
